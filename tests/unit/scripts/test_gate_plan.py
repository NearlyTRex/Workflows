"""gate_plan.py over workflows as they are once parsed: git and the tools are stood in for."""

import json
from pathlib import Path

import pytest

import gate_plan

TOOLS = Path("/tools")
LIBRARY = {
    "lint.yml": {"true": {"workflow_call": {"inputs": {
        name: {"default": name not in ("pinned-runners", "inline-scripts")} for name in (
            "shellcheck", "markdown", "json", "toml", "yaml", "actionlint", "pinned-runners", "inline-scripts",
            "powershell", "clang-format")}}}},
    "security.yml": {"true": {"workflow_call": {"inputs": {
        "zizmor": {"default": True}, "gitleaks": {"default": True}, "tracked-files": {"default": True},
        "tracked-files-patterns": {"default": ""}, "pip-audit-files": {}}}}},
    "gate-guard.yml": {"true": {"workflow_call": {"inputs": {"label": {"default": "gate-change"}}}}},
    "python-ci.yml": {"true": {"workflow_call": {"inputs": {name: {"default": value} for name, value in {
        "python-version": "3.12", "working-directory": ".", "lock-file": "requirements-dev.txt", "ruff": True,
        "ruff-select": "E,F", "commands": "", "test-command": "pytest -q", "coverage": True, "coverage-fail-under": 100,
        "node-version": "", "shell-coverage-source": "", "js-coverage-source": "", "mutation-source": "",
        "mutation-exclude": "", "mutation-allowed": "0", "mutation-minutes": "10",
        "mutation-test-command": "python -m pytest -x -q"}.items()}}}},
}


def calling(name, library="NearlyTRex/Workflows", **inputs):
    pin = "" if library == "$" else "@abc"
    return {"name": name.title(), "uses": f"{library}/.github/workflows/{name}.yml{pin}", "with": inputs}


@pytest.fixture
def planned(tmp_path, monkeypatch):
    """Plan for a repo of some files whose pull requests start some jobs; every program is installed but those missing."""
    def make(jobs, files=(), missing=(), base="origin/main", on=None):
        for name, text in dict(files).items():
            (tmp_path / name).write_text(text)
        monkeypatch.setattr(gate_plan, "tracked", lambda root, *patterns: any(name.endswith(".ps1") for name in dict(files)))
        repo = gate_plan.Repo(tmp_path, TOOLS, base, lambda name: None if name in missing else name)
        workflows = {"ci.yml": {"true": on or {"push": {}, "pull_request": None}, "jobs": dict(enumerate(jobs))}}
        wanted = []
        gates, elsewhere = gate_plan.plan(repo, workflows, LIBRARY, lambda python: wanted.append(python) or "/project/python")
        return {gate.name: gate for gate in gates}, elsewhere, wanted
    return make


def test_lint_runs_what_its_inputs_ask_for(planned):
    gates, elsewhere, _ = planned([calling("lint", **{"inline-scripts": True, "json": False})])
    assert set(gates) == {"shellcheck", "TOML", "YAML", "Workflows", "Inline scripts", "Markdown", "Markdown fences"}
    assert gates["YAML"].command[1:] == (str(gate_plan.LIBRARY_ROOT / "actions/yamllint/run_yamllint.py"), "/tools/yamllint")
    assert "/tools/shellcheck --format gcc" in gates["shellcheck"].command[-1]
    assert elsewhere == []


@pytest.mark.parametrize("config", [".clang-format", "_clang-format"])
def test_lint_checks_a_language_only_where_there_is_some(planned, config):
    gates, _, _ = planned([calling("lint", markdown=False)], files={config: "", "a.ps1": ""}, missing=("pwsh", "actionlint"))
    assert gates["C and C++ formatting"].command[-1] == "/tools/clang-format"
    assert gates["PowerShell"].missing == "pwsh is not installed"
    assert gates["Workflows"].missing == "actionlint is not installed"
    assert "Markdown" not in gates


def test_security_audits_the_commits_not_yet_on_main(planned):
    gates, _, _ = planned([calling("security", **{"pip-audit-files": "a.txt b.txt", "tracked-files-patterns": "!x y"})])
    assert list(gates) == ["Tracked files", "Zizmor", "Gitleaks", "Pip Audit"]
    assert gates["Tracked files"].command[-2:] == ("!x", "y")
    assert "--log-opts=origin/main..HEAD" in gates["Gitleaks"].command
    assert dict(gates["Pip Audit"].env) == {"FILES": "a.txt b.txt"}


def test_security_leaves_out_what_is_off(planned):
    off = {"zizmor": False, "gitleaks": False, "tracked-files": False}
    assert planned([calling("security", **off)])[0] == {}


def test_without_a_main_branch_nothing_is_compared(planned):
    gates, _, _ = planned([calling("gate-guard"), calling("security"), calling("python-ci", **{"mutation-source": "src"})], base="")
    assert gates["Gate Guard"].missing == "there is no main branch to compare with"
    assert "Gitleaks" not in gates
    assert "Mutation" not in gates


def test_the_guard_compares_with_main(planned):
    gates, _, _ = planned([calling("gate-guard", label="loosen")])
    assert gates["Gate Guard"].command[-2:] == ("--base", "origin/main")
    assert dict(gates["Gate Guard"].env) == {"LABEL": "loosen"}


def test_python_tests_run_as_in_ci(planned):
    gates, _, wanted = planned([calling("python-ci", **{
        "working-directory": "app", "node-version": "24", "coverage-fail-under": 90, "shell-coverage-source": "bin",
        "shell-coverage-fail-under": "100", "js-coverage-source": "web", "mutation-source": "src lib", "commands": "sudo x",
        "integration-command": "pytest tests/integration"})])
    assert list(gates) == ["Ruff", "Commands", "Tests", "Integration", "Mutation"]
    assert gates["Commands"].missing and gates["Integration"].missing
    assert gates["Tests"].command == ("/project/python", str(gate_plan.LIBRARY_ROOT / "actions/coverage/run_coverage.py"))
    assert gates["Tests"].directory == "app"
    assert {gates["Tests"].programs, gates["Mutation"].programs} == {"/project"}
    assert dict(gates["Tests"].env) == {
        "PYTEST_ADDOPTS": "--shell-cov-source=bin --shell-cov-fail-under=100 --js-cov-source=web --js-cov-report",
        "TEST_COMMAND": "pytest -q", "FAIL_UNDER": "90"}
    assert {"--source=src", "--source=lib"} < set(gates["Mutation"].command)
    assert wanted == [gate_plan.Python("3.12", "app", "requirements-dev.txt", True)]


def test_python_tests_without_coverage_are_the_command_itself(planned):
    gates, _, wanted = planned([calling("python-ci", coverage=False, ruff=False, **{"python-version": "${{ matrix.python }}"})])
    assert list(gates) == ["Tests"]
    assert gates["Tests"].command == ("bash", "-euo", "pipefail", "-c", "pytest -q")
    assert gates["Tests"].programs == "/project"
    assert wanted[0].version == "3.12"


def test_a_repos_own_gates_come_after_its_tests(planned):
    config = "[tool.workflows.gates]\n'C++' = './gates.sh'\n"
    gates, _, _ = planned([calling("python-ci"), calling("lint")], files={"pyproject.toml": config})
    assert list(gates)[-2:] == ["Tests", "C++"]
    assert gates["C++"].command[-1] == "./gates.sh"


def test_what_only_github_can_run_is_named(planned):
    jobs = [calling("codeql"), calling("checks-passed"), {"steps": []}, calling("lint", library="Other/Library")]
    assert planned(jobs) == ({}, ["Codeql", 2, "Lint"], [])


@pytest.mark.parametrize("on, runs", [("pull_request", True), (["push", "pull_request"], True), ("push", False), ({"schedule": []}, False)])
def test_only_workflows_a_pull_request_starts_count(planned, on, runs):
    assert ("JSON" in planned([calling("lint", library="$")], on=on)[0]) is runs


def test_a_job_asked_for_twice_runs_once(planned):
    repeated = planned([calling("gate-guard"), calling("gate-guard")])[0]
    assert list(repeated) == ["Gate Guard"]
    assert json.dumps(repeated["Gate Guard"].command)
