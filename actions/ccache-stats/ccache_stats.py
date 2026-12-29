"""Print ccache's statistics since they were last zeroed, and warn when it ran cleanups.

A cleanup evicts the oldest entries to stay under CCACHE_MAXSIZE, so a build that triggers
them saves a cache holding only its tail, and the next run misses on everything before it.

Sets the output changed to false when nearly every compile hit: the cache is then as good as the
one it was restored from, and saving it again would only use up the repository's cache limit.
"""

import os
import subprocess
import sys

HITS = ("direct_cache_hit", "preprocessed_cache_hit")


def counts(print_stats):
    """The counters in ccache --print-stats output, by name."""
    return {name: int(value) for name, _, value in (line.partition("\t") for line in print_stats.splitlines())}


def changed(stats):
    """Whether at least 1% of the compiles missed: a file or two, such as a version stamp, always does."""
    misses = stats.get("cache_miss", 0)
    return misses > 0 and misses * 100 >= misses + sum(stats.get(name, 0) for name in HITS)


def main():
    """Show the statistics, warn if ccache ran any cleanups, and set changed."""
    subprocess.run(["ccache", "--show-stats", "--verbose"], check=True)
    stats = counts(subprocess.run(["ccache", "--print-stats"], capture_output=True, text=True, check=True).stdout)
    if count := stats.get("cleanups_performed"):
        size = os.environ.get("CCACHE_MAXSIZE") or "ccache's default"
        print(f"::warning title=ccache is too small::ccache ran out of room and cleaned up {count} times "
              f"during this build, so the next run recompiles what it evicted. Raise ccache-max-size "
              f"(now {size}).")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"changed={'true' if changed(stats) else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
