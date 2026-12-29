"""Say whether a pull request or a push changed anything under some paths.

A pull request is compared with the branch it merges into, and a push with the commit before it.
Anything else counts as changed, and so does a push whose earlier commit is unknown (a new branch,
a force push), so that a job this decides on is never skipped by mistake.

Reads PATHS (git pathspecs, separated by whitespace), EVENT, BEFORE and TOKEN from the environment,
and writes changed=true or false to $GITHUB_OUTPUT. Only the commits' file lists are compared, so
the checkout need not hold the files. A pull request needs fetch-depth 2, for its merge commit's
parent. A path that names nothing is an error: a misspelt one would skip the job for good.
"""

import base64
import os
import subprocess
import sys

SHOWN = 20


def git(*args, env=None):
    """Run git with args, its output captured."""
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False, env=env)


def fetch(sha, env):
    """Bring in the commit sha alone, without its files' contents. Whether it is there afterwards."""
    if git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0:
        return True
    # In the environment, not the arguments, which any process can read
    login = base64.b64encode(f"x-access-token:{env.get('TOKEN', '')}".encode()).decode()
    auth = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {login}"} if env.get("TOKEN") else {}
    return git("fetch", "--quiet", "--no-tags", "--depth=1", "--filter=blob:none", "origin", sha,
               env={**os.environ, **auth}).returncode == 0


def base_of(env):
    """The commit to compare HEAD with, or None when there is none to be sure of."""
    event, before = env.get("EVENT", ""), env.get("BEFORE", "")
    if event == "pull_request" and git("rev-parse", "--verify", "--quiet", "HEAD^2").returncode == 0:
        return "HEAD^1"
    # A new branch reports its earlier commit as all zeros.
    if event == "push" and before.strip("0") and fetch(before, env):
        return before
    return None


def listed(*args):
    """The file names a git command prints, one per NUL."""
    result = git(*args)
    result.check_returncode()
    return [name for name in result.stdout.split("\0") if name]


def changed_files(base, paths):
    """The files under paths that differ between base and HEAD, deleted ones included."""
    return listed("diff-tree", "-r", "-z", "--name-only", "--no-renames", base, "HEAD", "--", *paths)


def main(env=None):
    """Compare, print the files that changed, and set the changed output."""
    env = os.environ if env is None else env
    paths = env["PATHS"].split()
    if not paths:
        print("::error::paths is empty")
        return 1
    base = base_of(env)
    files = changed_files(base, paths) if base else []
    unknown = [path for path in paths
               if not listed("ls-files", "-z", "--", path) and not (base and changed_files(base, [path]))]
    for path in unknown:
        print(f"::error::{path}: no file in the repository matches; fix the path or remove it")
    if unknown:
        return 1
    if base:
        print(f"{len(files)} files changed under {' '.join(paths)}")
        print("".join(f"  {name}\n" for name in files[:SHOWN]), end="")
    else:
        print("Nothing to compare with, so this counts as changed")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"changed={'true' if files or not base else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
