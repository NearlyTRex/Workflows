"""Audit each hash-locked requirements file in FILES with pip-audit.

Usage: audit_locks.py PIP_AUDIT

FILES is separated by whitespace, and may hold globs. One lock at a time: each is its own
environment, and pip-audit given several refuses a package they pin at different versions.

A vulnerability that has no fix yet and that the code can't reach is accepted in .pip-audit-ignore,
one to a line with the reason: `CVE-2026-1234  # only affects the TIFF reader, which nothing calls`.
It fails again once a fixed version is out, or when no file has it any more.
"""

import glob
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

IGNORE_FILE = ".pip-audit-ignore"
OPTIONS = ("--require-hashes", "--disable-pip", "--strict", "--progress-spinner", "off", "-f", "json")


def lock_files(patterns):
    """Each file the patterns match, in order; a pattern that matches none stays, and fails its audit."""
    return [name for pattern in patterns.split() for name in sorted(glob.glob(pattern)) or [pattern]]


def read_ignored(path):
    """The accepted vulnerabilities as {id: line number}, and an error for each without a reason."""
    ignored, errors = {}, []
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for number, line in enumerate(text.splitlines(), 1):
        name, _, reason = line.partition("#")
        if not name.strip():
            continue
        ignored[name.strip().upper()] = number
        if not reason.strip():
            errors.append(f"::error file={path},line={number}::say why {name.strip()} is safe to ignore: `{name.strip()}  # reason`")
    return ignored, errors


def read_vulnerabilities(audit, name, run):
    """Each (package and version, vulnerability) pip-audit finds in the file, or None when it can't audit it."""
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report.json"
        status = run([audit, *OPTIONS, "-o", str(report), "-r", name], check=False).returncode
        text = report.read_text(encoding="utf-8") if report.exists() else ""
    found = [(f"{package['name']} {package.get('version', '')}".strip(), vulnerability)
             for package in (json.loads(text)["dependencies"] if text else [])
             for vulnerability in package.get("vulns", [])]
    return None if status and not found else found


def problem(package, vulnerability, ignored):
    """What to do about the vulnerability, or None when it is ignored and still has no fix."""
    fixes = " or ".join(vulnerability["fix_versions"])
    if fixes:
        cleanup = f", and delete it from {IGNORE_FILE}" if ignored else ""
        return f"{package} has {vulnerability['id']}: upgrade to {fixes}{cleanup}"
    if ignored:
        return None
    return (f"{package} has {vulnerability['id']}, which no version fixes yet: do without the package, or if the code can't "
            f"reach the problem, ask a maintainer to accept it in {IGNORE_FILE}")


def audit_file(audit, name, ignored, run):
    """Audit one file: the messages for what is wrong with it, and the ignored ids it has, or may have."""
    found = read_vulnerabilities(audit, name, run)
    if found is None:
        return ["pip-audit could not audit this file; its output above says why"], set(ignored)
    messages, used = [], set()
    for package, vulnerability in found:
        ids = {alias.upper() for alias in (vulnerability["id"], *vulnerability.get("aliases", []))} & ignored.keys()
        used |= ids
        message = problem(package, vulnerability, bool(ids))
        if message:
            messages.append(message)
        else:
            print(f"ignored: {package} has {vulnerability['id']}, which no version fixes yet")
    return messages, used


def main(argv=None, env=None, run=subprocess.run):
    """Audit them all, annotating each problem; 1 when there is any, or there is nothing to audit."""
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    files = lock_files(env.get("FILES", ""))
    if not files:
        print("::error::no requirements files to audit")
        return 1
    ignored, errors = read_ignored(Path(IGNORE_FILE))
    unused = set(ignored)
    for name in files:
        print(f"::group::{name}", flush=True)
        messages, used = audit_file(argv[0], name, ignored, run)
        print("::endgroup::", flush=True)
        errors += [f"::error file={name}::{message}" for message in messages]
        unused -= used
    errors += [f"::error file={IGNORE_FILE},line={line}::no audited file has {name} any more: delete this line"
               for name, line in ignored.items() if name in unused]
    print(*errors, sep="\n", end="\n" if errors else "")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
