"""Run a repo's gates before a push: what its pull request workflows check, quickest first.

Usage:
    gates.py [REPO] [--keep-going] [--only NAME] [--skip NAME] [--gate-change] [--list] [--hook]

Stops at the first gate that fails, with what it said. The gates and their inputs are read from
REPO's .github/workflows, and a repo adds its own, such as a build, in its pyproject.toml:

    [tool.workflows.gates]
    "C++" = "./gates.sh"

The tools, and REPO's Python with its locked test requirements, are installed on the first run
under ~/.cache/nearlytrex-workflows, as CI installs them, and again only when a lock changes.

--hook is for an agent's hook that runs when it says it is done, such as Claude Code's Stop hook. A
failure goes to standard error with exit status 2, which hands it back to the agent. It says nothing
and passes when nothing changed since the last run: what passed needs no second run, and an agent
that changed nothing after a failure has given up, so a person should look.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import gate_plan
from library_modules import LIBRARY_ROOT

# Most lines of a failure to show; the whole of it is kept in a file
SHOWN = 150
TOOL_LOCKS = ("actions/setup-tools/requirements.txt", "actions/clang-format/requirements.txt")
# The gates that run in the project's own Python
PROJECT_RANKS = (gate_plan.TESTS, gate_plan.SLOW)
COVERAGE_LOCK = "actions/coverage/requirements.txt"
READ_YAML = "import json, sys, yaml; print(json.dumps([yaml.safe_load(open(path, encoding='utf-8')) for path in sys.argv[1:]]))"

# A GitHub annotation, which is for a pull request's page, and the parts of it a reader needs
ANNOTATION = re.compile(r"^::(?:error|warning|notice)(?: (?P<fields>[^:]*(?::(?!:)[^:]*)*))?::(?P<message>.*)$")


class GatesError(Exception):
    """The gates could not be run at all."""


# Installing


def cache_root():
    """Where what this installs is kept."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "nearlytrex-workflows"


def digest(*parts):
    """A short name for some bytes."""
    found = hashlib.sha256()
    for part in parts:
        found.update(len(part).to_bytes(8, "big") + part)
    return found.hexdigest()[:16]


def checked(command, **options):
    """Run an installer, raising GatesError with what it said when it fails."""
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False, **options)
    if done.returncode:
        raise GatesError(f"{' '.join(map(str, command[:6]))} failed:\n{done.stdout[-4000:]}")


def pip_install(python, *arguments, **options):
    """Install into the environment of a Python."""
    checked([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *arguments], **options)


def environment(kind, key, interpreter, fill):
    """The bin directory of the environment kept for a kind and key, made and filled when it isn't there.

    Others of its kind are of an older lock, and are deleted."""
    home = cache_root() / f"{kind}-{key}"
    ready = home / "ready"
    if not ready.is_file():
        for old in cache_root().glob(f"{kind}-*"):
            shutil.rmtree(old)
        print(f"Installing what the gates need into {home}", file=sys.stderr)
        home.parent.mkdir(parents=True, exist_ok=True)
        checked([interpreter, "-m", "venv", str(home)])
        fill(home / "bin" / "python")
        ready.touch()
    return home / "bin"


def tools_directory():
    """Where the library's own tools are, from the same locks its actions install."""
    locks = [LIBRARY_ROOT / lock for lock in TOOL_LOCKS]

    def fill(python):
        for lock in locks:
            pip_install(python, "--require-hashes", "--no-deps", "-r", str(lock))
    return environment("tools", digest(*(lock.read_bytes() for lock in locks)), sys.executable, fill)


def project_python(root, wanted):
    """A Python with the project and its test requirements, as python-ci installs them."""
    directory = (root / wanted.directory).resolve()
    inputs = [path.read_bytes() for path in (directory / wanted.lock, directory / "pyproject.toml", LIBRARY_ROOT / COVERAGE_LOCK)
              if path.is_file()]
    if wanted.node and not (directory / "node_modules").is_dir():
        checked(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=directory)

    def fill(python):
        checked([str(python), str(LIBRARY_ROOT / "actions/python-install/install_project.py")], cwd=directory,
                env=os.environ | {"LOCK": wanted.lock})
        pip_install(python, "--require-hashes", "--no-deps", "-r", str(LIBRARY_ROOT / COVERAGE_LOCK))
    interpreter = shutil.which(f"python{wanted.version}") or sys.executable
    kind = f"project-{digest(str(directory).encode(), wanted.version.encode())}"
    return environment(kind, digest(*inputs), interpreter, fill) / "python"


def read_workflows(directory, python):
    """{file: parsed workflow} for a folder, read by the tools' Python, which has a YAML parser."""
    paths = sorted(directory.glob("*.y*ml"))
    done = subprocess.run([str(python), "-c", READ_YAML, *map(str, paths)], capture_output=True, text=True, check=False)
    if done.returncode:
        raise GatesError(f"a workflow in {directory} does not parse:\n{done.stderr[-2000:]}")
    return dict(zip([path.name for path in paths], json.loads(done.stdout), strict=True))


# Running


def readable(line):
    """A line of output, an annotation told as "file:line: message"."""
    match = ANNOTATION.match(line)
    if match is None:
        return line
    fields = dict(field.split("=", 1) for field in (match["fields"] or "").split(",") if "=" in field)
    place = ":".join(fields[name] for name in ("file", "line") if name in fields)
    message = match["message"].replace("%0A", "\n").replace("%0D", "").replace("%25", "%")
    return message if not place or message.startswith(place) else f"{place}: {message}"


def run_environment(root, gate, scratch):
    """The environment a gate runs in, with its own programs and the repo's node ones first on PATH."""
    directory = (root / gate.directory).resolve()
    paths = [str(directory / "node_modules" / ".bin"), os.environ.get("PATH", "")]
    if gate.programs:
        paths.insert(0, gate.programs)
    kept = {name: value for name, value in os.environ.items() if name not in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "VIRTUAL_ENV")}
    return kept | {"PATH": os.pathsep.join(paths), "COVERAGE_FILE": str(scratch / "coverage")} | dict(gate.env)


def run_gate(root, gate, scratch):
    """(whether a gate passed, what it said)."""
    done = subprocess.run(gate.command, cwd=root / gate.directory, env=run_environment(root, gate, scratch), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", check=False)
    return done.returncode == 0, "\n".join(map(readable, done.stdout.splitlines()))


def shown(text, log):
    """The end of what a gate said, and the file with all of it when that is not everything."""
    log.write_text(text + "\n", encoding="utf-8")
    lines = text.splitlines()
    return text if len(lines) <= SHOWN else "\n".join([f"... the first {len(lines) - SHOWN} lines are in {log}", *lines[-SHOWN:]])


def run_all(root, gates, scratch, keep_going=False):
    """Run each gate, telling how it went on standard error; what the failed ones said."""
    failures = []
    for gate in gates:
        if gate.missing:
            print(f"skip  {gate.name}: {gate.missing}", file=sys.stderr)
            continue
        started = time.monotonic()
        passed, text = run_gate(root, gate, scratch)
        print(f"{'ok  ' if passed else 'FAIL'}  {gate.name} ({time.monotonic() - started:.1f}s)", file=sys.stderr)
        if not passed:
            failures.append(f"{gate.name} failed:\n{shown(text, scratch / 'failure.log')}")
            if not keep_going:
                break
    return failures


# A hook


def git(root, *arguments):
    """git's output in a repo, as bytes."""
    return subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, check=True).stdout


def state_of(root):
    """A name for the checkout as it is now, edits and new files included."""
    new = sorted(filter(None, git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0")))
    texts = [path.read_bytes() for path in (root / os.fsdecode(name) for name in new) if path.is_file()]
    return digest(git(root, "rev-parse", "HEAD"), git(root, "diff", "HEAD", "--binary", "--no-ext-diff"), *new, *texts)


def is_untouched(root):
    """Whether a checkout holds nothing the main branch doesn't."""
    ref = gate_plan.fork_ref(root)
    return bool(ref) and not git(root, "status", "--porcelain") and not git(root, "rev-list", "-n", "1", f"{ref}..HEAD")


def hook(root, scratch, run):
    """Run the gates for an agent about to stop: 0 to let it, or 2 to give it the failure."""
    last, state = scratch / "state", state_of(root)
    if is_untouched(root) or last.is_file() and last.read_text(encoding="utf-8") == state:
        return 0
    failures = run()
    # A gate may itself write to the checkout, so this is how the agent finds it
    last.write_text(state_of(root), encoding="utf-8")
    if failures:
        print("\n\n".join(failures) + "\n\nFix this, then finish.", file=sys.stderr)
    return 2 if failures else 0


# The command


def parse_args(argv):
    """The command line's options."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("repo", nargs="?", type=Path, default=Path("."), help="the checkout; the current directory by default")
    parser.add_argument("--keep-going", action="store_true", help="run every gate, whatever fails")
    parser.add_argument("--only", action="append", default=[], metavar="NAME", help="run only this gate; repeatable")
    parser.add_argument("--skip", action="append", default=[], metavar="NAME", help="leave this gate out; repeatable")
    parser.add_argument("--gate-change", action="store_true", help="allow a gate to be loosened, as the gate-change label does")
    parser.add_argument("--list", action="store_true", help="say what would run, and run nothing")
    parser.add_argument("--hook", action="store_true", help="answer an agent's hook")
    return parser.parse_args(argv)


def chosen(gates, only, skip):
    """The gates asked for; a name none has is an error, since it would quietly check nothing."""
    names = {gate.name.lower() for gate in gates}
    if unknown := [name for name in only + skip if name.lower() not in names]:
        raise GatesError(f"no gate is named {', '.join(unknown)}; there are: {', '.join(gate.name for gate in gates)}")
    wanted, left_out = ({name.lower() for name in given} for given in (only, skip))
    return [gate for gate in gates if (not wanted or gate.name.lower() in wanted) and gate.name.lower() not in left_out]


def planned(root, args):
    """(the gates to run, the jobs only GitHub runs)."""
    tools = tools_directory()
    repo = gate_plan.Repo(root, tools, gate_plan.fork_ref(root))
    workflows, library = (read_workflows(base / ".github" / "workflows", tools / "python") for base in (root, LIBRARY_ROOT))
    gates, elsewhere = gate_plan.plan(repo, workflows, library, lambda wanted: "python")
    gates = chosen(gates, args.only, args.skip)
    if not args.list and any(gate.rank in PROJECT_RANKS for gate in gates):
        gates, _ = gate_plan.plan(repo, workflows, library, lambda wanted: project_python(root, wanted))
        gates = chosen(gates, args.only, args.skip)
    if args.gate_change:
        gates = [gate._replace(env=(*gate.env, ("ALLOWED", "true"))) if gate.name == "Gate Guard" else gate for gate in gates]
    return gates, elsewhere


def answer(root, args):
    """Do what the command line asks, and the exit status."""
    scratch = cache_root() / f"runs-{digest(str(root).encode())}"
    scratch.mkdir(parents=True, exist_ok=True)
    if args.hook:
        return hook(root, scratch, lambda: run_all(root, planned(root, args)[0], scratch, args.keep_going))
    gates, elsewhere = planned(root, args)
    if args.list:
        print("\n".join(gate.name + (f" (skipped: {gate.missing})" if gate.missing else "") for gate in gates))
    failures = [] if args.list else run_all(root, gates, scratch, args.keep_going)
    if elsewhere and not failures:
        print(f"Only GitHub runs: {', '.join(elsewhere)}")
    print("\n\n".join(failures), end="\n" if failures else "")
    return 1 if failures else 0


def main(argv=None):
    """Run the gates; 1 when one fails, or 2 for a hook. One that can't run at all lets a hook pass."""
    args = parse_args(argv)
    try:
        root = Path(os.fsdecode(git(args.repo, "rev-parse", "--show-toplevel")).strip())
        return answer(root, args)
    except (GatesError, subprocess.CalledProcessError, OSError) as error:
        print(f"The gates could not run: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
