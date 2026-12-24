"""Audit each hash-locked requirements file in FILES with pip-audit.

Usage: audit_locks.py PIP_AUDIT

FILES is separated by whitespace, and may hold globs. One lock at a time: each is its own
environment, and pip-audit given several refuses a package they pin at different versions.
"""

import glob
import os
import subprocess
import sys

OPTIONS = ("--require-hashes", "--disable-pip", "--strict", "--progress-spinner", "off", "-r")


def lock_files(patterns):
    """Each file the patterns match, in order; a pattern that matches none stays, and fails its audit."""
    return [name for pattern in patterns.split() for name in sorted(glob.glob(pattern)) or [pattern]]


def main(argv=None, env=None, run=subprocess.run):
    """Audit them all, annotating each that fails; 1 when any does, or there is nothing to audit."""
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    files = lock_files(env.get("FILES", ""))
    if not files:
        print("::error::no requirements files to audit")
        return 1
    failed = []
    for name in files:
        print(f"::group::{name}", flush=True)
        if run([argv[0], *OPTIONS, name], check=False).returncode:
            failed.append(name)
        print("::endgroup::", flush=True)
    for name in failed:
        print(f"::error file={name}::pip-audit found a vulnerable or unauditable requirement in {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
