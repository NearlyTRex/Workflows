import pytest

import gate_plan
from git_helpers import git, repo_with

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("git")]


def test_the_ref_to_compare_with_is_the_first_there_is(tmp_path):
    repo_with(tmp_path, {"a.ps1": ""})
    assert gate_plan.fork_ref(tmp_path) == ""
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    git(tmp_path, "branch", "-M", "master")
    assert gate_plan.fork_ref(tmp_path) == "master"


def test_tracked_files_are_found_by_pattern(tmp_path):
    repo_with(tmp_path, {"sub/a.ps1": ""})
    assert gate_plan.tracked(tmp_path, "*.psm1", "*.ps1")
    assert not gate_plan.tracked(tmp_path, "*.psm1")
