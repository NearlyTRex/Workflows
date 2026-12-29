# Development

## How it fits together

Reusable workflows call the composite actions in [`actions/`](../actions) with `$/actions/...`.
`$/` resolves to this repo at the commit the caller pinned
([GitHub changelog](https://github.blog/changelog/2026-07-30-reference-same-repository-actions-with-self-repository-syntax/)),
so one pin fixes the whole chain. The actions are:

| Action | Purpose |
|---|---|
| `setup-tools` | zizmor, pip-audit, ruff, shellcheck, rumdl and yamllint from [`requirements.txt`](../actions/setup-tools/requirements.txt), installed with hashes into a private venv |
| `coverage` | Runs the tests under hash-locked coverage.py and enforces the threshold |
| `shell-coverage` | Turns pytest-testrex's shell coverage and sandbox on for the job's later pytest runs |
| `js-coverage` | Turns pytest-testrex's JavaScript coverage on for the job's later pytest runs, and fails unless node and eslint are there to run |
| `version` | Reads or bumps the version; [`version.py`](../actions/version/version.py) runs locally too |
| `zizmor` | zizmor with [this config](../actions/zizmor/zizmor.yml) |
| `gitleaks`, `trivy`, `trivy-config`, `actionlint` | Container actions. Their `Dockerfile` pins the image by digest |
| `scan-range` | Works out which commits a secret scan covers: a pull request's, a push's, or the whole history |
| `publish-release` | Tags and publishes a release all or nothing, or prints what it would do (`dry-run`) |
| `nightly-release` | Checks whether the nightly prerelease is out of date, and replaces it once the new builds are uploaded, for `nightly-check` and `nightly-release` |
| `tag-exists` | Whether a tag exists on GitHub, for `release-check` and `release` |
| `release-pr` | Commits the bumped version on `release/<tag>` and opens or updates its pull request |
| `changed-paths` | Says whether a pull request or a push changed anything under some paths, for `changed-paths` and `python-ci`'s `integration-paths` |
| `diff-paths` | Stages the changes under some paths and writes them as a patch, for `update-generate` |
| `commit-patch` | Applies a `diff-paths` patch, commits it as `github-actions[bot]` and pushes it, by force for a pull request's branch |
| `open-pr` | Opens a pull request, or updates the one already open from the branch, for `release-pr` and `update-pull-request` |
| `update-generate` | Runs a command and uploads what it changed under some paths, with its notes, for `scheduled-update` |
| `update-trial` | Applies what `update-generate` uploaded and runs a command to try it, for `scheduled-update` |
| `update-pull-request` | Commits what `update-generate` uploaded and opens or updates its pull request, for `scheduled-update` |
| `update-notes` | Writes a pull request's description from the command's notes and how the trial went, for `update-pull-request` |
| `wait-for-url` | Waits for a URL to answer below 400, by the clock, for `compose-test` |
| `shellcheck` | Finds tracked shell scripts by extension and shebang, and shellchecks them |
| `llvm` | An LLVM release from apt.llvm.org beside the runner's clang, or from LLVM's Windows archive first on `PATH`, for `cpp-build`'s `llvm-version` |
| `openorbis` | A pinned OpenOrbis PS4 Toolchain release, its LLVM and its CMake toolchain and helpers, for `cpp-build`'s `openorbis-version` |
| `android` | The runner's NDK set up for one ABI and API level, or another NDK installed, with a CMake toolchain file, for `cpp-build`'s `android-abi` |
| `apple` | A macOS runner's Xcode, and the oldest macOS or iOS its builds run on, with a CMake toolchain file for iOS, for `cpp-build`'s `xcode-version`, `macos-deployment-target` and `ios-sdk` |
| `msvc` | A Visual Studio Developer Command Prompt's environment for every later step, for `cpp-build`'s `msvc` and `msvc-uwp` |
| `build-image` | Looks up the pinned image `cpp-build`'s `devkitpro`, `linux-image` or `classic-mac` names, and fails on an unknown name or two images |
| `build-target` | Fails when `cpp-build`'s inputs name a target the runner can't build for |
| `install-packages` | Packages from apt on Linux, with or without sudo, or Homebrew on macOS |
| `inno-setup` | Installs Inno Setup and compiles an installer script, for `inno-setup` |
| `python-install` | Installs a Python project and its test requirements, from the lock when there is one, for `python-ci` and `update-trial` |
| `ruff`, `yamllint` | Each by the repo's own config, or by a default without one, for `python-ci` and `lint` |
| `pip-audit` | Audits each hash-locked requirements file by itself, for `security` |
| `check-inline-scripts` | Fails on a branch or loop in a `run:` step, for `lint`'s `inline-scripts` |
| `cmake` | A CMake release from Kitware, checked against the release's SHA-256 list, first on `PATH`, for `cpp-build`'s `cmake-version` |
| `os-floor` | Fails when a binary, or one inside an archive, needs a newer glibc, macOS, iOS, Android or Windows than its floor, for `cpp-build`'s `os-floors` |
| `checks-passed` | Fails unless every other job of the workflow passed and is in its `needs`, for `checks-passed` |
| `gate-guard` | Fails when a change loosens a quality gate; [`gate_guard.py`](../actions/gate-guard/gate_guard.py) runs locally too |
| `check-runner-labels` | Fails on a `-latest` runner label in the repo's workflows, for `lint`'s `pinned-runners` |
| `build-env` | Parallel jobs, ccache, and `ci-phase`, `ci-clang-tidy`, `ci-cppcheck`, `ci-headers`, `ci-sanitize`, `ci-cpp-coverage`, `ci-mutation`, `ci-msix` and `ci-apk` on `PATH` for `cpp-build` |
| `mutation` | Breaks a pull request's changed lines and fails when the tests don't notice, for `python-ci`'s `mutation-source` |
| `ccache-stats` | Prints ccache's statistics, warns when `ccache-max-size` was too small, and tells `cpp-build` whether the cache is worth saving |
| `dependency-package` | Restores, packs and publishes built dependencies as a GitHub package, for `cpp-build`'s `dependency-package` and `publish-dependencies` |
| `prune-caches` | Deletes `cpp-build`'s superseded caches and those of closed pull requests, for `prune-caches` |
| `windows-test` | Runs a folder of test programs on Windows under full page heap, and a failing one again under cdb, for `windows-test` |
| `check-json`, `check-toml` | Parse every tracked JSON or TOML file |
| `psscriptanalyzer` | PSScriptAnalyzer over tracked PowerShell, errors only unless the repo has settings |
| `clang-format` | Checks C and C++ formatting when the repo has a `.clang-format`, with its own hash-locked clang-format |
| `check-tracked-files` | Fails when a file that could hold a credential is tracked |
| `check-site` | Fails when a built Pages site is missing, has no `index.html`, or is past Pages' 1 GB limit, for `pages` |
| `check-markdown-fences` | Fails on Markdown code fences that don't close, which hide text from the lint rules |
| `python-build` | Builds the sdist and wheel without isolation, from the repo's hash-locked build backend, for `python-build` |
| `pypi-publish` | Exchanges the job's OIDC token at PyPI and uploads the `python-build` artifact with hash-locked twine; a step in the caller's own job, never a reusable workflow |

Every third-party action, tool and image is pinned by hash or digest. Dependabot updates
nearly all of them weekly, 7 days behind upstream, and `self-tool-versions.yml` the rest.

## Working on this repo

```bash
python3 -m venv .venv && .venv/bin/pip install --require-hashes --no-deps -r requirements-dev.txt
.venv/bin/pip install --require-hashes --no-deps -r actions/coverage/requirements.txt
.venv/bin/python -m coverage run -m pytest -q && .venv/bin/python -m coverage report --fail-under=100
```

This repo holds itself to the same 100% gate.

The tests mirror the repository: `actions/<name>/<script>.py` is tested in
`tests/<suite>/actions/<name>/test_<script>.py`, and `scripts/` likewise. A test that runs a program
outside the process, `git` included, is in `tests/integration` and declares it with
`pytest.mark.requires_binary`; the rest are in `tests/unit`. Scripts are loaded with
`script_helpers.load_script`, and scratch repositories come from `git_helpers`.
[pytest-testrex](https://github.com/NearlyTRex/TestRex)'s meta suite, `tests/unit/meta`, holds every
test to that layout and to its quality rules, and the code to the documentation and coding
standards in `pyproject.toml`'s `[tool.testrex]`, with no baseline: every finding fails.

`self-ci.yml` and `self-security.yml` run this repo's checks through its own reusable workflows. The
fixtures in `tests/fixtures` go through `python-ci`, `cpp-build` (the PS4 fixture with
`openorbis-version`, packaged and validated, the Switch fixture with `devkitpro`, made into an NRO,
the classic Mac fixture with `classic-mac`, for each of its targets, the Android fixture with
`android-abi`, packaged by `ci-apk`, the iOS fixture with `ios-sdk`, in the macOS job to need one
Mac runner rather than two, and the UWP fixture with `msvc-uwp`, packaged by `ci-msix`),
`compose-test`, `inno-setup` and `container-scan`, and `release.yml` and `nightly-release.yml` run
as dry runs over the C++ fixture's builds, so a change here is tested by the same workflows callers
use, release included.
The C++ fixture's builds are also attested for real, except on pull requests from forks, which can't
sign. The library releases itself from `VERSION` through `self-prepare-release.yml` and
`self-release.yml`, which runs all of `self-ci.yml` before it publishes: every repo pinned here is
offered the release. Only the macOS job may go without a runner, in CI and in a release; if it did,
use **Re-run failed jobs** to test macOS once GitHub has one.

### Canary runs before a release

The fixtures are small; a real repo's size (a long history to scan, thousands of files to
compile) is where some problems show. Before merging a release PR, run real repos against the
unreleased commit:

```bash
python3 scripts/canary.py dev/some-change SomeRepo OtherRepo   # names next to this repo, or paths
python3 scripts/canary.py --cleanup SomeRepo OtherRepo          # afterwards
```

For each repo it pushes a `workflows-canary/<sha>` branch off the default branch with every
library pin moved to that commit, and opens a draft PR, so CI and Security run as they would on a
real change. When `security.yml` can be run by hand it starts that too, which scans the whole
history like the weekly run. It then waits for every run and lists how each ended, failing if any
did. It uses your `gh` login and never touches the repos' checkouts: the branch is made in a
temporary worktree. The commit must be pushed first, and release workflows don't run, since they
only run on the default branch.

Logic lives in scripts under `actions/`, called from the workflows, rather than inline in YAML,
so it has tests: Python under the 100% gate, and `analyze.ps1` through pytest. The PowerShell
tests are skipped on a machine without `pwsh`, but always run in CI.

`actions/shared` holds modules the actions' scripts load, and is no action itself. `download.py` is
how the CMake, LLVM, OpenOrbis and ccache installers download: it tries again, up to three times,
after a server error, a timeout or a dropped connection, and raises anything else at once.

A script is Python unless it must run where Python may not be, such as inside a tool's container.
The shell coverage and sandbox plugins, and their corpus and shfmt cross-check, live in
[TestRex](https://github.com/NearlyTRex/TestRex).

Dependabot can't track ccache's Windows build, Inno Setup from Chocolatey, the OpenOrbis SDK or the
images behind `cpp-build`'s `devkitpro`, `linux-image` and `classic-mac`, so they are all pinned in
`actions/shared/tool-versions.json`. `self-tool-versions.yml` runs
[`update_tool_versions.py`](../scripts/update_tool_versions.py) every week, which moves each to its
newest release at least 7 days old and opens a pull request. Choose **Approve workflows to run** on
it before merging: Self CI builds with each of the tools. The pins are not in the workflow files
because GitHub doesn't let a workflow's token push changes to those.

actionlint doesn't understand `$/` yet, so the `actionlint` action leaves those uses out; zizmor
does understand it.
