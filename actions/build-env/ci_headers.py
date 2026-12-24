"""Compile every C and C++ header by itself, so none needs another included before it.

On PATH as ci-headers after build-env (see build_env.py).

Usage: ci-headers -p BUILD_DIR [--files REGEX] [--exclude REGEX] [--allowed COUNT] [-j JOBS]

A header that uses a name it doesn't include works until someone reorders the includes above it.
Each tracked header under the current directory but outside BUILD_DIR, or those --files matches,
less those --exclude matches, is included twice in an otherwise empty source, so one without a
guard fails too. The compiler and flags are those BUILD_DIR/compile_commands.json has for the
source nearest the header, less any header it forces into every source.

More failing headers than --allowed (0) fail, and so do fewer, until the count is lowered to
match. Needs GCC or Clang, as a build with cl or clang-cl would need its own options.
"""

import argparse
import concurrent.futures
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import typing
from pathlib import Path

HEADERS = ("*.h", "*.hh", "*.hpp", "*.hxx")
C_SOURCE = ".c"
WINDOWS_COMPILERS = ("cl", "clang-cl")
ERROR = re.compile(r"^(?P<place>.+?:\d+):(?:\d+:)? (?:fatal )?error: (?P<message>.*)$", re.MULTILINE)

# Options for the build's own files: dependencies, precompiled and forced headers, modules
WITH_VALUE = ("-MF", "-MT", "-MQ", "-include", "-include-pch", "-imacros")
ALONE = re.compile(r"-M[DMGP]*|-M[FTQ].+|-Winvalid-pch|-fpch-.*|-fmodule.*|-fdeps-.*|@.*")


class Source(typing.NamedTuple):
    """One source of the compilation database, and what compiles it."""

    path: Path
    directory: str
    arguments: list[str]


def load_cppcheck():
    """The ci_cppcheck.py beside this file, which holds a count both ways."""
    spec = importlib.util.spec_from_file_location("ci_cppcheck", Path(__file__).with_name("ci_cppcheck.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci_cppcheck = load_cppcheck()
ci_clang_tidy = ci_cppcheck.ci_clang_tidy


def parse_args(argv):
    """The command line's options."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-p", dest="build_dir", type=Path, required=True,
                        help="directory with compile_commands.json")
    parser.add_argument("--files", help="regex of the headers to check")
    parser.add_argument("--exclude", help="regex of headers to leave out")
    parser.add_argument("--allowed", type=int, default=0, help="how many failing headers there are to be")
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    return parser.parse_args(argv)


def find_headers(build_dir, files, exclude):
    """The tracked headers to check, as absolute paths."""
    listed = subprocess.run(["git", "ls-files", "-z", "--", *HEADERS], capture_output=True, text=True, check=True)
    paths = [Path(name).resolve() for name in sorted(filter(None, listed.stdout.split("\0")))]
    return [path for path in paths if path.is_file() and not path.is_relative_to(build_dir)
            and (not files or re.search(files, str(path))) and not (exclude and re.search(exclude, str(path)))]


def compile_options(entry):
    """The compiler and the options it reads a source with, less those for the build's own files."""
    given = list(entry["arguments"]) if "arguments" in entry else shlex.split(entry["command"])
    source = Path(entry["directory"], entry["file"]).resolve()
    kept, rest = [], iter(ci_clang_tidy.without_output(given))
    for argument in rest:
        if argument in WITH_VALUE:
            next(rest, None)
        elif not ALONE.fullmatch(argument) and Path(entry["directory"], argument).resolve() != source:
            kept.append(argument)
    return kept


def read_sources(database):
    """Every source of a compilation database."""
    return [Source(Path(entry["directory"], entry["file"]).resolve(), entry["directory"], compile_options(entry))
            for entry in json.loads(database.read_text(encoding="utf-8"))]


def nearest(header, sources):
    """The source whose options a header is compiled with: C++ for one only C++ names, then the closest."""
    usable = [source for source in sources if header.suffix == ".h" or source.path.suffix != C_SOURCE] or sources

    def closeness(source):
        shared = len(Path(os.path.commonpath([header, source.path])).parts)
        return source.path.stem == header.stem, shared, -len(source.path.parts)
    return max(usable, key=closeness)


def check(header, sources):
    """What stops a header compiling by itself, or an empty string."""
    source = nearest(header, sources)
    language = "c" if source.path.suffix == C_SOURCE else "c++"
    finished = subprocess.run([*source.arguments, "-w", "-fsyntax-only", "-x", language, "-"], cwd=source.directory,
                              input=f'#include "{header}"\n' * 2, capture_output=True, text=True, check=False)
    if not finished.returncode:
        return ""
    if error := ERROR.search(finished.stderr):
        return f"{error['message']} (at {error['place'].removeprefix(f'{Path.cwd().resolve()}/')})"
    return (finished.stderr.strip() or f"the compiler exited with {finished.returncode}").splitlines()[-1]


def report(failures, problem):
    """Print each failing header and the verdict, with annotations on GitHub when there are too many."""
    annotate = os.environ.get("GITHUB_ACTIONS") == "true" and problem
    for header, message in failures:
        name = ci_clang_tidy.display(header)
        print(f"{name}: {message}")
        if annotate:
            print(f"::error file={name}::doesn't compile by itself: {message}")
    if failures:
        print("\nTo fix: include what the header uses in the header itself, or declare it there, and give it a guard")
    if problem:
        print(f"\nci-headers: {problem}")


def main(argv=None):
    """Check the chosen headers; 1 when the count is not the allowed one, 2 when none could be checked."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    args.build_dir = args.build_dir.resolve()
    database = args.build_dir / "compile_commands.json"
    if not database.is_file():
        print(f"ci-headers: no {database}; configure with CMAKE_EXPORT_COMPILE_COMMANDS=ON", file=sys.stderr)
        return 2
    sources, headers = read_sources(database), find_headers(args.build_dir, args.files, args.exclude)
    if not (sources and headers):
        print(f"ci-headers: no {'header' if sources else 'source'} to check with {database}", file=sys.stderr)
        return 2
    if any(Path(argument).stem.lower() in WINDOWS_COMPILERS for source in sources for argument in source.arguments[:2]):
        print("ci-headers: needs a build with GCC or Clang, not cl or clang-cl", file=sys.stderr)
        return 2

    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        messages = pool.map(lambda header: check(header, sources), headers)
        failures = [(header, message) for header, message in zip(headers, messages, strict=True) if message]
    problem = ci_cppcheck.verdict(len(failures), args.allowed)
    report(failures, problem)
    print(f"headers: {len(headers)} compiled by themselves, {len(failures)} failed")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
