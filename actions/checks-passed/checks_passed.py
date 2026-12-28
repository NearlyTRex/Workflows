"""Fail unless every other job of the calling workflow passed.

A ruleset requires this one check instead of a list of jobs that goes stale. It also fails
when the workflow has a job this one doesn't wait for, since that job could fail unnoticed,
and when it isn't told to run `if: always()`: GitHub skips it when a job it needs fails, and
counts a skipped check as passed.

Reads NEEDS, the caller's toJSON(needs), and WORKFLOW_FILE, or without one WORKFLOW_REF
(github.workflow_ref), which names the workflow file, from the environment. A job skipped by
its own condition is fine: when it was skipped because a job before it failed, that job is
in NEEDS too.

OPTIONAL names jobs, separated by spaces, that may go without a runner: "abandoned" is then a
warning. Any other result still counts, so an optional job that ran and failed fails this.
"""

import json
import os
import re
import sys
from pathlib import Path

JOB = re.compile(r"^( +)([\w-]+):\s*(?:#.*)?$")
CALLS_THIS = re.compile(r"uses:.*\bchecks-passed\b")
PASSING = ("success", "skipped")

# What to add to a result that doesn't explain itself
MEANING = {"abandoned": " (GitHub found no runner for it, so nothing ran: use Re-run failed jobs)"}


def workflow_jobs(text):
    """{job id: the lines of its block} for a workflow file, without needing a YAML parser."""
    jobs, block, indent, inside = {}, [], None, False
    for line in text.splitlines():
        if re.match(r"[^\s#]", line):
            inside = line.startswith("jobs:")
            continue
        match = JOB.match(line) if inside else None
        if match and indent in (None, match.group(1)):
            indent = match.group(1)
            block = jobs[match.group(2)] = []
        elif inside:
            block.append(line)
    return {job: "\n".join(lines) for job, lines in jobs.items()}


def workflow_path(workflow_file, workflow_ref):
    """The workflow file: the one named, under .github/workflows, else the one in the ref."""
    if workflow_file:
        return Path(".github/workflows") / workflow_file
    return Path(workflow_ref.split("@")[0].split("/", 2)[-1])


def without_runner(needs, optional):
    """The optional jobs GitHub found no runner for."""
    return [job for job, need in needs.items() if job in optional and need["result"] == "abandoned"]


def problems(needs, jobs, optional=()):
    """What keeps the workflow from having passed, one line each."""
    excused = without_runner(needs, optional)
    found = [f"{job}: {need['result']}{MEANING.get(need['result'], '')}" for job, need in needs.items()
             if need["result"] not in PASSING and job not in excused]
    found += [f"{job}: optional, but not in this job's needs; fix the name or remove it"
              for job in optional if job not in needs]
    own = {job for job, block in jobs.items() if CALLS_THIS.search(block)}
    found += [f"{job}: not in this job's needs, so it could fail unnoticed; add it"
              for job in jobs if job not in own and job not in needs]
    found += [f"{job}: needs `if: always()`; without it, it is skipped when a job fails, which counts as a pass"
              for job in sorted(own) if "always()" not in jobs[job]]
    return found


def main(env=None):
    """Annotate each problem; 1 if there are any."""
    env = os.environ if env is None else env
    needs = json.loads(env["NEEDS"])
    path = workflow_path(env.get("WORKFLOW_FILE", ""), env.get("WORKFLOW_REF", ""))
    optional = env.get("OPTIONAL", "").split()
    excused = without_runner(needs, optional)
    for job in excused:
        print(f"::warning file={path}::{job}: not checked{MEANING['abandoned']}")
    found = problems(needs, workflow_jobs(path.read_text(encoding="utf-8")), optional)
    for problem in found:
        print(f"::error file={path}::{problem}")
    if found:
        return 1
    if excused:
        print(f"{len(needs) - len(excused)} of {len(needs)} jobs of {path} passed; no runner for {', '.join(excused)}")
    else:
        print(f"All {len(needs)} jobs of {path} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
