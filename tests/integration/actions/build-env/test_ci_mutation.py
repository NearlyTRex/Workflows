"""ci_mutation.py over real git repositories, with small Python programs as their tests."""

import sys

import pytest

from git_helpers import git, repo_with
from script_helpers import load_script

ci_mutation = load_script("actions/build-env/ci_mutation.py")

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("git", "true", "false")]

BEFORE = "def over(a, limit):\n    return a > limit\n"
AFTER = "def over(a, limit):\n    return a > limit + 1\n"
STRICT = "from src.shop import over\nassert over(5, 3) and not over(4, 3) and not over(3, 3)\n"
LOOSE = "from src.shop import over\nassert over(9, 3) and over(1, 3) is False\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository whose working tree changed a line of src/shop.py since its only commit."""
    root = tmp_path / "repo"
    repo_with(root, {"src/shop.py": BEFORE, "check.py": STRICT, ".gitignore": "ignored/\n", "gone.py": "a = 1\n"})
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
    (root / "src" / "shop.py").write_text(AFTER)
    (root / "gone.py").unlink()
    monkeypatch.chdir(root)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return root


def run(*args, command=(sys.executable, "check.py")):
    return ci_mutation.main(["--base", "HEAD", "--source", "src", *args, "--", *command])


def test_tests_that_notice_every_change_pass_and_the_checkout_is_untouched(repo, capsys):
    assert run("-j", "2") == 0
    out = capsys.readouterr().out
    assert "killed   src/shop.py:2: return a >= limit + 1" in out
    assert "mutation: 3 caught, 0 missed, 0 didn't build, 0 not tried" in out
    assert (repo / "src" / "shop.py").read_text() == AFTER
    assert git(repo, "status", "--short").split() == ["D", "gone.py", "M", "src/shop.py"]


def test_a_change_no_test_notices_fails_and_is_named(repo, capsys, monkeypatch, tmp_path):
    (repo / "check.py").write_text(LOOSE)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    assert run() == 1
    out = capsys.readouterr().out
    assert "::error file=src/shop.py,line=2::no test fails when this is `return a >= limit + 1`" in out
    assert "To fix: add an assertion" in out
    assert "- `src/shop.py:2`: no test fails" in (tmp_path / "summary").read_text()
    assert run("--allowed", "2") == 0


def test_a_file_no_test_reads_is_reported_once(repo, capsys):
    (repo / "src" / "new.py").write_text("a = 1 == 2\nb = 1 == 3\n")
    assert run() == 1
    out = capsys.readouterr().out
    assert "3 caught, 1 missed" in out and "src/new.py:1: no test notices when this file is broken" in out


def test_a_mutant_that_does_not_build_or_never_ends_is_no_miss(repo, capsys, monkeypatch):
    (repo / "check.py").write_text(
        "from src.shop import over\nassert over(5, 3)\nwhile over(4, 3) or over(3, 3): pass\n")
    monkeypatch.setattr(ci_mutation.Copy, "prepare", lambda self: setattr(self, "timeout", 2))
    build = f"{sys.executable} -c \"import sys; sys.exit('limit - 1' in open('src/shop.py').read())\""
    assert run("--build", build) == 0
    assert "2 caught, 0 missed, 1 didn't build" in capsys.readouterr().out


def test_limits_leave_the_rest_untried(repo, capsys):
    assert run("--limit", "1") == 0
    assert "1 caught, 0 missed, 0 didn't build, 2 not tried" in capsys.readouterr().out
    assert run("--minutes", "0") == 0
    assert "0 caught, 0 missed, 0 didn't build, 3 not tried" in capsys.readouterr().out


def test_the_copy_has_new_files_linked_ones_and_what_setup_makes(repo):
    (repo / "ignored").mkdir()
    (repo / "ignored" / "data").write_text("1")
    (repo / "new.txt").write_text("1")
    (repo / "link").symlink_to("new.txt")
    (repo / "check.py").write_text(
        STRICT + "import os\nassert open('ignored/data').read() == open('link').read() == open('made').read().strip()\n"
        "assert os.path.islink('link') and 'GITHUB_ENV' not in os.environ\n")
    assert run("--link", "ignored", "--setup", "echo 1 > made") == 0


def test_a_cmake_build_folder_is_neither_copied_nor_broken(repo, tmp_path):
    (repo / "out" / "sub").mkdir(parents=True)
    for name in ("out/CMakeCache.txt", "out/sub/made.c", "outer.c"):
        (repo / name).write_text("int a = 1 + 2;\n")

    ci_mutation.copy_repository(repo, tmp_path / "copy", [])

    assert not (tmp_path / "copy" / "out").exists() and (tmp_path / "copy" / "outer.c").exists()
    changed = ci_mutation.changed_lines(repo, "HEAD")
    assert "outer.c" in changed and not any(path.startswith("out/") for path in changed)


def test_a_submodule_comes_along(repo, tmp_path):
    repo_with(tmp_path / "library", {"part.py": "VALUE = 1\n"})
    git(tmp_path / "library", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", str(tmp_path / "library"), "library")
    (repo / "check.py").write_text(STRICT + "from library.part import VALUE\nassert VALUE == 1\n")
    assert run() == 0


def test_it_runs_from_a_subdirectory(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo / "src")
    (repo / "src" / "check.py").write_text(STRICT.replace("src.", ""))
    assert ci_mutation.main(["--base", "HEAD", "--source", "shop.py", "--", sys.executable, "check.py"]) == 0
    assert "3 caught" in capsys.readouterr().out


def test_origins_main_branch_is_the_default_base(repo, capsys):
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert ci_mutation.main(["--exclude", "check", "--", sys.executable, "check.py"]) == 0
    assert "3 caught" in capsys.readouterr().out


@pytest.mark.parametrize("args,message", [
    (["--base", "nowhere", "--", "true"], "can't tell what changed since nowhere"),
    (["--", "true"], "can't tell what changed since origin/main"),
    (["--base", "HEAD", "--", "false"], "the tests failed in the copy before anything was changed"),
    (["--base", "HEAD", "--setup", "echo oops; false", "--", "true"], "--setup failed in the copy before anything was changed:\noops"),
])
def test_what_cannot_be_tried_is_not_a_pass(repo, capsys, args, message):
    assert ci_mutation.main(args) == 2
    assert message in capsys.readouterr().err


def test_nothing_changed_is_a_pass_and_no_repository_is_not(repo, capsys, monkeypatch, tmp_path):
    git(repo, "checkout", "-q", "src/shop.py")
    assert run() == 0
    assert "no changed line to break" in capsys.readouterr().out
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    assert run() == 2
    assert "not in a git repository" in capsys.readouterr().err
