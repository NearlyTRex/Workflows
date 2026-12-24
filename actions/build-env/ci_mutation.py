"""Break the lines a branch changed, one at a time, and fail when the tests don't notice.

On PATH as ci-mutation after build-env (see build_env.py), and python-ci's mutation-source.
Coverage says a line ran; this says whether a test would fail if the line were wrong.

Usage: ci-mutation [--base REF] [--source PATH]... [--exclude REGEX] [--setup COMMAND]
                   [--build COMMAND] [--allowed COUNT] [--limit COUNT] [--minutes MINUTES]
                   [--link PATH]... [-j JOBS] -- TEST COMMAND

Each mutant is one small change to one line of Python, C, C++, JavaScript or TypeScript that
differs from where the branch left REF (origin's main branch): a comparison or and/or swapped,
a condition negated, a returned value or a call dropped. The tests must fail on it. Test files
are left alone unless --source names one, and so is a line whose comment says "no-mutate: why".

It all happens in a copy of the repository made under the temporary directory, never in the
checkout. The copy holds what git tracks and new files, not ignored ones; --link shares an
ignored path, such as node_modules, with it. --setup runs once in the copy, to configure and
build. --build runs before each test run, and a mutant that doesn't build is not counted.
PYTHONPATH starts with the copy, so an editable install of the checkout isn't tested instead.

--limit (40) and --minutes (10) bound the run; what they leave out is counted, not failed.
Linux and macOS only.
"""

import argparse
import concurrent.futures
import io
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tokenize
import typing
from pathlib import Path

PYTHON = (".py",)
C_LIKE = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx")
SCRIPT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts")
TESTS = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)(test_|conftest\.)[^/]*$|([._]test|[._]spec)\.\w+$", re.IGNORECASE)
MAIN_REFS = ("origin/HEAD", "origin/main", "origin/master")
SKIP_MARK = "no-mutate"

# Operators are written with spaces around them, which tells < from a template's and && from a reference's
SWAPS = [(re.compile(rf"(?<= ){re.escape(old)}(?= )"), new) for old, new in (
    ("==", "!="), ("!=", "=="), ("===", "!=="), ("!==", "==="), ("<", "<="), ("<=", "<"), (">", ">="), (">=", ">"),
    ("+", "-"), ("-", "+"), ("*", "/"), ("/", "*"))]
# A condition with a comparison in it is changed there, which negating it whole would only repeat
UNCOMPARED = r"(?!.* (?:==|!=|===|!==|<|>|<=|>=|is|in) )"
PYTHON_SWAPS = [(re.compile(old), new) for old, new in (
    (r"\band\b", "or"), (r"\bor\b", "and"), (r"(?<!check=)(?<!check = )\bTrue\b", "False"), (r"(?<!check=)(?<!check = )\bFalse\b", "True"), (r"\bnot in\b", "in"),
    (r"\bis not\b", "is"), (r"\bis(?! not\b)\b", "is not"), (r"(?<!is )\bnot (?!in\b)", ""),
    (rf"(?<=^if )(?!not\b){UNCOMPARED}(?=.*:$)", "not "), (rf"(?<=^elif )(?!not\b){UNCOMPARED}(?=.*:$)", "not "),
    (rf"(?<=^while )(?!not\b|True\b){UNCOMPARED}(?=.*:$)", "not "),
    (r"(?<=^return )(?!None$).+$", "None"))]
C_SWAPS = [(re.compile(old), new) for old, new in (
    (r"(?<= )&&(?= )", "||"), (r"(?<= )\|\|(?= )", "&&"), (r"\btrue\b", "false"), (r"\bfalse\b", "true"),
    (r"(?<=\bif \()" + UNCOMPARED + r"(?=[^()]*(?:\([^()]*\)[^()]*)*\)(?: \{|$))", "!("))]
RETURNS = {C_LIKE: "{}", SCRIPT: "undefined"}
C_RETURN = re.compile(r"(?<=^return )[^;]+(?=;$)")

# A line that is one whole call, and the calls whose loss no test is expected to notice
CALL = re.compile(r"^(?!return\b|raise\b|throw\b|super\b)(?:await |co_await )?[\w.:>\[\]-]+\(.*\);?$")
QUIET_CALL = re.compile(r"\b(?:\w*log(?:ger|ging)?|print\w*|console|debug|info|warn(?:ing)?)\b", re.IGNORECASE)
C_LITERAL_OR_COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/', re.DOTALL)


class Mutant(typing.NamedTuple):
    """One change to one line: where it is, and the whole line before and after."""

    path: str
    line: int
    old: str
    new: str


class Failure(Exception):
    """Something other than a mutant stopped the run."""


def parse_args(argv):
    """The command line's options, with whatever follows -- as command."""
    split = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", help="what the branch is compared with")
    parser.add_argument("--source", action="append", default=[], help="file or directory to change; all by default")
    parser.add_argument("--exclude", help="regex of paths to leave alone")
    parser.add_argument("--setup", help="shell command run once in the copy")
    parser.add_argument("--build", help="shell command run before each test run")
    parser.add_argument("--allowed", type=int, default=0, help="how many mutants may survive")
    parser.add_argument("--limit", type=int, default=40, help="most mutants to try")
    parser.add_argument("--minutes", type=float, default=10, help="when to stop starting new ones")
    parser.add_argument("--link", action="append", default=[], help="ignored path to share with the copy")
    parser.add_argument("-j", "--jobs", type=int, default=1, help="copies to test in at once")
    args = parser.parse_args(argv[:split])
    args.command = argv[split + 1:]
    if not args.command:
        parser.error("no test command after --")
    return args


# What changed


def git(top, *args):
    """git's output in top, or None when it fails."""
    done = subprocess.run(["git", "-C", str(top), "-c", "core.quotepath=off", *args], capture_output=True, check=False)
    return done.stdout.decode(errors="replace") if done.returncode == 0 else None


def fork_point(top, base):
    """The commit the branch left base at, or origin's main branch when base is None."""
    for ref in [base] if base else MAIN_REFS:
        found = git(top, "merge-base", ref, "HEAD")
        if found:
            return found.strip()
    raise Failure(f"can't tell what changed since {base or 'origin/main'}: fetch it, or on GitHub check out with "
                  "fetch-depth: 2 and pass --base HEAD^1")


def new_files(top):
    """The files git neither tracks nor ignores, less CMake's build folders, which only work where they were made."""
    found = list(filter(None, (git(top, "ls-files", "--others", "--exclude-standard", "-z") or "").split("\0")))
    builds = tuple(path.removesuffix("CMakeCache.txt") for path in found if path.endswith("/CMakeCache.txt"))
    return [path for path in found if not path.startswith(builds)]


def changed_lines(top, start):
    """{path from top: the numbers of its lines that differ from start}, new files whole."""
    found, lines = {}, set()
    for line in (git(top, "diff", "-U0", "--no-ext-diff", "--no-color", "--no-renames", start) or "").splitlines():
        if line.startswith("+++ "):
            lines = found.setdefault(line[len("+++ b/"):], set())
        elif match := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line):
            first, count = int(match[1]), int(match[2] or 1)
            lines.update(range(first, first + count))
    return found | dict.fromkeys(new_files(top))


def is_source(path, sources, exclude):
    """Whether to change a file: code under the sources, not excluded, and no test unless named itself."""
    if not path.endswith(PYTHON + C_LIKE + SCRIPT) or exclude and re.search(exclude, path):
        return False
    under = any(source == "." or path.startswith(source + "/") for source in sources)
    return path in sources or under and not TESTS.search(path)


# What to change


def blank(text):
    """text with every character but its line ends made a tab, which no pattern matches."""
    return re.sub(r"[^\n]", "\t", text)


def masked_python(source):
    """A Python source with its strings and comments blanked, every other character in place."""
    lines = source.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    hidden = {tokenize.STRING, tokenize.COMMENT, getattr(tokenize, "FSTRING_MIDDLE", -1)}
    found = source
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type in hidden:
            first, last = (starts[row - 1] + column for row, column in (token.start, token.end))
            found = found[:first] + blank(found[first:last]) + found[last:]
    return found


def masked(path, source):
    """A source with its strings and comments blanked."""
    if path.endswith(PYTHON):
        return masked_python(source)
    return C_LITERAL_OR_COMMENT.sub(lambda match: blank(match.group()), source)


def swaps_for(path):
    """The (pattern, replacement) pairs for a file's language."""
    if path.endswith(PYTHON):
        return SWAPS + PYTHON_SWAPS
    family = C_LIKE if path.endswith(C_LIKE) else SCRIPT
    return SWAPS + C_SWAPS + [(C_RETURN, RETURNS[family])]


def without_call(path, code):
    """What to put in place of a line that is only a call, or None for any other line."""
    if not CALL.match(code) or QUIET_CALL.search(code.split("(")[0]) or code.count("(") != code.count(")"):
        return None
    if path.endswith(PYTHON):
        return "pass"
    return ";" if code.endswith(";") else None


def line_mutants(path, text, code):
    """Each changed version of one line, given it and its masked form."""
    indent = len(code) - len(code.lstrip(" \t"))
    body = code[indent:].rstrip()
    found = []
    for pattern, replacement in swaps_for(path):
        for match in pattern.finditer(body):
            first, last = indent + match.start(), indent + match.end()
            closing = ")" if replacement == "!(" else ""
            rest = text[last:]
            if closing:
                end = matching_parenthesis(code, last)
                rest = text[last:end] + closing + text[end:]
            found.append(text[:first] + replacement + rest)
    dropped = without_call(path, body)
    return found + ([text[:indent] + dropped] if dropped else [])


def matching_parenthesis(code, start):
    """Where the parenthesis open at start closes."""
    depth = 1
    for position in range(start, len(code)):
        depth += {"(": 1, ")": -1}.get(code[position], 0)
        if depth == 0:
            return position
    return len(code)


def compiles(source):
    """Whether Python source parses."""
    try:
        compile(source, "mutant", "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        return False
    return True


def with_line(source, mutant):
    """The source with the mutant's line in place of its own."""
    lines = source.splitlines(keepends=True)
    lines[mutant.line - 1] = mutant.new + "\n"
    return "".join(lines)


def file_mutants(path, source, numbers):
    """The mutants of a file's lines, all of them when numbers is None; first one from each line, then a second."""
    try:
        codes = masked(path, source).split("\n")
    except (SyntaxError, tokenize.TokenError):
        return []
    ranked = []
    for number, (text, code) in enumerate(zip(source.split("\n"), codes, strict=True), 1):
        if numbers is not None and number not in numbers or SKIP_MARK in text or "__name__" in code:
            continue
        mutants = [Mutant(path, number, text, new) for new in dict.fromkeys(line_mutants(path, text, code))]
        if path.endswith(PYTHON):
            mutants = [mutant for mutant in mutants if compiles(with_line(source, mutant))]
        ranked += enumerate(mutants)
    return [mutant for _, mutant in sorted(ranked, key=lambda pair: pair[0])]


def interleaved(groups):
    """The items of several lists, one from each in turn, so a limit cuts all of them alike."""
    longest = max(map(len, groups), default=0)
    return [group[index] for index in range(longest) for group in groups if index < len(group)]


# Trying them


def copy_repository(top, target, links):
    """A clone of top at target holding the working tree: tracked and new files, submodules, and the links."""
    subprocess.run(["git", "clone", "--quiet", "--shared", "--no-checkout", str(top), str(target)], check=True)
    git(target, "read-tree", "HEAD")
    tracked = (git(top, "ls-files", "--cached", "-z") or "").split("\0")
    for name in [*filter(None, tracked), *new_files(top)]:
        source, copy = top / name, target / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir() and not source.is_symlink():
            shutil.copytree(source, copy, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git"))
        elif source.exists() or source.is_symlink():
            shutil.copy2(source, copy, follow_symlinks=False)
    for name in links:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).symlink_to(top / name)


class Copy:
    """A copy of the repository to break and test in."""

    def __init__(self, args, top, target):
        self.args = args
        self.root = target
        self.cwd = target / Path.cwd().resolve().relative_to(top)
        self.timeout = None
        # Bytecode is matched to its source by size and second, which a mutant often shares
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("GITHUB_")}
        self.env |= {"PYTHONDONTWRITEBYTECODE": "1",
                     "PYTHONPATH": os.pathsep.join(filter(None, [str(self.cwd), os.environ.get("PYTHONPATH")]))}
        copy_repository(top, target, args.link)

    def run(self, command):
        """(whether a command passed, its output); one that runs too long, as in an endless loop, failed."""
        with subprocess.Popen(command, shell=isinstance(command, str), cwd=self.cwd, env=self.env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace",
                              start_new_session=True) as process:
            try:
                output, _ = process.communicate(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                output, _ = process.communicate()
        return process.returncode == 0, output

    def prepare(self):
        """Set the copy up and run the tests on it unbroken, which also says how long they may take."""
        for name, command in (("--setup", self.args.setup), ("--build", self.args.build), ("the tests", self.args.command)):
            start = time.monotonic()
            passed, output = self.run(command) if command else (True, "")
            if not passed:
                raise Failure(f"{name} failed in the copy before anything was changed:\n{output[-4000:]}")
        self.timeout = 10 + 4 * (time.monotonic() - start)

    def outcome(self, path, broken):
        """What becomes of the tests with a file's text broken: invalid, killed or survived."""
        file = self.root / path
        original = file.read_bytes()
        file.write_bytes(broken.encode(errors="surrogateescape"))
        limit = self.timeout
        try:
            self.timeout = None if self.args.build else limit
            if self.args.build and not self.run(self.args.build)[0]:
                return "invalid"
            self.timeout = limit
            return "survived" if self.run(self.args.command)[0] else "killed"
        finally:
            self.timeout = limit
            file.write_bytes(original)


class Session:
    """One run over the mutants, and its tallies."""

    def __init__(self, args, copies, sources):
        self.args = args
        self.sources = sources
        self.copies = queue.Queue()
        for copy in copies:
            self.copies.put(copy)
        self.deadline = time.monotonic() + args.minutes * 60
        self.results = {}
        self.unread = set()

    def in_copy(self, path, broken):
        """The outcome in whichever copy is free."""
        copy = self.copies.get()
        try:
            return copy.outcome(path, broken)
        finally:
            self.copies.put(copy)

    def check_read(self, path):
        """Note a file whose loss the tests don't notice at all, so its lines need no trying."""
        if time.monotonic() < self.deadline and self.in_copy(path, ")(\n" + self.sources[path]) == "survived":
            self.unread.add(path)

    def attempt(self, mutant):
        """Try one mutant, unless the time is up or no test reads its file."""
        if mutant.path in self.unread or time.monotonic() >= self.deadline:
            return
        outcome = self.in_copy(mutant.path, with_line(self.sources[mutant.path], mutant))
        self.results[mutant] = outcome
        print(f"{outcome:8} {mutant.path}:{mutant.line}: {mutant.new.strip()}", flush=True)

    def run(self, mutants):
        """Check that the tests read each file, then try each mutant."""
        with concurrent.futures.ThreadPoolExecutor(self.args.jobs) as pool:
            list(pool.map(self.check_read, dict.fromkeys(mutant.path for mutant in mutants)))
            list(pool.map(self.attempt, mutants))

    def problems(self):
        """(path, line, what the tests missed) for each unread file and surviving mutant."""
        found = [(path, 1, "no test notices when this file is broken") for path in self.unread]
        return sorted(found + [(mutant.path, mutant.line, f"no test fails when this is `{mutant.new.strip() or 'gone'}`")
                               for mutant, outcome in self.results.items() if outcome == "survived"])


# Reporting


def report(session, planned):
    """Print and annotate what the tests missed, and add the totals to the step summary."""
    outcomes = list(session.results.values())
    problems = session.problems()
    untried = planned - len(outcomes)
    summary = (f"mutation: {outcomes.count('killed')} caught, {len(problems)} missed, "
               f"{outcomes.count('invalid')} didn't build, {untried} not tried")
    print("\n" + summary)
    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    for path, line, message in problems:
        print(f"  {path}:{line}: {message}")
        if on_github:
            print(f"::error file={path},line={line}::{message}; add a test that does")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as out:
            out.write(f"### {summary}\n\n")
            out.writelines(f"- `{path}:{line}`: {message}\n" for path, line, message in problems)
            out.write("\n")
    if len(problems) > session.args.allowed:
        print("\nTo fix: add an assertion that fails for each change above, or delete the line if nothing needs it. "
              f"Mark one that changes nothing a caller can see with a comment, {SKIP_MARK}: why")
        return 1
    return 0


def plan(args, top):
    """(sources, mutants): the text of each changed file, and what to try, in order."""
    here = Path.cwd().resolve()
    wanted = [Path(os.path.normpath(here / source)).relative_to(top).as_posix() for source in args.source or ["."]]
    sources, groups = {}, []
    for path, numbers in sorted(changed_lines(top, fork_point(top, args.base)).items()):
        if is_source(path, wanted, args.exclude) and (top / path).is_file():
            sources[path] = (top / path).read_bytes().decode(errors="surrogateescape")
            groups.append(file_mutants(path, sources[path], numbers))
    return sources, interleaved(groups)


def main(argv=None):
    """Try the mutants; 1 when more survive than --allowed, 2 when they couldn't be tried."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        top = git(Path.cwd(), "rev-parse", "--show-toplevel")
        if top is None:
            raise Failure("not in a git repository")
        top = Path(top.strip()).resolve()
        sources, mutants = plan(args, top)
        if not mutants:
            print("mutation: no changed line to break")
            return 0
        with tempfile.TemporaryDirectory(prefix="ci-mutation-") as directory:
            jobs = min(args.jobs, len(mutants))
            copies = [Copy(args, top, Path(directory).resolve() / str(number)) for number in range(jobs)]
            with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
                list(pool.map(Copy.prepare, copies))
            session = Session(args, copies, sources)
            session.run(mutants[:args.limit])
        return report(session, len(mutants))
    except (Failure, subprocess.CalledProcessError) as error:
        print(f"ci-mutation: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
