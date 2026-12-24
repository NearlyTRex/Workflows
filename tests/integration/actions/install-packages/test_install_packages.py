"""install_packages.sh, with stand-ins for the package managers, sudo and id that log how they were called."""

import os
import subprocess

import pytest

from script_helpers import ROOT

SCRIPT = ROOT / "actions" / "install-packages" / "install_packages.sh"

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("bash")]


@pytest.fixture
def install(tmp_path):
    """A function that runs the script as a user: (status, what was run)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in {"apt-get": 'echo "apt-get $*"; [ "$1" != "$FAIL" ]', "brew": 'echo "brew $*"', "sudo": 'echo -n "sudo "; "$@"', "id": 'echo "$USER_ID"'}.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{text}\n")
        (bin_dir / name).chmod(0o755)

    def run(system, user="1001", fail="", **env):
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "RUNNER_OS": system, "USER_ID": user, "FAIL": fail, **env}
        finished = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
        return finished.returncode, finished.stdout.splitlines()
    return run


def test_linux_installs_with_sudo(install):
    assert install("Linux", APT=" ninja-build  ccache ", BREW="other") == (
        0, ["sudo apt-get update", "sudo apt-get install -y --no-install-recommends ninja-build ccache"])


def test_root_in_a_container_needs_no_sudo(install):
    assert install("Linux", user="0", APT="git") == (0, ["apt-get update", "apt-get install -y --no-install-recommends git"])


def test_macos_installs_with_homebrew(install):
    assert install("macOS", APT="other", BREW="ninja ccache") == (0, ["brew install ninja ccache"])


@pytest.mark.parametrize("system, env", [("Linux", {"APT": " ", "BREW": "a"}), ("macOS", {"APT": "a"}), ("Windows", {"APT": "a", "BREW": "a"})])
def test_a_system_without_packages_is_left_alone(install, system, env):
    assert install(system, **env) == (0, [])


def test_a_failed_update_stops_there(install):
    status, ran = install("Linux", fail="update", APT="git")

    assert status != 0
    assert ran == ["sudo apt-get update"]
