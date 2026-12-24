"""Check the current directory with ruff.

Usage: run_ruff.py RUFF

A project with a ruff config, a ruff.toml or a [tool.ruff] table, is held to that. Any other is
held to the rules in SELECT, from the environment.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

CONFIGS = ("ruff.toml", ".ruff.toml")
TABLE = re.compile(r"^\[tool\.ruff\b", re.MULTILINE)


def has_config(directory):
    """Whether a directory configures ruff."""
    project = directory / "pyproject.toml"
    return (any((directory / name).is_file() for name in CONFIGS)
            or project.is_file() and TABLE.search(project.read_text(encoding="utf-8")) is not None)


def main(argv=None, env=None, run=subprocess.run):
    """ruff's exit status."""
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    options = [] if has_config(Path.cwd()) else ["--select", env["SELECT"]]
    return run([argv[0], "check", *options, "--output-format", "github", "."], check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
