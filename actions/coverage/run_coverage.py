"""Run the tests under coverage.py and fail when the total is below the threshold.

Reads TEST_COMMAND (a module and its arguments, run as "coverage run -m ...") and FAIL_UNDER
from the environment, in the working directory the action gives it. Uses the repo's
.coveragerc or [tool.coverage] config when it has one; otherwise it measures every Python file
under the working directory with branch coverage, so a module no test imports still counts.
The report also goes on the run's summary page, so a failing gate shows what is missing
without opening the log. A parallel run (pytest-xdist workers, or `patch = subprocess`) leaves a
data file per process, which are combined before the report. When coverage measured nothing but test files, which always run, the
total says nothing about the code; that only warns, since it can't tell a mistake from a repo
whose code really is all tests.

A repo with changed_line_coverage on in its [tool.testrex] also has pytest-testrex check that every
line its branch changed was run, whatever the total.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path


def has_own_config():
    """Whether the working directory has a .coveragerc or a [tool.coverage] table in pyproject.toml."""
    if Path(".coveragerc").is_file():
        return True
    pyproject = Path("pyproject.toml")
    return pyproject.is_file() and re.search(r"(?m)^\[tool\.coverage", pyproject.read_text(encoding="utf-8")) is not None


CHANGED_LINES = re.compile(r"(?m)^changed_line_coverage\s*=\s*true\b")


def changed_lines():
    """Have pytest-testrex check the changed lines when the repo asks: (its status, what it said)."""
    pyproject = Path("pyproject.toml")
    if not (pyproject.is_file() and CHANGED_LINES.search(pyproject.read_text(encoding="utf-8"))):
        return 0, ""
    done = subprocess.run([sys.executable, "-m", "pytest_testrex.changed_lines"], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def coverage(*arguments, **options):
    """Run python -m coverage with arguments, passing options to subprocess.run."""
    return subprocess.run([sys.executable, "-m", "coverage", *arguments], check=False, **options)


def is_test_file(path):
    """Whether path looks like a test: under tests/ or test/, test_*.py, *_test.py or conftest.py."""
    parts = Path(path).parts
    name = parts[-1]
    return ("tests" in parts[:-1] or "test" in parts[:-1] or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


def only_tests_warning():
    """A workflow warning when the data covers no file but tests, else None."""
    report = coverage("json", "-o", "-", "--quiet", capture_output=True, text=True)
    files = list(json.loads(report.stdout).get("files", {})) if report.returncode == 0 else []
    if any(not is_test_file(path) for path in files):
        return None
    return ("::warning title=Coverage may not measure your code::Coverage measured "
            + ("no files" if not files else "only test files")
            + ", so its total says nothing about the code under test. Code the tests run in a subprocess "
              "is only measured when coverage follows it: set [run] source to the code, and add "
              "parallel = true and patch = subprocess to the coverage config.")


def combine():
    """Merge the per-process data files a parallel run leaves. Returns a failing exit code, or 0
    when they merged or there were none (a run that is not parallel writes one file)."""
    result = coverage("combine", "--quiet", capture_output=True, text=True)
    output = result.stdout + result.stderr
    if result.returncode != 0 and "No data to combine" not in output:
        print(output, end="")
        return result.returncode
    return 0


def main(env=None):
    """Run the tests under coverage, combine and report; the first of those to fail sets the exit code."""
    env = os.environ if env is None else env
    fail_under = env["FAIL_UNDER"]
    options = [] if has_own_config() else ["--branch", "--source=."]
    tests = coverage("run", *options, "-m", *shlex.split(env["TEST_COMMAND"]))
    if tests.returncode != 0:
        return tests.returncode
    if failed := combine():
        return failed

    status = coverage("report", f"--fail-under={fail_under}", "--show-missing", "--skip-covered").returncode
    if warning := only_tests_warning():
        print(warning)
    changed_status, said = changed_lines()
    print(said, end="")
    if step_summary := env.get("GITHUB_STEP_SUMMARY"):
        table = coverage("report", "--format=markdown", "--show-missing", "--skip-covered",
                         capture_output=True, text=True).stdout
        with open(step_summary, "a", encoding="utf-8") as out:
            out.write(f"### Coverage (minimum {fail_under}%)\n\n{table}")
            if said:
                out.write(f"\n```text\n{said}```\n")
    return status or changed_status


if __name__ == "__main__":
    sys.exit(main())
