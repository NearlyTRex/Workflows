import json

import pytest

from script_helpers import ROOT, load_script

checks_passed = load_script("actions/checks-passed/checks_passed.py")

WORKFLOW = """name: CI
on:
  push:
env:
  jobs-note: none
jobs:
  # Comments and blank lines are fine

  tests:
    name: Tests
    steps:
      - run: true
  lint: # the linters
    uses: Some/Library/.github/workflows/lint.yml@abc
  passed:
    needs: [tests, lint]
    if: always()
    uses: Some/Library/.github/workflows/checks-passed.yml@abc
"""


def results(**needs):
    return {job: {"result": result, "outputs": {}} for job, result in needs.items()}


def run_main(tmp_path, monkeypatch, workflow, needs, **env):
    path = tmp_path / ".github" / "workflows" / "ci.yml"
    path.parent.mkdir(parents=True)
    path.write_text(workflow)
    monkeypatch.chdir(tmp_path)
    return checks_passed.main({"NEEDS": json.dumps(needs), **env})


def test_jobs_are_read_with_their_blocks():
    jobs = checks_passed.workflow_jobs(WORKFLOW + "defaults:\n  other:\n")
    assert list(jobs) == ["tests", "lint", "passed"]
    assert "name: Tests" in jobs["tests"] and "lint.yml" in jobs["lint"]


def test_every_job_of_the_real_workflows_is_found():
    jobs = checks_passed.workflow_jobs((ROOT / ".github/workflows/self-ci.yml").read_text())
    assert {"tests", "lint", "windows-test", "release-dry-run", "passed"} <= set(jobs)


def test_a_release_runs_the_same_macos_job_as_ci():
    def inputs(workflow, job):
        block = checks_passed.workflow_jobs((ROOT / ".github/workflows" / workflow).read_text())[job]
        lines = block.split("    with:\n")[1].splitlines()
        return [line for line in lines if line.startswith("      ")]

    assert inputs("self-ci.yml", "cpp-macos-floor") == inputs("self-release.yml", "check-macos")


def test_passed_and_skipped_jobs_pass():
    jobs = checks_passed.workflow_jobs(WORKFLOW)
    assert checks_passed.problems(results(tests="success", lint="skipped"), jobs) == []


@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_any_other_result_fails(result):
    jobs = checks_passed.workflow_jobs(WORKFLOW)
    assert checks_passed.problems(results(tests=result, lint="success"), jobs) == [f"tests: {result}"]


def test_a_job_missing_from_needs_fails():
    found = checks_passed.problems(results(tests="success"), checks_passed.workflow_jobs(WORKFLOW))
    assert found == ["lint: not in this job's needs, so it could fail unnoticed; add it"]


def test_a_check_that_would_be_skipped_when_a_job_fails_is_refused():
    jobs = checks_passed.workflow_jobs(WORKFLOW.replace("    if: always()\n", ""))
    found, = checks_passed.problems(results(tests="success", lint="success"), jobs)
    assert found.startswith("passed: needs `if: always()`")


def test_the_run_names_the_workflow_file(tmp_path, monkeypatch, capsys):
    status = run_main(tmp_path, monkeypatch, WORKFLOW, results(tests="success", lint="success"),
                      WORKFLOW_REF="Some/Repo/.github/workflows/ci.yml@refs/pull/1/merge")
    assert status == 0
    assert "All 2 jobs of .github/workflows/ci.yml passed" in capsys.readouterr().out


def test_a_workflow_file_given_wins_over_the_runs(tmp_path, monkeypatch, capsys):
    status = run_main(tmp_path, monkeypatch, WORKFLOW, results(tests="failure", lint="success"),
                      WORKFLOW_FILE="ci.yml", WORKFLOW_REF="Some/Repo/.github/workflows/release.yml@refs/heads/main")
    assert status == 1
    assert "::error file=.github/workflows/ci.yml::tests: failure" in capsys.readouterr().out


def test_a_job_no_runner_took_says_to_run_it_again():
    assert checks_passed.problems({"mac": {"result": "abandoned"}}, {}) == [
        "mac: abandoned (GitHub found no runner for it, so nothing ran: use Re-run failed jobs)"]


def test_an_optional_job_no_runner_took_is_a_warning(tmp_path, monkeypatch, capsys):
    status = run_main(tmp_path, monkeypatch, WORKFLOW, results(tests="success", lint="abandoned"),
                      WORKFLOW_FILE="ci.yml", OPTIONAL="lint")
    out = capsys.readouterr().out
    assert status == 0
    assert "::warning file=.github/workflows/ci.yml::lint: not checked (GitHub found no runner" in out
    assert "1 of 2 jobs of .github/workflows/ci.yml passed; no runner for lint" in out
    assert "::error" not in out


@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_an_optional_job_with_any_other_result_fails(result):
    jobs = checks_passed.workflow_jobs(WORKFLOW)
    assert checks_passed.problems(results(tests="success", lint=result), jobs, ["lint"]) == [f"lint: {result}"]


def test_only_the_optional_jobs_may_go_without_a_runner():
    jobs = checks_passed.workflow_jobs(WORKFLOW)
    found, = checks_passed.problems(results(tests="abandoned", lint="abandoned"), jobs, ["lint"])
    assert found.startswith("tests: abandoned")


def test_an_optional_job_that_does_not_exist_fails():
    jobs = checks_passed.workflow_jobs(WORKFLOW)
    assert checks_passed.problems(results(tests="success", lint="success"), jobs, ["lnt"]) == [
        "lnt: optional, but not in this job's needs; fix the name or remove it"]
