"""audit_locks.py, with a stand-in for pip-audit that fails the files named bad."""

import subprocess

import pytest

from script_helpers import load_script

audit = load_script("actions/pip-audit/audit_locks.py")


@pytest.fixture
def audited(tmp_path, monkeypatch):
    """A function that runs main beside a.txt, b.txt and bad.txt: (status, the files audited)."""
    monkeypatch.chdir(tmp_path)
    for name in ("b.txt", "a.txt", "bad.txt"):
        (tmp_path / name).touch()

    def run_main(files):
        seen = []

        def run(command, **_):
            assert command[:-1] == ["pip-audit", *audit.OPTIONS]
            seen.append(command[-1])
            return subprocess.CompletedProcess(command, int("bad" in command[-1] or "gone" in command[-1]))
        return audit.main(["pip-audit"], {"FILES": files}, run), seen
    return run_main


def test_each_lock_is_audited_by_itself(audited, capsys):
    assert audited("b.txt  a.txt\n") == (0, ["b.txt", "a.txt"])
    assert capsys.readouterr().out == "::group::b.txt\n::endgroup::\n::group::a.txt\n::endgroup::\n"


def test_one_that_fails_does_not_hide_the_next(audited, capsys):
    assert audited("bad.txt gone.txt a.txt") == (1, ["bad.txt", "gone.txt", "a.txt"])
    assert capsys.readouterr().out.splitlines()[-2:] == [
        f"::error file={name}::pip-audit found a vulnerable or unauditable requirement in {name}" for name in ("bad.txt", "gone.txt")]


def test_a_glob_stands_for_each_file_it_matches(audited):
    assert audited("?.txt") == (0, ["a.txt", "b.txt"])


def test_nothing_to_audit_is_not_a_pass(audited, capsys):
    assert audited(" ") == (1, [])
    assert capsys.readouterr().out == "::error::no requirements files to audit\n"
