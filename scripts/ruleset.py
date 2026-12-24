"""The ruleset that protects a repo's default branch, and the checks it can require.

A check is required only when one of the repo's own workflows offers it, by calling
checks-passed or gate-guard, since a required check that nothing reports blocks every pull
request. init_repo.py --settings applies it.
"""

import importlib.util
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "checks_passed", Path(__file__).resolve().parent.parent / "actions" / "checks-passed" / "checks_passed.py")
assert _spec and _spec.loader
checks_passed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks_passed)

RULESET_NAME = "Protect main"
RULESET_PURPOSE = "pull requests required for the default branch, which can't be force-pushed or deleted"
# The library's workflows made to be required, and the name of the job each runs
REQUIRABLE = {"checks-passed": "Result", "gate-guard": "Guard"}
# Those that open pull requests with the workflow token, on which GitHub runs no checks
UNCHECKED = ("scheduled-update", "license-year")
# GitHub Actions' app: a required check counts only when it reports it, not any other token
ACTIONS_APP = 15368


def workflow_texts(target):
    """The text of each workflow target has, by file name."""
    return {path.name: path.read_text() for path in sorted((target / ".github" / "workflows").glob("*.y*ml"))}


def called_workflows(text, library):
    """The names of the library workflows a workflow's text calls; the library itself calls them by $/."""
    return re.findall(rf"^\s+uses:\s*(?:{re.escape(library)}|\$)/\.github/workflows/([\w-]+)\.ya?ml\b",
                      text, re.MULTILINE)


def required_checks(target, library):
    """The checks target's workflows offer to be required, and the workflow files whose pull
    requests would never get them."""
    checks, unchecked = [], []
    for file, text in workflow_texts(target).items():
        for job, block in checks_passed.workflow_jobs(text).items():
            name = re.search(r"^    name:\s*(.+?)\s*$", block, re.MULTILINE)
            called = called_workflows(block, library)
            checks += [f"{name.group(1) if name else job} / {REQUIRABLE[use]}" for use in called if use in REQUIRABLE]
            unchecked += [file for use in called if use in UNCHECKED]
    return checks, unchecked


def status_checks_rule(checks):
    """The ruleset's rule that these checks pass, on the branch as it is, up to date or not."""
    return {"type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": False,
        "do_not_enforce_on_create": False,
        "required_status_checks": [{"context": check, "integration_id": ACTIONS_APP} for check in checks],
    }}


def branch_ruleset(checks=()):
    """The default branch's ruleset: every change by pull request, though one needs no
    approving review, since a sole maintainer can't approve their own, and only once checks pass; no force pushes,
    no deletion, and no one may bypass it. Release tags are untouched, so release.yml still tags."""
    return {
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0,
                "dismiss_stale_reviews_on_push": False,
                "required_reviewers": [],
                "require_code_owner_review": False,
                "require_last_push_approval": False,
                "required_review_thread_resolution": False,
                "allowed_merge_methods": ["merge", "squash", "rebase"],
            }},
            {"type": "non_fast_forward"},
            {"type": "deletion"},
            *([status_checks_rule(checks)] if checks else []),
        ],
        "bypass_actors": [],
    }


def checks_to_require(target, library):
    """The checks target's ruleset should require, printing which, or why there are none."""
    checks, unchecked = required_checks(target, library)
    if not checks:
        print("Requiring no checks: no workflow calls checks-passed or gate-guard")
    elif unchecked:
        print(f"Requiring no checks: GitHub runs none on the pull requests {', '.join(unchecked)} opens, "
              "so they could never merge")
        return []
    else:
        print(f"Requiring checks: {', '.join(checks)}")
    return checks
