"""Lint every tracked YAML file with yamllint.

Usage: run_yamllint.py YAMLLINT

With the repo's own config, its warnings show as annotations too. Without one, only errors do:
the relaxed preset's style warnings would flood a repo that never opted into a YAML style.
"""

import subprocess
import sys
from pathlib import Path

CONFIGS = (".yamllint", ".yamllint.yaml", ".yamllint.yml")
ERRORS_ONLY = ("--no-warnings", "-d", "{extends: relaxed, rules: {line-length: disable}}")


def main(argv=None, run=subprocess.run):
    """yamllint's exit status over the tracked files; 0 when there are none."""
    argv = sys.argv[1:] if argv is None else argv
    listed = run(["git", "ls-files", "-z", "*.yml", "*.yaml"], capture_output=True, text=True, check=True)
    files = [name for name in listed.stdout.split("\0") if name]
    if not files:
        print("No tracked YAML files")
        return 0
    options = () if any(Path(name).is_file() for name in CONFIGS) else ERRORS_ONLY
    return run([argv[0], "--format", "github", *options, *files], check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
