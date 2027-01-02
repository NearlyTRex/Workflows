"""gates.py's hook over a real checkout, whose state git tells."""

import pytest

import gate_plan
import gates
from git_helpers import git, repo_with

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("git", "bash")]


@pytest.fixture
def hook(tmp_path, monkeypatch):
    """Run the hook in a repo on a branch from main, where a gate fails while bad.txt is there."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = tmp_path / "repo"
    root.mkdir()
    repo_with(root, {"a.txt": "a\n"})
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    git(root, "branch", "-M", "main")
    git(root, "checkout", "-qb", "feature")
    runs = []

    def planned(repo, args):
        runs.append(repo)
        return [gate_plan.Gate("Bad", 0, ("bash", "-c", "echo found bad.txt; test ! -e bad.txt"))], []
    monkeypatch.setattr(gates, "planned", planned)
    return root, runs, lambda: gates.main([str(root), "--hook"])


def test_a_branch_with_nothing_of_its_own_is_let_go(hook):
    _, runs, stop = hook
    assert stop() == 0
    assert runs == []


def test_a_failure_is_handed_back_once_for_each_state(hook, capsys):
    root, runs, stop = hook
    (root / "bad.txt").write_text("1")
    assert stop() == 2
    assert "Bad failed:\nfound bad.txt\n\nFix this, then finish." in capsys.readouterr().err
    assert stop() == 0
    (root / "bad.txt").write_text("2")
    assert stop() == 2
    (root / "bad.txt").unlink()
    (root / "a.txt").write_text("b\n")
    assert stop() == 0
    assert stop() == 0
    assert len(runs) == 3


def test_a_commit_of_its_own_is_checked(hook):
    root, runs, stop = hook
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-qm", "work")
    assert stop() == 0
    assert len(runs) == 1
