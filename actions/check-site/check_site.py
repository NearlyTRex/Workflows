"""Check a built Pages site before it is uploaded.

A site with no index.html deploys fine and then answers 404 at its root, and one past GitHub
Pages' 1 GB limit fails at deploy, after the build's time is spent. Both fail here instead.

Usage:
    check_site.py DIRECTORY
"""

import sys
from pathlib import Path

# GitHub Pages refuses a published site larger than this
LIMIT_BYTES = 1024**3


def site_size(directory):
    """The number of files under directory and their total size in bytes."""
    files = [path for path in directory.rglob("*") if path.is_file()]
    return len(files), sum(path.stat().st_size for path in files)


def site_problems(directory):
    """What keeps directory from deploying as a working site; empty when nothing does."""
    if not directory.is_dir():
        return [f"{directory} is not a directory; did the build write the site somewhere else?"]
    problems = []
    if not (directory / "index.html").is_file():
        problems.append(f"{directory} has no index.html, so the site's root would answer 404")
    _, size = site_size(directory)
    if size > LIMIT_BYTES:
        problems.append(f"{directory} holds {size:,} bytes, over GitHub Pages' {LIMIT_BYTES:,}-byte limit")
    return problems


def main(argv=None):
    """Annotate each problem with the site in argv[0]; 1 when there is any."""
    argv = sys.argv[1:] if argv is None else argv
    directory = Path(argv[0])
    problems = site_problems(directory)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        return 1
    count, size = site_size(directory)
    print(f"{directory}: {count} files, {size:,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
