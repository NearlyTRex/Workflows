"""inno_setup.py, with stand-ins for Chocolatey and Inno Setup's compiler."""

import subprocess

import pytest

from script_helpers import load_script

inno = load_script("actions/inno-setup/inno_setup.py")


@pytest.fixture
def build(tmp_path):
    """A function that runs main where each program exits as given: (status, commands, waits)."""
    def run_main(*statuses, installed=True, version="6.4.3"):
        if installed:
            (tmp_path / "Inno Setup 6").mkdir()
            (tmp_path / "Inno Setup 6" / "ISCC.exe").touch()
        commands, waits, answers = [], [], iter(statuses)

        def run(command, **_):
            commands.append(command)
            return subprocess.CompletedProcess(command, next(answers))
        env = {"INNO_VERSION": version, "INSTALLER": "setup.iss", "VERSION": "1.2.3", "DEFINE": "AppVersion", "ProgramFiles(x86)": str(tmp_path)}
        return inno.main(env, run, waits.append), commands, waits
    return run_main


def test_the_script_is_compiled_with_its_version(build, tmp_path):
    status, commands, waits = build(0, 0)

    assert (status, waits) == (0, [])
    assert commands == [["choco", "install", "innosetup", "--version", "6.4.3", "--no-progress", "-y"],
                        [str(tmp_path / "Inno Setup 6" / "ISCC.exe"), "/DAppVersion=1.2.3", "setup.iss"]]


def test_without_a_version_the_pinned_one_is_installed(build, tmp_path, monkeypatch):
    pins = tmp_path / "pins.json"
    pins.write_text('{"inno-setup": "6.9.0"}')
    monkeypatch.setattr(inno, "PINS", pins)

    assert build(0, 0, version="")[1][0][:5] == ["choco", "install", "innosetup", "--version", "6.9.0"]


def test_an_install_that_fails_is_tried_again_after_a_longer_wait_each_time(build, capsys):
    status, commands, waits = build(1, 1, 0, 0)

    assert (status, len(commands), waits) == (0, 4, [30, 60])
    assert "::warning::Installing Inno Setup failed (attempt 2 of 3); retrying in 60s" in capsys.readouterr().out


def test_the_last_failure_is_not_waited_after(build, capsys):
    status, commands, waits = build(1, 1, 1)

    assert (status, len(commands), waits) == (1, 3, [30, 60])
    assert capsys.readouterr().out.count("::warning::") == 2


@pytest.mark.parametrize("statuses, installed, problem", [
    ((1, 1, 1), True, "::error::Could not install Inno Setup 6.4.3 from Chocolatey"),
    ((0,), False, "::error::ISCC.exe not found after installing Inno Setup"),
    ((0, 2), True, "::error file=setup.iss::Inno Setup failed with exit code 2"),
])
def test_each_failure_is_named(build, capsys, statuses, installed, problem):
    assert build(*statuses, installed=installed)[0] == 1
    assert capsys.readouterr().out.splitlines()[-1] == problem
