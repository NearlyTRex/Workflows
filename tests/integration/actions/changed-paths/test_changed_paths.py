import subprocess

import pytest

from script_helpers import load_script

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("git")]

changed_paths = load_script("actions/changed-paths/changed_paths.py")

ZERO = "0" * 40


def git(where, *args):
    return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(where, **files):
    """Commit files, a None deleting one; returns the commit."""
    for name, text in files.items():
        path = where / name.replace("__", "/")
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
    git(where, "add", "--all")
    git(where, "commit", "-qm", "c")
    return git(where, "rev-parse", "HEAD")


@pytest.fixture
def origin(tmp_path):
    """A repository whose main holds app/ and docs/."""
    where = tmp_path / "origin"
    where.mkdir()
    git(where, "init", "-q", "-b", "main")
    git(where, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(where, "config", "uploadpack.allowFilter", "true")
    commit(where, app__a="1", app__b="1", docs__a="1")
    return where


@pytest.fixture
def compare(origin, tmp_path, monkeypatch):
    """Run main in a checkout of origin as deep as the workflow's; returns its status and output."""
    def run(paths, event="push", before="", **env):
        where = tmp_path / "checkout"
        git(tmp_path, "clone", "-q", "--depth=2", origin.as_uri(), str(where))
        monkeypatch.chdir(where)
        out = tmp_path / "out"
        status = changed_paths.main({"PATHS": paths, "EVENT": event, "BEFORE": before,
                                     "GITHUB_OUTPUT": str(out), **env})
        return status, out.read_text().strip() if out.exists() else None
    return run


def test_a_push_counts_every_commit_since_the_one_before_it(origin, compare, capsys):
    before = git(origin, "rev-parse", "HEAD")
    commit(origin, app__a="2")
    commit(origin, docs__a="2")
    commit(origin, docs__a="3")
    # The checkout is two deep, so the commit before the push has to be fetched
    assert compare("app", before=before, TOKEN="secret") == (0, "changed=true")
    assert "1 files changed under app\n  app/a\n" in capsys.readouterr().out


def test_a_push_that_leaves_the_paths_alone(origin, compare):
    before = git(origin, "rev-parse", "HEAD")
    commit(origin, docs__a="2")
    assert compare("app", before=before) == (0, "changed=false")


def test_a_deleted_file_is_a_change_even_as_the_last_of_its_path(origin, compare):
    before = git(origin, "rev-parse", "HEAD")
    commit(origin, docs__a=None)
    assert compare("app\ndocs", before=before) == (0, "changed=true")


@pytest.mark.parametrize("path, expected", [("app", "false"), ("docs", "true"), ("app *a", "true")])
def test_a_pull_request_is_compared_with_the_branch_it_merges_into(origin, compare, path, expected):
    git(origin, "switch", "-qc", "feature")
    commit(origin, docs__a="2")
    git(origin, "switch", "-q", "main")
    commit(origin, app__a="2")  # main's own, since the branch was made
    git(origin, "merge", "-q", "--no-ff", "-m", "merge", "feature")
    assert compare(path, event="pull_request") == (0, f"changed={expected}")


@pytest.mark.parametrize("event, before", [
    ("push", ""),
    ("push", ZERO),              # a new branch
    ("push", "1" * 40),          # a force push: the commit is gone
    ("pull_request", ""),        # not a merge commit, so its parent is not the base
    ("schedule", ""),
    ("workflow_dispatch", ""),
])
def test_nothing_to_compare_with_counts_as_changed(origin, compare, capsys, event, before):
    commit(origin, docs__a="2")
    assert compare("app", event=event, before=before) == (0, "changed=true")
    assert "counts as changed" in capsys.readouterr().out


@pytest.mark.parametrize("event", ["push", "schedule"])
def test_a_path_that_names_nothing_fails(origin, compare, capsys, event):
    before = git(origin, "rev-parse", "HEAD")
    commit(origin, docs__a="2")
    assert compare("app ap", event=event, before=before) == (1, None)
    assert "::error::ap: no file" in capsys.readouterr().out


def test_no_paths_fails(compare, capsys):
    assert compare(" \n") == (1, None)
    assert "paths is empty" in capsys.readouterr().out
