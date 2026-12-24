"""Fail when a change loosens a quality gate rather than meeting it.

Usage: gate_guard.py --base REF [--allowed]

Compares the working tree, new files included, with REF and reports:
    - pytest-testrex settings: a raised baseline or limit, a rule, source or suite dropped, a
      check turned off, a longer list of exceptions, a dependency the layers used to forbid
    - ruff rules dropped or ignored, and coverage exclusions added, in pyproject.toml or ruff.toml
    - a coverage floor lowered or removed, or more findings allowed, in any script, workflow or config
    - a workflow that stops calling another, an action or a ci- check, switches a check off, or lets a step fail
    - a linter's config changed, or files added to a linter's ignore list
    - new comments that silence a linter, a type checker, a scanner or coverage, and skipped tests
    - fewer tests, unless the code they cover was deleted too

Moving a pin, lowering a baseline and tightening a limit are fine, and so is a baseline for a
rule this same change turns on. --allowed, or ALLOWED=true in the environment, reports without
failing; LABEL names the pull request label that sets it. On GitHub Actions each finding is an
annotation. Before pushing, run it with --base origin/main.
"""

import argparse
import collections
import fnmatch
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
import tomllib
import typing
from pathlib import Path, PurePosixPath


# The mode git records for a submodule, which has a commit and no text
SUBMODULE = "160000"


class Change(typing.NamedTuple):
    """One changed file: its path, and its text before and after, None where it didn't exist."""

    path: str
    old: str | None
    new: str | None


class Finding(typing.NamedTuple):
    """One loosened gate: the file, its line or 0 for the whole file, and what happened."""

    path: str
    line: int
    message: str


def git(*args, stdin="", index=None):
    """git's output for args, as text, using another index when given one."""
    env = os.environ | ({"GIT_INDEX_FILE": index} if index else {})
    result = subprocess.run(["git", *args], input=os.fsencode(stdin), env=env, capture_output=True, check=True)
    return result.stdout.decode(errors="replace")


def working_text(path):
    """The text of a file in the working tree, or None when it is gone or not a regular file."""
    return Path(path).read_text(encoding="utf-8", errors="replace") if Path(path).is_file() else None


def raw_diff(base):
    """git's list of what differs between base and the working tree, files not yet added included.

    They are marked as added in a copy of the index, so that git pairs one with the file it was renamed from.
    """
    # A nested repository is listed as a directory, and is no file of this one
    new = [path for path in git("ls-files", "--others", "--exclude-standard", "-z").split("\0") if path and not path.endswith("/")]
    with tempfile.TemporaryDirectory() as scratch:
        index = os.path.join(scratch, "index")
        shutil.copyfile(git("rev-parse", "--git-path", "index").rstrip("\n"), index)
        if new:
            git("--literal-pathspecs", "add", "--intent-to-add", "--pathspec-from-file=-", "--pathspec-file-nul",
                stdin="\0".join(new), index=index)
        return git("diff", "--raw", "--no-abbrev", "--no-ext-diff", "--relative", "-M", "-z", base, index=index)


def changes_since(base):
    """Every file that differs between base and the working tree; a renamed one is one change."""
    fields = iter(raw_diff(base).split("\0"))
    found = []
    for entry in filter(None, fields):
        old_mode, new_mode, old_blob, _, status = entry.lstrip(":").split(" ")
        path = next(fields)
        if status[0] in "RC":
            path = next(fields)
        if SUBMODULE not in (old_mode, new_mode):
            old = None if status[0] == "A" else git("cat-file", "blob", old_blob)
            found.append(Change(path, old, working_text(path)))
    return found


def line_of(text, wanted):
    """The number of the first line of text holding wanted, or 0."""
    return next((number for number, line in enumerate(text.splitlines(), 1) if wanted in line), 0)


# pytest-testrex settings, with the defaults of those whose value matters when unset

HIGHER_IS_LOOSER = {"max_lines": 900, "max_function_lines": 40, "max_nesting": 3, "max_module_lines": 900,
                    "max_dependencies": 20, "hub_dependents": 20, "max_hub_dependencies": 5,
                    "max_complexity": 12, "max_parameters": 6, "max_methods": 30, "min_duplicate_tokens": 70}
CHECKS_ON = {"ruff": True, "pylint_source": True, "require_tests": True, "check_coverage_config": True,
             "block_network": True, "ruff_format": False, "shuffle": False,
             "changed_line_coverage": False}
FEWER_IS_LOOSER = ("suites", "integration_suites", "library_rules", "signature_packages", "sealed_programs",
                   "standards", "library_targets", "require_tests_for", "js_sources", "lua_sources", "cpp_sources",
                   "architecture_sources", "design_sources", "type_sources", "js_type_sources", "dependency_sources",
                   "js_test_patterns", "lua_test_patterns", "cpp_test_patterns")
PATH_LISTS = ("library_targets", "require_tests_for", "js_sources", "lua_sources", "cpp_sources", "architecture_sources",
              "design_sources", "type_sources", "js_type_sources", "dependency_sources")
MORE_IS_LOOSER = ("tests_not_required", "wrapper_modules", "command_paths", "data_dirs", "meta_dirs",
                  "coverage_omit_allowed", "coverage_exclude_allowed", "dead_code_allowed", "js_entries",
                  "approved_dependencies")

# The settings each list of exceptions is an exception to; adding both at once loosens nothing
EXCUSES_FROM = {"wrapper_modules": ["wrappers"], "command_paths": ["standards"], "dead_code_allowed": ["design_sources"],
                "js_entries": ["design_sources"], "approved_dependencies": ["approved_dependencies"],
                "tests_not_required": ["library_targets", "require_tests_for"]}

# How strictly types are checked, the loosest first
TYPE_MODES = ("basic", "standard", "strict")

# The setting that turns on each rule that isn't one of the standards
ENABLED_BY = {"documented": "doc_style", "doc-sections": "doc_style", "doc-paraphrase": "doc_style",
              "doc-length": "doc_max_lines", "wrappers": "wrappers", "pylint-source": "library_targets",
              "file-cycles": "architecture_sources", "component-cycles": "architecture_sources",
              "god-modules": "architecture_sources", "layers": "layers",
              "complexity": "design_sources", "function-size": "design_sources", "parameters": "design_sources",
              "class-size": "design_sources", "duplication": "design_sources", "dead-code": "design_sources",
              "unused-exports": "design_sources", "unfinished": "design_sources", "types": "type_sources",
              "script-types": "js_type_sources", "dependencies": "dependency_sources",
              "approved-dependencies": "approved_dependencies"}


def exists(path):
    """Whether a configured path is still there, as written or without its extension."""
    return Path(path).exists() or any(Path(path).parent.glob(Path(path).name + ".*"))


def was_on(rule, table):
    """Whether a testrex table already held the code to a rule."""
    return bool(table.get(ENABLED_BY[rule])) if rule in ENABLED_BY else rule in table.get("standards", [])


def baseline_problems(old, new):
    """Each baseline that rose for a rule already on."""
    before = old.get("baseline", {})
    return [f"baseline {rule} raised from {before.get(rule, 0)} to {count}"
            for rule, count in new.get("baseline", {}).items() if count > before.get(rule, 0) and was_on(rule, old)]


def limit_problems(old, new):
    """Each limit that was raised, minimum that was lowered and check that was turned off."""
    found = [f"{name} raised from {old.get(name, default)} to {new.get(name, default)}"
             for name, default in HIGHER_IS_LOOSER.items() if new.get(name, default) > old.get(name, default)]
    if new.get("min_test_files", 1) < old.get("min_test_files", 1):
        found.append(f"min_test_files lowered from {old['min_test_files']} to {new.get('min_test_files', 1)}")
    # 0 sets no limit at all
    before, after = (table.get("doc_max_lines", 0) or float("inf") for table in (old, new))
    if after > before:
        found.append(f"doc_max_lines raised from {before} to {after}")
    found += [f"{name} turned off" for name, default in CHECKS_ON.items()
              if old.get(name, default) and not new.get(name, default)]
    before, after = (table.get("type_mode", "standard") for table in (old, new))
    if before in TYPE_MODES and after in TYPE_MODES[:TYPE_MODES.index(before)]:
        found.append(f"type_mode loosened from {before} to {after}")
    return found + (["doc_style turned off"] if old.get("doc_style") and not new.get("doc_style") else [])


def list_problems(old, new):
    """Each rule, source or wrapper dropped, and each exception added; a path that is gone is no loss."""
    found = []
    for name in FEWER_IS_LOOSER:
        if name in old:
            dropped = [item for item in old[name] if item not in new.get(name, [])]
            found += [f"{name} no longer holds {item}" for item in dropped if name not in PATH_LISTS or exists(item)]
    found += [f"{name} now also excuses {item}" for name in MORE_IS_LOOSER
              if name not in EXCUSES_FROM or any(map(old.get, EXCUSES_FROM[name]))
              for item in new.get(name, []) if item not in old.get(name, [])]
    if old.get("approved_dependencies") and not new.get("approved_dependencies"):
        found.append("approved_dependencies emptied, which approves any package")
    return found + [f"wrappers no longer covers {call}" for call in old.get("wrappers", {})
                    if call not in new.get("wrappers", {})]


def layer_numbers(table):
    """{path: its layer's number from the top} for a testrex table."""
    return {name.strip(): number for number, layer in enumerate(table.get("layers", [])) for name in layer.split("|")}


def layer_problems(old, new):
    """Each path dropped from the layers, and each dependency they used to forbid."""
    before, after = layer_numbers(old), layer_numbers(new)
    found = [f"layers no longer holds {name}" for name in before if name not in after and exists(name)]
    kept = [name for name in before if name in after]
    return found + [f"layers now lets {upper} depend on {lower}" for upper in kept for lower in kept
                    if upper != lower and after[upper] < after[lower] and before[upper] >= before[lower]]


def testrex_problems(old, new):
    """What changed for the looser between two [tool.testrex] tables."""
    if old and not new:
        return ["[tool.testrex] removed, which turns every rule off"]
    return [problem for check in (baseline_problems, limit_problems, list_problems, layer_problems)
            for problem in check(old, new)]


def as_items(value):
    """The entries of a list, or of a {file: rules} table as "file: rule"."""
    if isinstance(value, dict):
        return [f"{name}: {rule}" for name, rules in value.items() for rule in rules]
    return value or []


def ruff_problems(old, new):
    """Each ruff rule dropped, and each rule or file newly ignored; settings may sit at the top or in lint."""
    before, after = ({**table, **table.get("lint", {})} for table in (old, new))
    found = [f"ruff {name} no longer holds {rule}" for name in ("select", "extend-select")
             for rule in as_items(before.get(name)) if rule not in as_items(after.get(name))]
    return found + [f"ruff {name} now also holds {item}"
                    for name in ("ignore", "extend-ignore", "per-file-ignores", "extend-per-file-ignores",
                                 "exclude", "extend-exclude")
                    for item in as_items(after.get(name)) if item not in as_items(before.get(name))]


def deptry_problems(old, new):
    """Each package, rule or path deptry newly passes over."""
    return [f"deptry {name} now also holds {item}" for name in ("ignore", "per_rule_ignores", "exclude", "extend_exclude")
            for item in as_items(new.get(name)) if item not in as_items(old.get(name))]


def coverage_problems(old, new):
    """Each coverage exclusion added."""
    return [f"coverage {name} now also holds {item}" for section, name in [
                ("run", "omit"), ("report", "omit"), ("report", "exclude_lines"), ("report", "exclude_also")]
            for item in new.get(section, {}).get(name, []) if item not in old.get(section, {}).get(name, [])]


def read_toml(text):
    """A TOML file's table; empty when it is missing or doesn't parse, which the lint reports."""
    try:
        return tomllib.loads(text or "")
    except tomllib.TOMLDecodeError:
        return {}


def settings_findings(changes):
    """What the changes loosen in each pyproject.toml and ruff.toml."""
    found = []
    for change in changes:
        name = PurePosixPath(change.path).name
        old, new = read_toml(change.old), read_toml(change.new)
        problems = []
        if name == "pyproject.toml":
            old, new = old.get("tool", {}), new.get("tool", {})
            problems = (testrex_problems(old.get("testrex", {}), new.get("testrex", {}))
                        + ruff_problems(old.get("ruff", {}), new.get("ruff", {}))
                        + coverage_problems(old.get("coverage", {}), new.get("coverage", {})))
            # Turning the check on may come with what it is to pass over
            if "deptry" in old or old.get("testrex", {}).get("dependency_sources"):
                problems += deptry_problems(old.get("deptry", {}), new.get("deptry", {}))
        elif name in ("ruff.toml", ".ruff.toml"):
            problems = ruff_problems(old, new)
        found += [Finding(change.path, 0, problem) for problem in problems]
    return found


# Floors and workflows, read as text

FLOOR = re.compile(r"(?P<name>[\w-]*(?:fail[-_]under|floor|min[-_]?coverage))[\"']?[ \t]*[:= \t][ \t]*[\"']?"
                   r"(?P<value>\d+(?:\.\d+)?)", re.IGNORECASE)
# How many findings each check that takes a count lets pass
ALLOWANCE = re.compile(r"(?:--allowed[ =]|\bmutation-allowed:\s*)[\"']?(\d+)")
ALLOWANCE_USER = re.compile(r"\bci-(?:cppcheck|headers|mutation)\b|\bmutation-source:")
FLOOR_FILES = ("*.sh", "*.yml", "*.yaml", "*.toml", "*.cfg", "*.ini", "*.json", "*.cmake", "CMakeLists.txt",
               ".coveragerc", "Makefile")
# What a workflow runs: other workflows, actions, and build-env's checks
USES = re.compile(r"(?:^\s*(?:- )?uses:\s*|\b(?=ci-(?:clang-tidy|cppcheck|headers|sanitize|cpp-coverage|mutation)\b))([^\s@#]+)",
                  re.MULTILINE)
SWITCHED_OFF = re.compile(
    r"^\s*(?:- )?(?:continue-on-error:\s*true|(?:shellcheck|markdown|json|toml|yaml|actionlint|powershell|clang-format"
    r"|pinned-runners|inline-scripts|zizmor|gitleaks|tracked-files|ruff|coverage|config-scan|page-heap):\s*false)\b|\|\|\s*(?:true|:)\s*$")


def is_named(path, patterns):
    """Whether a file's name matches any of the patterns."""
    return any(fnmatch.fnmatchcase(PurePosixPath(path).name, pattern) for pattern in patterns)


def floors(text):
    """{name: the values it is given, lowest first} for each coverage floor in a text."""
    found = collections.defaultdict(list)
    for match in FLOOR.finditer(text or ""):
        found[match["name"].strip("-").lower()].append(float(match["value"]))
    return {name: sorted(values) for name, values in found.items()}


def floor_problems(old, new):
    """Each floor in the old text that the new one lowers or no longer has."""
    after = floors(new)
    found = []
    for name, values in floors(old).items():
        if name not in after:
            found.append(f"{name} removed; it was {values[0]:g}")
        elif after[name][0] < values[0]:
            found.append(f"{name} lowered from {values[0]:g} to {after[name][0]:g}")
    return found


def allowance_problems(old, new):
    """Whether more findings are allowed than before, in a file that already ran a check with a count."""
    if not ALLOWANCE_USER.search(old or ""):
        return []
    before, after = (max(map(int, ALLOWANCE.findall(text or "")), default=0) for text in (old, new))
    return [f"allowed findings raised from {before} to {after}"] if after > before else []


def floor_findings(changes):
    """Each coverage floor lowered, or gone from a file that is still there, and each allowance raised."""
    return [Finding(change.path, 0, problem) for change in changes
            if change.new is not None and is_named(change.path, FLOOR_FILES)
            for problem in floor_problems(change.old, change.new) + allowance_problems(change.old, change.new)]


def is_workflow(path):
    """Whether a path is a GitHub workflow."""
    return path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml"))


def workflow_findings(changes):
    """Each workflow or action no longer called from any changed workflow, and each line that lets a check pass."""
    changes = [change for change in changes if is_workflow(change.path)]
    before, after = (collections.Counter(use for change in changes for use in USES.findall(text(change) or ""))
                     for text in (lambda change: change.old, lambda change: change.new))
    found = []
    for change in changes:
        gone = {use for use in USES.findall(change.old or "") if after[use] < before[use]
                and use not in USES.findall(change.new or "")}
        found += [Finding(change.path, 0, f"no longer runs {use}") for use in sorted(gone)]
        known = collections.Counter(line.strip() for line in (change.old or "").splitlines())
        for number, line in enumerate((change.new or "").splitlines(), 1):
            known[line.strip()] -= 1
            if SWITCHED_OFF.search(line) and known[line.strip()] < 0:
                found.append(Finding(change.path, number, f"lets a check be skipped or fail: {line.strip()}"))
    return found


# Linter configs, whose meaning isn't compared: any change to one is for a person to look at

CONFIGS = (".clang-tidy", ".clang-format", ".eslintrc*", "eslint.config.*", "*pylintrc", ".luacheckrc", ".coveragerc",
           ".shellcheckrc", ".yamllint*", ".markdownlint*", ".rumdl.toml", "PSScriptAnalyzerSettings.psd1", "zizmor.yml",
           ".pre-commit-config.yaml", "mypy.ini", "pyrightconfig.json")
IGNORE_LISTS = (".clang-format-ignore", ".clang-tidy-ignore", ".eslintignore", ".gitleaks.toml", ".gitleaksignore",
                ".pip-audit-ignore", ".trivyignore*")


def meaning(text):
    """A config's lines without blank ones and comments."""
    lines = [line.strip() for line in (text or "").splitlines()]
    return [line for line in lines if line and not line.startswith(("#", "//"))]


def config_findings(changes):
    """Each linter config changed or deleted, and each ignore list added to."""
    found = []
    for change in changes:
        old, new = meaning(change.old), meaning(change.new)
        if is_named(change.path, IGNORE_LISTS):
            found += [Finding(change.path, line_of(change.new, line), f"now also ignores: {line}")
                      for line in new if line not in old]
        elif is_named(change.path, CONFIGS) and change.old is not None and old != new:
            found.append(Finding(change.path, 0, "linter config " + ("deleted" if change.new is None else "changed")))
    return found


# Comments that silence a check, and tests that don't run

CODE = ("*.py", "*.c", "*.cc", "*.cpp", "*.cxx", "*.h", "*.hh", "*.hpp", "*.hxx", "*.js", "*.mjs", "*.cjs", "*.jsx",
        "*.ts", "*.tsx", "*.mts", "*.cts", "*.lua", "*.sh", "*.bash", "*.ps1", "*.yml", "*.yaml", "*.toml", "Dockerfile")
SUPPRESSION = re.compile(
    r"#\s*noqa\b.*|#\s*type:\s*ignore.*|#\s*pyright:\s*(?:ignore|basic).*|#\s*pylint:\s*(?:disable|skip-file).*"
    r"|#\s*pragma:\s*no\s*(?:cover|branch).*|#\s*fmt:\s*(?:off|skip).*|#\s*shellcheck\s+disable.*|#\s*zizmor:\s*ignore.*"
    r"|#\s*yamllint\s+disable.*|\bNOLINT(?:NEXTLINE|BEGIN)?\b.*|\bcppcheck-suppress.*|\bclang-format off\b"
    r"|\b[LG]COVR?_EXCL_(?:LINE|START|BR_LINE|BR_START).*|\beslint-disable.*|@ts-(?:ignore|expect-error|nocheck)\b"
    r"|\bjscpd:ignore-start\b|(?:#|//)\s*no-mutate\b.*|#\s*inline-script:.*|\b(?:istanbul|c8|v8|node:coverage)\s+(?:ignore|disable).*|--\s*luacheck:\s*(?:ignore|no\b).*|\bgitleaks:allow\b"
    r"|@pytest\.mark\.(?:skip|xfail)\b|\bGTEST_SKIP\(\)|\bTEST\w*\(\s*(?:\w+\s*,\s*)?DISABLED_\w+"
    r"|\b(?:it|test|describe)\.(?:skip|todo)\b")


def readable_lines(path, text):
    """(line number, text) to look for suppressions in: every line, but of Python only comments
    and decorators, since a string that names a suppression silences nothing."""
    lines = list(enumerate((text or "").splitlines(), 1))
    if not path.endswith(".py"):
        return lines
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text or "").readline))
    except (tokenize.TokenError, SyntaxError):
        return lines
    comments = [(token.start[0], token.string) for token in tokens if token.type == tokenize.COMMENT]
    return comments + [(number, line) for number, line in lines if line.lstrip().startswith("@") and "#" not in line]


def suppressions(path, text):
    """(what is silenced, line number) for each suppression in a file's text."""
    return [(match.group().rstrip(" */"), number) for number, line in readable_lines(path, text)
            for match in [SUPPRESSION.search(line)] if match]


def suppression_findings(changes):
    """Each suppression beyond those of the same kind the changes removed, so moved code is fine."""
    changes = [change for change in changes if is_named(change.path, CODE)]
    spare = collections.Counter(silenced for change in changes for silenced, _ in suppressions(change.path, change.old))
    found = []
    for change in changes:
        for silenced, number in suppressions(change.path, change.new):
            spare[silenced] -= 1
            if spare[silenced] < 0:
                found.append(Finding(change.path, number, f"new suppression: {silenced}"))
    return found


TEST_FILES = ("test_*.py", "*_test.py", "*.test.*", "*_test.*", "*_spec.*")
TEST = re.compile(r"^\s*(?:async\s+)?def\s+test_|^\s*(?:TYPED_)?TEST(?:_[FP])?\s*\(|^\s*(?:it|test)\s*\(", re.MULTILINE)


def covered_names(path):
    """The source names a test file may cover: its own without the test part, and its directory's."""
    file = PurePosixPath(path)
    return {re.sub(r"^test_|[._](?:test|spec)$", "", name) for name in (file.stem, file.parent.name)}


def test_findings(changes):
    """The files that lost tests, when the changes leave fewer overall, less those whose source was deleted."""
    deleted = {PurePosixPath(change.path).stem for change in changes
               if change.new is None and not is_named(change.path, TEST_FILES)}
    lost = {change.path: len(TEST.findall(change.old or "")) - len(TEST.findall(change.new or "")) for change in changes
            if is_named(change.path, TEST_FILES) and not covered_names(change.path) & deleted}
    if sum(lost.values()) <= 0:
        return []
    return [Finding(path, 0, f"{count} fewer test(s)") for path, count in lost.items() if count > 0]


FINDERS = (settings_findings, floor_findings, workflow_findings, config_findings, suppression_findings, test_findings)


def report(findings, allowed, label):
    """Print each finding, as an annotation on GitHub Actions, and what to do about them."""
    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    for finding in findings:
        place = finding.path + (f":{finding.line}" if finding.line else "")
        if on_github:
            line = f",line={finding.line}" if finding.line else ""
            print(f"::{'warning' if allowed else 'error'} file={finding.path}{line}::{finding.message}")
        else:
            print(f"{place}: {finding.message}")
    if not findings:
        print("No quality gate was loosened")
    elif allowed:
        print(f"{len(findings)} gate(s) loosened, which this change is allowed to do")
    else:
        print(f"{len(findings)} gate(s) loosened. Undo each one and fix the code so that it passes the gate as it was. "
              f"If the gate itself is wrong, stop and ask a maintainer, who can add the {label!r} label.")


def main(argv=None):
    """Report what the change loosens; 1 when it does and isn't allowed to."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="the commit or branch the change starts from")
    parser.add_argument("--allowed", action="store_true", default=os.environ.get("ALLOWED") == "true",
                        help="report without failing")
    args = parser.parse_args(argv)
    changes = changes_since(git("merge-base", args.base, "HEAD").strip())
    findings = [finding for find in FINDERS for finding in find(changes)]
    report(findings, args.allowed, os.environ.get("LABEL", "gate-change"))
    return 1 if findings and not args.allowed else 0


if __name__ == "__main__":
    sys.exit(main())
