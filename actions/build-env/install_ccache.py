"""Install a pinned ccache release on a Windows runner, first on PATH.

Reads RUNNER_ARCH, RUNNER_TEMP and GITHUB_PATH from the environment; for Windows runners, which
have no ccache and no package manager that pins one.

RUNNER_ARCH=X64|ARM64  download ccache's own Windows build for that machine, check it against
                       the sha256 pinned in actions/shared/tool-versions.json, unpack it under RUNNER_TEMP, and put
                       the folder holding ccache.exe first on PATH for later steps.
"""

import hashlib
import importlib.util
import io
import json
import os
import sys
import zipfile
from pathlib import Path


def load_downloads():
    """The shared download.py, which tries again after a temporary failure."""
    spec = importlib.util.spec_from_file_location("download", Path(__file__).parents[1] / "shared" / "download.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


downloads = load_downloads()

PINS = Path(__file__).parents[1] / "shared" / "tool-versions.json"
RELEASE_URL = "https://github.com/ccache/ccache/releases/download/v{version}/ccache-{version}-windows-{machine}.zip"
MACHINES = {"X64": "x86_64", "ARM64": "aarch64"}


def pinned_release(arch):
    """The version pinned, and its archive for a machine in MACHINES."""
    pins = json.loads(PINS.read_text(encoding="utf-8"))["ccache"]
    url = RELEASE_URL.format(version=pins["version"], machine=MACHINES[arch])
    return pins["version"], downloads.Pinned(url, pins["sha256"][arch])


def main(env=None, download=downloads.fetch):
    """Download, check, unpack and put ccache on PATH; 1 when the machine or download won't do."""
    env = os.environ if env is None else env
    arch = env.get("RUNNER_ARCH", "")
    if arch not in MACHINES:
        print(f"::error::ccache publishes no Windows build for {arch or 'this machine'}")
        return 1
    version, release = pinned_release(arch)
    data = download(release.url)
    if hashlib.sha256(data).hexdigest() != release.sha256:
        print(f"::error::{release.url} does not match its pinned sha256")
        return 1
    target = Path(env["RUNNER_TEMP"], "ccache-install")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(target)
    found = sorted(target.glob("*/ccache.exe"))
    if len(found) != 1:
        print(f"::error::{release.url} does not hold one ccache.exe in a folder")
        return 1
    bin_dir = found[0].parent
    with open(env["GITHUB_PATH"], "a", encoding="utf-8") as path_file:
        path_file.write(f"{bin_dir}\n")
    print(f"ccache {version} in {bin_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
