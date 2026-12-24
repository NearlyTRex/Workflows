"""audit_locks.py, with a stand-in for pip-audit that reports what each file is said to hold."""

import datetime
import json
import subprocess
from pathlib import Path

import pytest

from script_helpers import load_script

audit = load_script("actions/pip-audit/audit_locks.py")

TODAY = datetime.date(2026, 12, 24)
UNFIXED = {"id": "CVE-1", "fix_versions": [], "aliases": ["GHSA-a"]}
FIXED = {"id": "CVE-2", "fix_versions": ["1.9", "2.1"], "aliases": []}


@pytest.fixture
def audited(tmp_path, monkeypatch, capsys):
    """A function that runs main where a.txt and b.txt are clean, and other files hold what is given:
    (status, the files audited, the lines printed)."""
    monkeypatch.chdir(tmp_path)
    for name in ("b.txt", "a.txt"):
        (tmp_path / name).touch()

    def run_main(files, ignored=None, **found):
        if ignored is not None:
            (tmp_path / ".pip-audit-ignore").write_text(ignored, encoding="utf-8")
        seen = []

        def run(command, **_):
            *start, _output, report, _file, name = command
            assert start == ["pip-audit", *audit.OPTIONS]
            seen.append(name)
            if name == "gone.txt":
                return subprocess.CompletedProcess(command, 1)
            vulnerabilities = found.get(name.removesuffix(".txt"), [])
            packages = [{"name": "clean", "version": "1.0", "vulns": []}, {"name": "pillow", "version": "2.0", "vulns": vulnerabilities}]
            Path(report).write_text(json.dumps({"dependencies": packages}), encoding="utf-8")
            return subprocess.CompletedProcess(command, int(bool(vulnerabilities)))
        status = audit.main(["pip-audit"], {"FILES": files}, run, TODAY)
        return status, seen, capsys.readouterr().out.splitlines()
    return run_main


def test_each_lock_is_audited_by_itself(audited):
    assert audited("b.txt  a.txt\n") == (
        0, ["b.txt", "a.txt"], ["::group::b.txt", "::endgroup::", "::group::a.txt", "::endgroup::"])


def test_one_that_fails_does_not_hide_the_next(audited):
    status, seen, lines = audited("bad.txt gone.txt a.txt", bad=[FIXED])

    assert (status, seen) == (1, ["bad.txt", "gone.txt", "a.txt"])
    assert lines[-2:] == [
        "::error file=bad.txt::pillow 2.0 has CVE-2: upgrade to 1.9 or 2.1",
        "::error file=gone.txt::pip-audit could not audit this file; its output above says why"]


def test_a_failure_with_nothing_found_is_not_a_pass():
    def run(command, **_):
        Path(command[-3]).write_text('{"dependencies": [{"name": "odd", "skip_reason": "not on PyPI"}]}', encoding="utf-8")
        return subprocess.CompletedProcess(command, 1)

    assert audit.read_vulnerabilities("pip-audit", "a.txt", run) is None


def test_a_glob_stands_for_each_file_it_matches(audited):
    assert audited("?.txt")[:2] == (0, ["a.txt", "b.txt"])


def test_nothing_to_audit_is_not_a_pass(audited):
    assert audited(" ") == (1, [], ["::error::no requirements files to audit"])


def test_one_without_a_fix_fails_until_it_is_accepted(audited):
    status, _, lines = audited("bad.txt", bad=[UNFIXED])

    assert status == 1
    assert lines[-1].startswith("::error file=bad.txt::pillow 2.0 has CVE-1, which no version fixes yet: do without the package")


@pytest.mark.parametrize("name", ["CVE-1", "cve-1", "GHSA-a"])
def test_an_accepted_one_without_a_fix_passes_and_is_mentioned(audited, name):
    status, _, lines = audited("bad.txt a.txt", f"# accepted\n\n{name} exp:2027-01-01  # unreachable\n", bad=[UNFIXED])

    assert status == 0
    assert "ignored: pillow 2.0 has CVE-1, which no version fixes yet" in lines


def test_accepting_one_does_not_accept_another(audited):
    status, _, lines = audited("bad.txt", "CVE-1 exp:2027-01-01  # unreachable\n", bad=[UNFIXED, {**UNFIXED, "id": "CVE-3", "aliases": []}])

    assert status == 1
    assert [line for line in lines if line.startswith("::error")] == [
        line for line in lines if "CVE-3" in line]


def test_an_accepted_one_fails_once_it_has_a_fix(audited):
    status, _, lines = audited("bad.txt", "CVE-2 exp:2027-01-01  # unreachable\n", bad=[FIXED])

    assert (status, lines[-1]) == (
        1, "::error file=bad.txt::pillow 2.0 has CVE-2: upgrade to 1.9 or 2.1, and delete it from .pip-audit-ignore")


def test_an_accepted_one_no_file_has_any_more_fails(audited):
    status, _, lines = audited("a.txt b.txt", "# why\nCVE-1 exp:2027-01-01  # unreachable\n")

    assert (status, lines[-1]) == (
        1, "::error file=.pip-audit-ignore,line=2::no audited file has CVE-1 any more: delete this line")


def test_a_file_that_could_not_be_audited_may_still_have_it(audited):
    status, _, lines = audited("gone.txt", "CVE-1 exp:2027-01-01  # unreachable\n")

    assert status == 1
    assert not any("any more" in line for line in lines)


@pytest.mark.parametrize("line", ["CVE-1 exp:2027-01-01", "CVE-1 exp:2027-01-01  #"])
def test_accepting_one_takes_a_reason(audited, line):
    status, _, lines = audited("bad.txt", line, bad=[UNFIXED])

    assert (status, lines[-1]) == (
        1, "::error file=.pip-audit-ignore,line=1::say after a # why CVE-1 is safe to ignore")


@pytest.mark.parametrize("expiry", ["", " exp:", " exp:soon", " exp:2027-02-30", " and CVE-2 exp:2027-01-01"])
def test_accepting_one_takes_a_date(audited, expiry):
    status, _, lines = audited("bad.txt", f"CVE-1{expiry}  # unreachable", bad=[UNFIXED])

    assert (status, lines[-1]) == (
        1, "::error file=.pip-audit-ignore,line=1::CVE-1 needs the last day to accept it, at most 90 days ahead: "
        "`CVE-1 exp:2027-03-24  # reason`")


@pytest.mark.parametrize("expiry,message", [
    ("2026-12-23", "CVE-1 was accepted until 2026-12-23: do without the package, or if the reason still holds, "
                   "ask a maintainer to set a new date"),
    ("2026-12-24", None),
    ("2027-03-24", None),
    ("2027-03-25", "CVE-1 is accepted until 2027-03-25, more than 90 days ahead: use 2027-03-24 or sooner"),
])
def test_one_is_accepted_through_its_last_day_and_not_too_far_ahead(audited, expiry, message):
    status, _, lines = audited("bad.txt", f"CVE-1 exp:{expiry}  # unreachable", bad=[UNFIXED])

    assert status == int(message is not None)
    assert [line for line in lines if line.startswith("::error")] == (
        [f"::error file=.pip-audit-ignore,line=1::{message}"] if message else [])


def test_the_date_is_todays_by_default(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".pip-audit-ignore").write_text("CVE-1 exp:2020-01-01  # unreachable", encoding="utf-8")

    audit.main(["pip-audit"], {"FILES": "gone.txt"}, lambda command, **_: subprocess.CompletedProcess(command, 1))

    assert "CVE-1 was accepted until 2020-01-01" in capsys.readouterr().out
