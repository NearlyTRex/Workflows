# Automation

| Workflow | Inputs (defaults) | Caller grants |
|---|---|---|
| `scheduled-update.yml` | `runs-on` (ubuntu-latest), `command`, `paths`, `commit-message` (Update generated files: {date}), `pr-branch` (scheduled-update/BASE), `assignees`, `node-version`, `github-token` (false), `timeout-minutes` (60), `test-command`, `test-python-version`, `test-lock-file` (requirements-dev.txt), `test-timeout-minutes` (30). Outputs `changed`, `pr-url` | `contents: write`, `pull-requests: write` |
| `license-year.yml` | `runs-on` (ubuntu-latest), `path` (LICENSE), `assignees`. Outputs `pr-url` | `contents: write`, `pull-requests: write` |
| `pages.yml` | `runs-on` (ubuntu-latest), `build-command`, `path` (_site), `deploy` (true). Outputs `page-url` | `contents: read`, `pages: write`, `id-token: write` |

## `scheduled-update`

`scheduled-update` is for repos that publish generated data, such as an export refreshed daily. It
runs `command` and opens a pull request, as `github-actions[bot]`, with whatever it changed under
`paths`, into the branch the run started from. So it works on a branch that requires pull requests.
A run that changes nothing does nothing.

- **One pull request:** each run commits onto the base branch's tip and force-pushes
  `pr-branch`, so a single pull request always holds the latest changes; an open one gets the
  new title. Merge it whenever. `assignees` get it, so it shows up in their review queue.
- **Separate jobs:** `command` runs with read-only access in the `update-generate` action, which
  uploads what it changed as a patch. The last job runs none of the repo's code: its
  `update-pull-request` action commits the patch and opens the pull request, so a compromised
  dependency of the command never holds a token that can write.
- **Notes:** Markdown that `command` writes to the file named by `$NOTES_FILE` goes in the pull
  request's description, such as links to release notes.
- **Trial:** `test-command` runs in a read-only job of its own with the changes applied, before the
  pull request is opened. One that fails fails the run, but the pull request is still opened, with a
  warning at its top. `test-python-version` installs the project first, as `python-ci` does.
- **`github-token`:** gives `command` the job's read-only token as `GITHUB_TOKEN`, for one that
  makes GitHub API calls, whose limit without a token is low and shared.
- **Moved branch:** the changes are applied to the base branch's tip. If a push since the
  command started touched the same lines, the run fails and the next one starts from the new
  tip.
- **CI waits for you:** GitHub holds the checks of a pull request opened with the workflow token
  until you choose **Approve workflows to run** on it. Checks required on the base branch would
  need that before every merge. `test-command` checks the changes without that.
- **Repo setting:** "Allow GitHub Actions to create and approve pull requests", as for
  prepare-release (see [Repo settings](setup.md#repo-settings)).
- **`node-version`:** sets up Node.js with npm's download cache, which needs a
  `package-lock.json`.

```yaml
on:
  schedule:
    - cron: "0 0 * * *"
  workflow_dispatch:

jobs:
  update:
    uses: NearlyTRex/Workflows/.github/workflows/scheduled-update.yml@<sha> # vX
    permissions:
      contents: write
      pull-requests: write
    with:
      assignees: NearlyTRex
      node-version: "24"
      command: npm ci && node generate.js
      paths: data/
      test-command: npm test
```

## `license-year`

`license-year` opens a pull request that brings the copyright year(s) in the license file up to the
current year, using
[action-update-license-year](https://github.com/FantasticFiasco/action-update-license-year).
`assignees` get it to review and merge; it is never merged for you. A file that is already current
gets no pull request. It needs the same "create pull requests" setting as prepare-release (see [Repo
settings](setup.md#repo-settings)). Call it yearly:

```yaml
on:
  schedule:
    - cron: "0 3 1 1 *" # 03:00 on January 1
  workflow_dispatch:

jobs:
  license-year:
    uses: NearlyTRex/Workflows/.github/workflows/license-year.yml@<sha> # vX
    permissions:
      contents: write
      pull-requests: write
    with:
      path: LICENSE.md
      assignees: NearlyTRex
```

## `pages`

`pages` publishes a static site with GitHub Pages. It runs `build-command`, which writes the site
into `path`, and deploys what is there. A site committed as is needs no `build-command`: point
`path` at it.

- **Checked first:** the `check-site` action fails the run when `path` is missing, has no
  `index.html`, or is past Pages' 1 GB limit, before anything is uploaded. A site without an
  index would deploy and then answer 404 at its root.
- **Two jobs:** the build runs the repo's code with a read-only token. The deploy job, which
  alone holds `pages: write` and the OIDC token Pages needs, runs none of it.
- **Pull requests:** call it with `deploy: false` to check that the site still builds. The caller
  must still grant the deploy job's permissions, since GitHub checks them before any job runs.
- **One deploy at a time:** give the caller a `concurrency` group with `cancel-in-progress: false`,
  so a newer deploy waits rather than cutting one off.
- **Repo setting:** Settings → Pages → Source: "GitHub Actions", or
  `gh api -X POST repos/OWNER/REPO/pages -f build_type=workflow`. The `github-pages` environment
  it deploys to is made with it.

```yaml
on:
  push:
    branches: [main]
    paths: ["Published/**", "scripts/build_site.py"]
  workflow_dispatch:

permissions: {}

concurrency:
  group: pages
  cancel-in-progress: false

jobs:
  pages:
    uses: NearlyTRex/Workflows/.github/workflows/pages.yml@<sha> # vX
    permissions:
      contents: read
      pages: write
      id-token: write
    with:
      build-command: python3 scripts/build_site.py Published _site
```
