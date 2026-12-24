"""Run Cppcheck over a compilation database and hold its findings to a count that only falls.

On PATH as ci-cppcheck after build-env (see build_env.py).

Usage: ci-cppcheck -p BUILD_DIR [--files REGEX] [--exclude REGEX] [--enable CHECKS]
                   [--allowed COUNT] [--cache-dir DIR] [--cppcheck BINARY] [-j JOBS] [-- ARGS...]

Checks the files ci-clang-tidy would: every one in BUILD_DIR/compile_commands.json under the
current directory but outside BUILD_DIR, or those --files matches, less those --exclude
matches. Findings in headers count where the header is under the current directory too, and
--exclude leaves out both. Errors are always reported; --enable names what else, by default
warning,performance,portability.

More findings than --allowed (0) fail, and so do fewer, until the count is lowered to match,
so a fix is never lost. A file Cppcheck can't parse is an error like any other, since nothing
after it was checked; ARGS go to Cppcheck, such as -DMACRO= for one it can't see through. An
inline "cppcheck-suppress id" comment is honoured. --cache-dir keeps Cppcheck's own analysis
of each file, for cpp-build's rolling-cache-paths.
"""

import argparse
import collections
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import typing
from pathlib import Path

# Tabs, which no path or message holds
TEMPLATE = "{file}\\t{line}\\t{column}\\t{severity}\\t{id}\\t{message}"


class Finding(typing.NamedTuple):
    """One of Cppcheck's findings, its file relative to the current directory when under it."""

    file: str
    line: int
    column: int
    severity: str
    check: str
    message: str


def load_clang_tidy():
    """The ci_clang_tidy.py beside this file, which chooses the files."""
    spec = importlib.util.spec_from_file_location("ci_clang_tidy", Path(__file__).with_name("ci_clang_tidy.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci_clang_tidy = load_clang_tidy()


def parse_args(argv):
    """The command line's options, with whatever follows -- as args."""
    split = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-p", dest="build_dir", type=Path, required=True,
                        help="directory with compile_commands.json")
    parser.add_argument("--files", help="regex of the files to check")
    parser.add_argument("--exclude", help="regex of files to leave out")
    parser.add_argument("--enable", default="warning,performance,portability", help="checks beside errors")
    parser.add_argument("--allowed", type=int, default=0, help="how many findings there are to be")
    parser.add_argument("--cache-dir", type=Path, help="where Cppcheck keeps its analysis")
    parser.add_argument("--cppcheck", default=os.environ.get("CPPCHECK", "cppcheck"))
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args(argv[:split])
    args.args = argv[split + 1:]
    return args


def run_cppcheck(args, database):
    """The finished Cppcheck run over the database's files."""
    command = [args.cppcheck, f"--project={database}", f"--enable={args.enable}", "--inline-suppr", "--quiet",
               f"--template={TEMPLATE}", "--template-location=", "-j", str(args.jobs)]
    if args.cache_dir:
        args.cache_dir.mkdir(parents=True, exist_ok=True)
        command.append(f"--cppcheck-build-dir={args.cache_dir}")
    return subprocess.run([*command, *args.args], capture_output=True, text=True, check=False)


def read_findings(output, build_dir, exclude):
    """Each finding once, sorted: a header's is reported for every file that includes it."""
    root = Path.cwd().resolve()
    found = set()
    for line in output.splitlines():
        fields = line.split("\t", 5)
        if len(fields) != 6 or fields[3] == "information":
            continue
        path = Path(fields[0]).resolve()
        ours = path.is_relative_to(root) and not path.is_relative_to(build_dir)
        if ours and not (exclude and re.search(exclude, str(path))):
            found.add(Finding(ci_clang_tidy.display(path), int(fields[1]), int(fields[2]), *fields[3:]))
    return sorted(found)


def report(findings, annotate):
    """Print each finding, as an error annotation too when annotate is set."""
    for found in findings:
        print(f"{found.file}:{found.line}:{found.column}: {found.severity}: {found.message} [{found.check}]")
        if annotate:
            print(f"::error file={found.file},line={found.line},col={found.column}::{found.message} [{found.check}]")


def verdict(count, allowed):
    """What is wrong with the count, or an empty string."""
    if count > allowed:
        return f"{count} findings, {allowed} allowed: fix the new ones"
    if count < allowed:
        return f"{count} findings, fewer than the {allowed} allowed: lower --allowed to {count} so they stay fixed"
    return ""


def summarize(files, findings, problem, elapsed):
    """Print the totals by check, and add them to the step summary."""
    summary = f"cppcheck: {files} files, {len(findings)} findings in {elapsed:.0f}s"
    checks = collections.Counter(found.check for found in findings).most_common()
    print("\n" + summary)
    for check, count in checks:
        print(f"  {count:5}  {check}")
    if problem:
        print(f"\nci-cppcheck: {problem}")
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as out:
            out.write(f"### {summary}\n\n" + (f"**{problem}**\n\n" if problem else ""))
            if checks:
                out.write("| Check | Findings |\n|---|---|\n")
                out.writelines(f"| `{check}` | {count} |\n" for check, count in checks)
                out.write("\n")


def main(argv=None):
    """Check the chosen files; 1 when the count is not the allowed one, 2 when Cppcheck couldn't run."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    args.build_dir = args.build_dir.resolve()
    database = args.build_dir / "compile_commands.json"
    if not database.is_file():
        print(f"ci-cppcheck: no {database}; configure with CMAKE_EXPORT_COMPILE_COMMANDS=ON", file=sys.stderr)
        return 2
    chosen = ci_clang_tidy.select(json.loads(database.read_text()), args.build_dir, args.files, args.exclude)
    if not chosen:
        print(f"ci-cppcheck: no file to check in {database}", file=sys.stderr)
        return 2

    start = time.monotonic()
    with tempfile.TemporaryDirectory() as directory:
        ours = Path(directory, "compile_commands.json")
        ours.write_text(json.dumps([entry for _, entry in chosen]), encoding="utf-8")
        finished = run_cppcheck(args, ours)
    if finished.returncode:
        print(f"ci-cppcheck: cppcheck failed\n{finished.stdout}{finished.stderr}", file=sys.stderr)
        return 2
    findings = read_findings(finished.stderr, args.build_dir, args.exclude)
    problem = verdict(len(findings), args.allowed)
    report(findings, os.environ.get("GITHUB_ACTIONS") == "true" and len(findings) > args.allowed)
    summarize(len(chosen), findings, problem, time.monotonic() - start)
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
