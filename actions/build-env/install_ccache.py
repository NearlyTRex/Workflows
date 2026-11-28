"""Install a pinned ccache release on a Windows runner, first on PATH.

Reads RUNNER_ARCH, RUNNER_TEMP and GITHUB_PATH from the environment; for Windows runners, which
have no ccache and no package manager that pins one.

RUNNER_ARCH=X64|ARM64  download ccache's own Windows build of VERSION for that machine, check it
                       against the sha256 pinned in RELEASES, unpack it under RUNNER_TEMP, and put
                       the folder holding ccache.exe first on PATH for later steps.
"""

import hashlib
import io
import os
import sys
import urllib.request
import zipfile
from collections import namedtuple
from pathlib import Path

Release = namedtuple("Release", "url sha256")

VERSION = "4.14.3"
BASE = f"https://github.com/ccache/ccache/releases/download/v{VERSION}"
# A new version needs the sha256 GitHub lists for each asset.
RELEASES = {
    "X64": Release(f"{BASE}/ccache-{VERSION}-windows-x86_64.zip",
                   "c845c3d65be81954c75659145a522a793a27586bf940c5dcfe18af33fa1a67dd"),
    "ARM64": Release(f"{BASE}/ccache-{VERSION}-windows-aarch64.zip",
                     "4c12ee652936c83b7730ff16f93c86e9e905a91aed9549ce1304185f33c8b3e4"),
}


def fetch(url):
    """The body at url, waiting up to five minutes for it."""
    with urllib.request.urlopen(url, timeout=300) as response:
        return response.read()


def main(env=None, download=fetch):
    """Download, check, unpack and put ccache on PATH; 1 when the machine or download won't do."""
    env = os.environ if env is None else env
    arch = env.get("RUNNER_ARCH", "")
    if arch not in RELEASES:
        print(f"::error::ccache publishes no Windows build for {arch or 'this machine'}")
        return 1
    release = RELEASES[arch]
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
    print(f"ccache {VERSION} in {bin_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
