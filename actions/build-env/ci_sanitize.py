"""Build and run the tests with the compiler's sanitizers, and fail on anything they report.

On PATH as ci-sanitize after build-env (see build_env.py).

Usage: ci-sanitize [--with SANITIZERS]... [--setup COMMAND] --build COMMAND -- TEST COMMAND...

    ci-sanitize --setup "cmake -B {build}" --build "cmake --build {build}" -- ctest --test-dir {build}

Runs once for each --with, by default address, for reads and writes out of bounds, use after free
and leaks; undefined, for undefined behaviour; and thread, for data races. {build} is that run's own folder, build-sanitize-NAME. The flags are added to
CFLAGS, CXXFLAGS and LDFLAGS, which CMake and configure scripts read; a build that ignores them
fails here, since its tests would check nothing.

A report fails the run even when the test that caused it passes, or expects its program to fail.
Every run is tried, and all the reports are printed, before it fails. Needs GCC or Clang.
"""

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT = ("address", "undefined", "thread")
FLAG_VARIABLES = ("CFLAGS", "CXXFLAGS", "OBJCFLAGS", "OBJCXXFLAGS", "LDFLAGS")
OPTION_VARIABLES = ("ASAN_OPTIONS", "UBSAN_OPTIONS", "TSAN_OPTIONS", "LSAN_OPTIONS", "MSAN_OPTIONS")

# What a program built with each sanitizer calls
RUNTIME = {"address": b"__asan_", "undefined": b"ubsan", "thread": b"__tsan_", "leak": b"__lsan_", "memory": b"__msan_"}
MAGIC = (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
HEADLINE = re.compile(r"^.*(?:ERROR: |WARNING: ThreadSanitizer: |runtime error: ).*$", re.MULTILINE)
LONGEST_REPORT = 6000


def parse_args(argv):
    """The command line's options, with whatever follows -- as test."""
    split = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--with", dest="sets", action="append", metavar="SANITIZERS",
                        help="comma-separated sanitizers for one run")
    parser.add_argument("--setup", default="", help="command that configures {build}")
    parser.add_argument("--build", required=True, help="command that builds in {build}")
    args = parser.parse_args(argv[:split])
    args.sets, args.test = args.sets or list(DEFAULT), argv[split + 1:]
    if not args.test:
        parser.error("no test command after --")
    unknown = {name for chosen in args.sets for name in chosen.split(",")} - set(RUNTIME)
    if unknown:
        parser.error(f"--with takes {', '.join(RUNTIME)}, not {', '.join(sorted(unknown))}")
    # Beside address, GCC's writes to standard error whatever log_path says, where a test can swallow it
    if any("undefined" in chosen.split(",")[1:] or chosen.startswith("undefined,") for chosen in args.sets):
        parser.error("undefined needs a --with of its own, so its reports can be collected")
    if "{build}" not in args.build or not any("{build}" in argument for argument in args.test):
        parser.error("--build and the test command must name {build}, or each run would use another's programs")
    return args


def environment(sanitizers, reports):
    """This environment, with the sanitizers in every compile and link, and their reports in a folder."""
    env = dict(os.environ)
    flags = f"-fsanitize={sanitizers} -fno-sanitize-recover=all -fno-omit-frame-pointer -g"
    env.update({name: f"{env.get(name, '')} {flags}".strip() for name in FLAG_VARIABLES})
    for name in OPTION_VARIABLES:
        own = env.get(name, "print_stacktrace=1" if name == "UBSAN_OPTIONS" else "")
        env[name] = f"{own}:log_path={reports}/report".lstrip(":")
    return env


def fixed_addresses(run=subprocess.run):
    """What to start a command with so ThreadSanitizer can map its memory, where that is allowed.

    Newer kernels place programs more randomly than an older ThreadSanitizer can start under.
    """
    setarch = shutil.which("setarch")
    if setarch and run([setarch, "-R", "true"], capture_output=True, check=False).returncode == 0:
        return [setarch, "-R"]
    return []


def missing_runtimes(build, sanitizers):
    """The sanitizers no program or library in a build folder was built with."""
    missing = set(sanitizers.split(","))
    for path in sorted(build.rglob("*")):
        if missing and path.is_file() and not path.is_symlink() and path.suffix != ".o":
            with path.open("rb") as file:
                contents = file.read() if file.read(4) in MAGIC else b""
            missing -= {name for name in missing if RUNTIME[name] in contents}
    return sorted(missing)


def show_reports(folder):
    """Print each report the sanitizers wrote, and annotate it on GitHub; how many there are."""
    reports = sorted(folder.iterdir())
    for path in reports:
        text = path.read_text(encoding="utf-8", errors="replace")
        print(text[:LONGEST_REPORT] + ("\n[cut]" if len(text) > LONGEST_REPORT else ""))
        if os.environ.get("GITHUB_ACTIONS") == "true":
            headline = HEADLINE.search(text)
            print(f"::error::{headline.group().strip() if headline else 'a sanitizer wrote a report'}")
    return len(reports)


def run_set(args, sanitizers):
    """Build and test with one set of sanitizers; what went wrong, or an empty string."""
    build = Path(f"build-sanitize-{sanitizers.replace(',', '-')}")
    prefix = fixed_addresses() if "thread" in sanitizers.split(",") else []
    with tempfile.TemporaryDirectory() as folder:
        env = environment(sanitizers, folder)

        def failed(command):
            command = [argument.replace("{build}", str(build)) for argument in command]
            print(f"\n[{sanitizers}] {shlex.join(command)}", flush=True)
            return subprocess.run([*prefix, *command], env=env, check=False).returncode
        # A build may run its own programs, whose reports count as much as a test's
        problem = next((f"the {step} failed" for step, command in (("setup", args.setup), ("build", args.build))
                        if command and failed(shlex.split(command))), "")
        if not problem and (missing := missing_runtimes(build, sanitizers)):
            problem = f"nothing in {build} was built with {', '.join(missing)}: does the build use CFLAGS, CXXFLAGS and LDFLAGS?"
        elif not problem and failed(args.test):
            problem = "the tests failed"
        sys.stdout.flush()
        count = show_reports(Path(folder))
    return f"{count} sanitizer reports" + (f", and {problem}" if problem else "") if count else problem


def main(argv=None):
    """Run every set; 1 when any fails or reports anything."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    results = {sanitizers: run_set(args, sanitizers) for sanitizers in args.sets}
    print()
    for sanitizers, problem in results.items():
        print(f"ci-sanitize: {sanitizers}: {problem or 'nothing found'}")
    if any(results.values()):
        print("\nTo fix: correct the code at the first frame of each report that is yours. Don't suppress it or skip the test.")
    return 1 if any(results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
