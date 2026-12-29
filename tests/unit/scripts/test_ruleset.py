import pytest

from script_helpers import ROOT, load_script

ruleset = load_script("scripts/ruleset.py")

LIBRARY = "Some/Library"


def workflow_calling(*names, library=LIBRARY):
    return "jobs:\n" + "".join(
        f"  job{number}:\n    uses: {library}/.github/workflows/{name}.yml@abc # v1\n" for number, name in enumerate(names))


@pytest.fixture
def repo(tmp_path):
    def write(**workflows):
        for name, text in workflows.items():
            path = tmp_path / ".github" / "workflows" / f"{name}.yml"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return tmp_path
    return write


def test_the_library_offers_its_own_checks():
    assert ruleset.required_checks(ROOT, LIBRARY) == (
        ["CI Passed / Result", "Gate Guard / Guard", "Security Passed / Result"], ["self-tool-versions.yml"])


def test_a_required_job_without_a_name_goes_by_its_id(repo):
    target = repo(ci=workflow_calling("lint", "checks-passed"))
    assert ruleset.required_checks(target, LIBRARY) == (["job1 / Result"], [])


def test_another_librarys_workflows_are_not_required(repo):
    assert ruleset.required_checks(repo(ci=workflow_calling("checks-passed", library="Other/Library")), LIBRARY) == ([], [])


def test_the_rule_counts_only_what_github_actions_reports():
    *_, rule = ruleset.branch_ruleset(["CI Passed / Result"])["rules"]
    assert rule["type"] == "required_status_checks"
    assert rule["parameters"]["required_status_checks"] == [{"context": "CI Passed / Result", "integration_id": 15368}]


def test_without_checks_there_is_no_rule_for_them():
    assert [rule["type"] for rule in ruleset.branch_ruleset()["rules"]] == ["pull_request", "non_fast_forward", "deletion"]


@pytest.mark.parametrize("workflows,checks,said", [
    ({"ci": workflow_calling("lint")}, [], "no workflow calls checks-passed or gate-guard"),
    ({"ci": workflow_calling("checks-passed")}, ["job0 / Result"], "Requiring checks: job0 / Result"),
    ({"ci": workflow_calling("checks-passed"), "data": workflow_calling("scheduled-update")}, [], "pull requests data.yml opens"),
])
def test_what_is_required_is_said(repo, capsys, workflows, checks, said):
    assert ruleset.checks_to_require(repo(**workflows), LIBRARY) == checks
    assert said in capsys.readouterr().out
