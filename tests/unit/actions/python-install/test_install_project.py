"""install_project.py: what pip is asked to install."""

import subprocess
import sys

import pytest

from script_helpers import load_script

install = load_script("actions/python-install/install_project.py")

LOCKED = ["--require-hashes", "--no-deps", "-r", "requirements-dev.txt"]
ITSELF = ["--no-deps", "--no-build-isolation", "-e", "."]


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A function that runs main in a project of the files given: (status, pip's arguments)."""
    monkeypatch.chdir(tmp_path)

    def run_main(files, status=0):
        for name, text in files.items():
            (tmp_path / name).write_text(text)
        commands = []

        def run(command, **_):
            commands.append(command)
            return subprocess.CompletedProcess(command, status)
        result = install.main({"LOCK": "requirements-dev.txt"}, run)
        assert all(command[:4] == [sys.executable, "-m", "pip", "install"] for command in commands)
        return result, [command[4:] for command in commands]
    return run_main


@pytest.mark.parametrize("files, expected", [
    ({"requirements-dev.txt": "", "pyproject.toml": "[project]\n"}, [LOCKED, ITSELF]),
    ({"requirements-dev.txt": "", "setup.py": ""}, [LOCKED, ITSELF]),
    ({"requirements-dev.txt": "", "pyproject.toml": "[tool.testrex]\n"}, [LOCKED]),
    ({"requirements-dev.txt": ""}, [LOCKED]),
    ({"pyproject.toml": "[project]\n"}, [["-e", ".[dev]"]]),
])
def test_the_lock_is_used_when_there_is_one(installed, files, expected):
    assert installed(files) == (0, expected)


def test_a_failed_install_stops_there(installed):
    assert installed({"requirements-dev.txt": "", "setup.py": ""}, status=2) == (2, [LOCKED])


def test_a_directory_is_not_a_lock(tmp_path):
    assert install.installs("", tmp_path) == [["-e", ".[dev]"]]
