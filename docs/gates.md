# Gates

A check only holds if a pull request can't merge without it, and can't quietly weaken it. That
matters most when an agent writes the code: raising a baseline is often easier than fixing what it
counts.

| Workflow | Inputs (defaults) | Caller grants |
|---|---|---|
| `checks-passed.yml` | `runs-on` (ubuntu-latest), `needs`, `workflow-file` (the running one), `optional` | `contents: read` |
| `changed-paths.yml` | `runs-on` (ubuntu-latest), `paths`. Output `changed` | `contents: read` |
| `gate-guard.yml` | `runs-on` (ubuntu-latest), `label` (gate-change) | `contents: read` |

## `checks-passed`

`checks-passed` gives a workflow one check, which passes only when every other job did. A ruleset
that requires it needs no change when jobs are added or renamed:

```yaml
passed:
  name: CI Passed
  needs: [python, lint]
  if: always()
  uses: NearlyTRex/Workflows/.github/workflows/checks-passed.yml@<sha> # vX
  permissions:
    contents: read
  with:
    needs: ${{ toJSON(needs) }}
```

The check to require is the calling job's name and `Result`, here `CI Passed / Result`. Name the
job differently in each workflow, since a ruleset knows checks by that name alone.

- **Nothing is missed:** it reads the workflow file, and fails when a job isn't in its `needs`.
- **`if: always()`:** without it GitHub skips the job when another fails, and counts a skipped
  check as passed. It fails when the condition is missing.
- **Skipped jobs:** a job its own `if:` skipped counts as passed, such as a dependency review
  outside a pull request.
- **`workflow-file`:** names the file when the workflow is also called by another one, since the
  run then belongs to the caller.
- **`optional`:** jobs that may go without a runner, separated by spaces. GitHub gives up on a job
  after about 15 minutes when it is short of runners, as it often is of macOS ones; for these jobs
  that is a warning. One that ran and failed still fails the check. Don't name a matrix: its legs
  share one result, so a leg without a runner could hide another's failure.

`init_repo.py --settings` makes these checks required (see [Repo settings](setup.md#repo-settings)).

## `changed-paths`

`changed-paths` says whether a pull request or a push changed anything under `paths`, so a slow job
that reads only those can be skipped. A workflow's own `paths` filter can't do that: it skips every
job, `checks-passed` with them, and a required check that never runs blocks the pull request.

```yaml
changes:
  uses: NearlyTRex/Workflows/.github/workflows/changed-paths.yml@<sha> # vX
  permissions:
    contents: read
  with:
    paths: |
      engine/
      cmake/
      .github/workflows/ci.yml

engine:
  needs: changes
  if: needs.changes.outputs.changed == 'true'
  uses: NearlyTRex/Workflows/.github/workflows/cpp-build.yml@<sha> # vX
```

- **Everything the job reads:** name it all, the workflow's file included, or a change that breaks
  the job skips it. A path that matches no file fails.
- **Compared with:** the branch a pull request merges into, so every commit of it counts, or the
  commit before a push.
- **When in doubt, it runs:** other events, new branches and force pushes count as changed.
- **After a failure on the default branch:** a later push that leaves `paths` alone skips the job,
  and so passes. Look at the run that failed, not only the latest.

## `gate-guard`

`gate-guard` compares a pull request with its base branch, and fails when a gate was loosened
rather than met:

- **pytest-testrex:** a baseline or limit raised, a rule, source or suite dropped, a check turned
  off, types checked less strictly, an exception added, or a dependency the layers used to forbid.
- **Ruff and coverage:** a rule dropped or ignored, a file excluded, or a coverage floor lowered
  or removed, or `ci-cppcheck`, `ci-headers` or `ci-mutation` allowed more findings, in any
  script, workflow or config.
- **Dependencies:** a package added to `approved_dependencies`, or newly ignored by deptry.
- **Workflows:** a reusable workflow, action or `ci-` check no longer called, a check switched off,
  or a step allowed to fail.
- **Linter configs:** any change to one, such as `.clang-tidy`, and any addition to an ignore
  list, such as `.trivyignore` or `.pip-audit-ignore`. It can't tell whether a changed config is
  stricter, so a person looks at it.
- **Suppressions:** a new comment that silences a linter, type checker, scanner or coverage, or a
  new skipped or disabled test. Moving one is fine.
- **Tests:** fewer than before, unless the code they cover was deleted too.

Moving a pin, lowering a baseline and tightening a limit pass, as does a baseline for a rule the
same pull request turns on.

A pull request that means to loosen a gate gets the `gate-change` label. What was loosened is then
listed as warnings, and the check passes. Call it from a workflow of its own that also runs when
labels change:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, labeled, unlabeled]

jobs:
  guard:
    name: Gate Guard
    uses: NearlyTRex/Workflows/.github/workflows/gate-guard.yml@<sha> # vX
    permissions:
      contents: read
```

It runs before a push too, with Python alone, from the repo to check. It reads the files as they
are now, committed or not, new ones included:

```bash
python3 ~/Repositories/Workflows/actions/gate-guard/gate_guard.py --base origin/main
```

The label makes loosening a gate visible; it doesn't prevent it. An agent that uses its owner's `gh`
login can add the label, so give it a token that can't when that matters.

## Running the gates before a push

One command runs what a repo's pull requests are checked with, quickest first, and stops at the first
failure with what to fix:

```bash
python3 ~/Repositories/Workflows/scripts/gates.py              # in the repo to check
python3 ~/Repositories/Workflows/scripts/gates.py --list       # what it would run
python3 ~/Repositories/Workflows/scripts/gates.py --only Tests
```

```text
ok    Ruff (0.1s)
ok    Gate Guard (0.2s)
FAIL  Tests (41.3s)
Tests failed:
src/shop.py:52: return refund(order)
```

It reads the repo's `.github/workflows`, so there is no second list to keep up to date: the gates are
those `lint`, `security`, `gate-guard` and `python-ci` are called for, with the same inputs. Edits
and new files count, committed or not.

- **Tools.** The first run installs them, and the repo's locked test requirements, under
  `~/.cache/nearlytrex-workflows`, and later ones only when a lock changes. The scripts are those of
  this checkout, so keep it on the release the repo pins.

- **Skipped here.** `actionlint`, `gitleaks` and `pwsh` run when they are installed. A job that needs
  GitHub, such as CodeQL, is named at the end. `python-ci`'s `commands` and `integration-command`
  are never run, since they often install things or start services.

- **A build of its own.** A C++ repo, or any check GitHub runs in a job's own steps, is named in the
  repo's `pyproject.toml`, and runs after the tests:

  `[tool.workflows.gates]` then `"C++" = "./gates.sh"`

- **Loosening on purpose.** `--gate-change` does what the label does on a pull request.

### In an agent's hook

With `--hook` an agent can't say it is done while a gate fails: the failure is handed back to it. For
Claude Code, in the repo's `.claude/settings.json`:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 ~/Repositories/Workflows/scripts/gates.py --hook",
            "timeout": 900
          }
        ]
      }
    ]
  }
}
```

In a repo with `mutation-source`, `--skip Mutation` leaves the slowest gate to the pull request. Any
other agent that runs a command when it finishes can use it too: exit status 2 means a gate failed,
and standard error says why. Nothing runs on a branch without changes, or when nothing changed since
the last run. So an agent that can't fix a failure, and stops without changing anything, is let go
rather than sent around for ever; the pull request still fails.

## Mutation testing

Coverage says a line ran, not that a test would fail if it were wrong. `ci-mutation` checks that: it
breaks each line a change touched, one at a time, and fails when the tests still pass. It swaps
comparisons, `and` and `or`, and arithmetic, negates conditions, and drops returned values and
calls, in Python, C, C++, JavaScript and TypeScript:

```text
mutation: 37 caught, 1 missed, 2 didn't build, 0 not tried
  src/shop.py:41: no test fails when this is `if price >= limit:`
```

In [`python-ci`](python.md) it runs on pull requests:

```yaml
with:
  mutation-source: src
  mutation-test-command: python -m pytest -x -q tests/unit
```

In [`cpp-build`](cpp.md) it is a command, compared with the commit the pull request is merged onto:

```yaml
with:
  test-command: |
    ci-phase Mutation ci-mutation --base HEAD^1 --source src \
      --setup "cmake -S . -B build -G Ninja" --build "cmake --build build" \
      -- ctest --test-dir build --stop-on-failure
```

Before a push it needs only Python, on Linux or macOS, and compares with origin's main branch:

```bash
python3 ~/Repositories/Workflows/actions/build-env/ci_mutation.py --source src -- pytest -x -q
```

- **Your files are safe.** It works in a copy under the temporary directory. The copy has what git
  tracks and new files; `--link node_modules` shares an ignored path with it.
- **Time.** The tests run once for each broken line, so give it a fast command that stops at the
  first failure. It breaks at most `--limit` (40) lines and stops after `--minutes` (10), counting
  what it left out rather than failing. `-j` tests in several copies at once.
- **Unread files.** A file the tests don't notice losing altogether is reported once.
- **Changes nobody can see.** Mark a line whose change makes no difference with a comment,
  `no-mutate: why`, which `gate-guard` reports, or let some through with `--allowed`.
