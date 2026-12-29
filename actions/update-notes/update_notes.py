"""Write the description of a scheduled-update pull request.

Reads NOTES, the command's Markdown notes (empty means notes.md in RUNNER_TEMP, and a missing
file means none), TRIAL, the result of the job that tried the changes (empty or skipped when
there was none), WORKFLOW and RUN_URL from the environment. Sets the step output body.
"""

import os
import secrets
import sys

# GitHub refuses a description over 65536 characters; the rest of it needs far less than this leaves
MAX_NOTES = 60000


def read_notes(env):
    """The command's notes, cut at a line when too long for a description; "" when it left none."""
    path = env.get("NOTES") or os.path.join(env["RUNNER_TEMP"], "notes.md")
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as source:
        notes = source.read().strip()
    if len(notes) <= MAX_NOTES:
        return notes
    kept = notes[:MAX_NOTES].rpartition("\n")[0] or notes[:MAX_NOTES]
    return f"{kept}\n\nThe rest of the notes did not fit."


def describe_trial(result, run_url):
    """A sentence on how trying the changes went; "" when they were not tried."""
    if result in ("", "skipped"):
        return ""
    if result == "success":
        return f"The changes [passed their trial]({run_url})."
    return f"**The changes did not pass their trial.** [See what failed]({run_url}) before merging."


def describe_update(notes, trial, workflow):
    """The whole description: the trial first, so that a failed one is seen before the notes."""
    closing = (f"Opened by the {workflow} workflow, which force-pushes this branch on every run that finds "
               "changes, so this pull request always holds the latest ones. Merge it whenever, or leave it to "
               "pick up the next run's. GitHub holds its checks until you choose **Approve workflows to run**.")
    return "\n\n".join(part for part in (trial, notes, closing) if part)


def main(env=None):
    """Set the body output from the notes and the trial's result."""
    env = os.environ if env is None else env
    body = describe_update(read_notes(env), describe_trial(env.get("TRIAL", ""), env["RUN_URL"]), env["WORKFLOW"])
    # Random, so nothing in the notes can end the output early and set another one
    end = f"end-{secrets.token_hex(16)}"
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"body<<{end}\n{body}\n{end}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
