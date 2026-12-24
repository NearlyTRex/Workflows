"""Apply a patch from diff-paths, commit it as github-actions[bot], and push it.

Reads PATCH, MESSAGE and BRANCH from the environment; an empty PATCH means changes.patch in
RUNNER_TEMP. {date} in MESSAGE becomes today's UTC date. FORCE=true force-pushes, replacing
whatever BRANCH held, as for a branch a pull request is opened from. Needs a checkout to commit
on, with push credentials. Sets the step output message, with the date filled in.
"""

import datetime
import importlib.util
import os
import sys
from pathlib import Path


def load_diff_paths():
    """The diff-paths action's script, which wrote the patch and knows where."""
    path = Path(__file__).resolve().parent.parent / "diff-paths" / "diff_paths.py"
    spec = importlib.util.spec_from_file_location("diff_paths", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


diff_paths = load_diff_paths()
git, patch_path = diff_paths.git, diff_paths.patch_path

BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def main(env=None, today=None):
    """Apply the patch, commit it with MESSAGE dated today, and push it to BRANCH."""
    env = os.environ if env is None else env
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    branch = env["BRANCH"]
    message = env["MESSAGE"].replace("{date}", today.isoformat())
    git("apply", "--index", patch_path(env))
    git("-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}", "commit", "--quiet", "-m", message)
    force = ["--force"] if env.get("FORCE") == "true" else []
    git("push", *force, "origin", f"HEAD:{branch}")
    commit = git("rev-parse", "--short", "HEAD", capture_output=True, text=True).stdout.strip()
    summary = f"Pushed {commit} to {branch}: {message}\n"
    print(summary, end="")
    if step_summary := env.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as out:
            out.write(summary)
    if output := env.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as out:
            out.write(f"message={message}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
