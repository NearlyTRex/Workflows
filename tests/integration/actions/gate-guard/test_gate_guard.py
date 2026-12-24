"""The gate guard over real repositories: what git says changed, and the exit status."""

import pytest

from git_helpers import git, repo_with
from script_helpers import load_script

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("git")]

guard = load_script("actions/gate-guard/gate_guard.py")

IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@t")
SETTINGS = '[tool.testrex]\nstandards = ["no-print"]\n[tool.testrex.baseline]\nno-print = {count}\n'


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository on a branch whose base commit is tagged base."""
    repo_with(tmp_path, {"pyproject.toml": SETTINGS.format(count=2), "old name.py": "x = 1\ny = 2\nz = 3\n", "gone.py": "x = 1\n"})
    git(tmp_path, *IDENTITY, "commit", "-qm", "base")
    git(tmp_path, "tag", "base")
    monkeypatch.chdir(tmp_path)
    for name in ("GITHUB_ACTIONS", "ALLOWED", "LABEL"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_changes_are_read_with_renames_and_deletions(repo):
    git(repo, "mv", "old name.py", "new.py")
    git(repo, "rm", "-q", "gone.py")
    (repo / "added.py").write_text("a = 1\n")
    git(repo, "add", ".")
    assert sorted(guard.changes_since("base")) == [
        ("added.py", None, "a = 1\n"), ("gone.py", "x = 1\n", None),
        ("new.py", "x = 1\ny = 2\nz = 3\n", "x = 1\ny = 2\nz = 3\n")]


def test_a_submodule_has_no_text_to_compare(repo):
    commit = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{commit},lib")
    git(repo, *IDENTITY, "commit", "-qm", "submodule")
    git(repo, "tag", "with-submodule")
    git(repo, "rm", "-q", "--cached", "lib")
    git(repo, *IDENTITY, "commit", "-qm", "no submodule")
    assert guard.changes_since("with-submodule") == []


def test_a_loosened_gate_fails_and_says_what_to_do(repo, capsys):
    (repo / "pyproject.toml").write_text(SETTINGS.format(count=3))
    assert guard.main(["--base", "base"]) == 1
    out = capsys.readouterr().out
    assert "pyproject.toml: baseline no-print raised from 2 to 3" in out
    assert "Undo each one and fix the code" in out


@pytest.mark.parametrize("how", ["option", "environment"])
def test_an_allowed_change_is_reported_and_passes(repo, capsys, monkeypatch, how):
    (repo / "new.sh").write_text("echo hi # shellcheck disable=SC1\n")
    git(repo, "add", ".")
    if how == "environment":
        monkeypatch.setenv("ALLOWED", "true")
    assert guard.main(["--base", "base", *(["--allowed"] if how == "option" else [])]) == 0
    out = capsys.readouterr().out
    assert "new.sh:1: new suppression" in out and "allowed to do" in out


def test_files_not_yet_added_count_and_stay_unstaged(repo):
    before = git(repo, "status", "--porcelain")
    (repo / ".gitignore").write_text("ignored.py\n")
    (repo / "ignored.py").write_text("")
    (repo / "a [new] one.py").write_text("x = 1\n")
    git(repo, "init", "-q", "nested")

    changes = {change.path: (change.old, change.new) for change in guard.changes_since("base")}

    assert changes["a [new] one.py"] == (None, "x = 1\n")
    assert changes[".gitignore"] == (None, "ignored.py\n")
    assert not {"ignored.py", "nested/"} & changes.keys()
    assert set(git(repo, "status", "--porcelain").splitlines()) - set(before.splitlines()) == {
        "?? .gitignore", '?? "a [new] one.py"', "?? nested/"}


def test_a_file_moved_without_git_is_one_change(repo):
    text = (repo / "old name.py").read_text()
    (repo / "old name.py").rename(repo / "moved.py")

    changes = {change.path: (change.old, change.new) for change in guard.changes_since("base")}

    assert changes["moved.py"] == (text, text)
    assert "old name.py" not in changes


def test_only_changes_since_the_branch_left_its_base_count(repo, capsys):
    git(repo, "checkout", "-qb", "feature")
    git(repo, "checkout", "-q", "-b", "trunk", "base")
    (repo / "pyproject.toml").write_text(SETTINGS.format(count=1))
    git(repo, *IDENTITY, "commit", "-qam", "tightened elsewhere")
    git(repo, "checkout", "-q", "feature")
    assert guard.main(["--base", "trunk"]) == 0
    assert "No quality gate was loosened" in capsys.readouterr().out
