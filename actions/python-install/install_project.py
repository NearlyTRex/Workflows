"""Install the project in the current directory, and what its tests need, into this Python.

With the hash-locked file LOCK names, everything comes from it, and the project itself is added
without looking for anything more. A repo that only uses Python for its tests, such as a Node
project tested through pytest-testrex, has no project to add. Without the file, the project is
installed with its dev extra.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

PROJECT = re.compile(r"^\[project\]", re.MULTILINE)


def is_project(directory):
    """Whether a directory holds a Python project pip can install."""
    config = directory / "pyproject.toml"
    return ((directory / "setup.py").is_file()
            or config.is_file() and PROJECT.search(config.read_text(encoding="utf-8")) is not None)


def installs(lock, directory):
    """The arguments of each pip install the project needs, in order."""
    if not (lock and (directory / lock).is_file()):
        return [["-e", ".[dev]"]]
    found = [["--require-hashes", "--no-deps", "-r", lock]]
    return found + ([["--no-deps", "--no-build-isolation", "-e", "."]] if is_project(directory) else [])


def main(env=None, run=subprocess.run):
    """Run each install, stopping at the first that fails; its status."""
    env = os.environ if env is None else env
    for arguments in installs(env.get("LOCK", ""), Path.cwd()):
        status = run([sys.executable, "-m", "pip", "install", *arguments], check=False).returncode
        if status:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
