"""Delete the caches cpp-build no longer needs, so GitHub doesn't evict ones it does.

Each run saves its ccache under a new key and restores only the newest, so every older one is
dead weight, and near the repository's limit GitHub makes room by last use instead: a cache that
only releases use goes before yesterday's copy of a daily one. This deletes, per branch:

- each ccache and rolling cache but the newest of its name;
- each dependency cache but the newest of its name;
- every cache of a pull request that is closed.

Other caches are left alone. Reads REPO, DRY_RUN (true lists without deleting), and GH_TOKEN for gh.
"""

import json
import os
import re
import subprocess
import sys

# The keys cpp-build gives its caches. What comes before the run or the hash is the name.
ROLLING = re.compile(r"^((?:ccache|rolling)-.+)@\d+-\d+$")
DEPENDENCIES = re.compile(r"^(cpp-build-.+)-[0-9a-f]{64}$")
PULL = re.compile(r"^refs/pull/(\d+)/merge$")


def gh_api(*args):
    """What gh api prints for args."""
    return subprocess.run(["gh", "api", *args], capture_output=True, text=True, check=True).stdout


def list_caches(repo, api=gh_api):
    """Every cache of the repository."""
    lines = api("--paginate", f"repos/{repo}/actions/caches?per_page=100", "--jq", ".actions_caches[] | tojson")
    return [json.loads(line) for line in lines.splitlines()]


def name_of(key):
    """The part of one of cpp-build's keys that stays the same from save to save, or None for another's."""
    match = ROLLING.match(key) or DEPENDENCIES.match(key)
    return match.group(1) if match else None


def superseded(caches):
    """The caches with a newer one of the same name, branch and version, which GitHub never restores across."""
    newest, old = {}, []
    for cache in sorted(caches, key=lambda cache: cache["created_at"], reverse=True):
        name = name_of(cache["key"])
        if name and newest.setdefault((name, cache["ref"], cache["version"]), cache) is not cache:
            old.append(cache)
    return old


def closed_pulls(caches, repo, api=gh_api):
    """The numbers of the closed pull requests that have caches."""
    numbers = {match.group(1) for cache in caches if (match := PULL.match(cache["ref"]))}
    return {number for number in numbers if api(f"repos/{repo}/pulls/{number}", "--jq", ".state").strip() == "closed"}


def unneeded(caches, closed):
    """The caches to delete: the superseded ones, and cpp-build's for closed pull requests."""
    old = {cache["id"] for cache in superseded(caches)}
    return [cache for cache in caches if cache["id"] in old or (
        name_of(cache["key"]) and (match := PULL.match(cache["ref"])) and match.group(1) in closed)]


def delete(cache, repo, api=gh_api):
    """Delete one cache; whether it was still there to delete."""
    try:
        api("--method", "DELETE", f"repos/{repo}/actions/caches/{cache['id']}")
    except subprocess.CalledProcessError as error:
        print(f"::warning::{cache['key']} was not deleted: {error.stderr.strip()}")
        return False
    return True


def main(env=None, api=gh_api):
    """List the unneeded caches, and delete them unless DRY_RUN is true."""
    env = os.environ if env is None else env
    repo, dry_run = env["REPO"], env.get("DRY_RUN") == "true"
    caches = list_caches(repo, api)
    freed = 0
    for cache in unneeded(caches, closed_pulls(caches, repo, api)):
        if dry_run or delete(cache, repo, api):
            freed += cache["size_in_bytes"]
            print(f"{'would delete' if dry_run else 'deleted'} {cache['size_in_bytes'] / 1e6:.0f} MB  "
                  f"{cache['ref']}  {cache['key']}")
    total = sum(cache["size_in_bytes"] for cache in caches)
    print(f"{freed / 1e9:.1f} GB of {total / 1e9:.1f} GB {'could be' if dry_run else 'was'} freed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
