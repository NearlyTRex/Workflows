"""Fail on a run step that decides anything: its logic belongs in a script a test can call.

Usage: check_inline_scripts.py [--exclude REGEX] [PATH]...

Reads the workflows and composite actions under each PATH, by default .github and actions, and
reports each line of a run step that opens a branch, a loop or a function, in bash or PowerShell.
A step that only runs commands is fine, however many. So is choosing Python's name by RUNNER_OS,
which no script in Python can do for itself. A line may be left where it is with a comment on it
or above it: "inline-script: why".
"""

import argparse
import re
import sys
from pathlib import Path

RUN = re.compile(r"^(?P<indent>\s*(?:- )?)run:\s*(?P<text>.*)$")
BLOCK = re.compile(r"[|>][+-]?\d*[+-]?\s*(?:#.*)?")
LOGIC = re.compile(r"^\s*(?:if|elif|else|for|foreach|while|until|case|switch|try|function)\b|^\s*\w+\s*\(\)\s*\{"
                   r"|(?:;|&&|\|\||\bdo|\bthen)\s*(?:if|for|while|case)\b")
PICKS_PYTHON = re.compile(r'if \[ "\$RUNNER_OS" = Windows \]; then python="python"; else python="python3"; fi')
ALLOWED = re.compile(r"#\s*inline-script:\s*\S")


def run_lines(text):
    """(number, line) for every line of every run step in a workflow or action."""
    lines = text.splitlines()
    inside = None
    for number, line in enumerate(lines, 1):
        indent = len(line) - len(line.lstrip())
        if inside is not None and (not line.strip() or indent > inside):
            yield number, line
            continue
        inside = None
        if match := RUN.match(line):
            if BLOCK.fullmatch(match["text"]):
                inside = len(match["indent"])
            else:
                yield number, match["text"].strip("'\"")


def problems(text):
    """(number, line) for each line of a run step that decides something and isn't excused."""
    lines = text.splitlines()
    return [(number, line.strip()) for number, line in run_lines(text)
            if LOGIC.search(line) and not PICKS_PYTHON.search(line)
            and not any(ALLOWED.search(near) for near in lines[max(number - 2, 0):number])]


def main(argv=None):
    """Annotate each line that decides something; 1 when there is any."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exclude", help="regex of files to leave out")
    parser.add_argument("paths", nargs="*", type=Path, default=[Path(".github"), Path("actions")])
    args = parser.parse_args(argv)
    files = [file for path in args.paths for file in sorted(path.rglob("*.y*ml"))
             if not (args.exclude and re.search(args.exclude, file.as_posix()))]
    found = [(file, *problem) for file in files for problem in problems(file.read_text(encoding="utf-8"))]
    for file, number, line in found:
        print(f"::error file={file},line={number}::move this into a script with a test, and run that: {line}")
    if not found:
        print(f"No logic in the run steps of {len(files)} files")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
