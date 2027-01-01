# Releases

| Workflow | Inputs (defaults) | Caller grants |
|---|---|---|
| `prepare-release.yml` | `runs-on` (ubuntu-latest), `bump`, `version-file`, `tag-prefix` (v) | `contents: write`, `pull-requests: write` |
| `release-check.yml` | `runs-on` (ubuntu-latest), `version-file`, `tag-prefix` (v). Outputs `version`, `tag`, `pending` | `contents: read` |
| `release.yml` | `runs-on` (ubuntu-latest), `version-file`, `tag-prefix` (v), `title`, `draft` (false), `assets`, `checksums` (false), `notes-file`, `dry-run` (false) | `contents: write` |
| `nightly-check.yml` | `runs-on` (ubuntu-latest), `tag` (nightly), `dated` (false), `force` (false). Output `pending` | `contents: read` |
| `nightly-release.yml` | `runs-on` (ubuntu-latest), `tag` (nightly), `dated` (false), `title`, `assets`, `checksums` (false), `notes-file`, `dry-run` (false) | `contents: write` |
| `attest.yml` | `runs-on` (ubuntu-latest), `artifacts` | `id-token: write`, `attestations: write` |

The version file is the only place a version is written: `pyproject.toml`, `package.json`,
`CMakeLists.txt` (`project(... VERSION x.y.z)`), or a plain `VERSION` file.

1. **Actions → Prepare Release → Run workflow:** enter `patch`, `minor`, `major` or `x.y.z`. It
   bumps the version file on a `release/vX.Y.Z` branch and opens a PR.
2. **Merge the PR:** Release sees an untagged version, tags the merge commit and publishes a
   GitHub Release with generated notes.

Pushes that don't change the version do nothing.

`draft: true` publishes a draft to review before announcing. The tag is still created, so the next
push doesn't start a second draft.

Publishing is all or nothing. The tag is what marks a version released, so if creating the
release fails, for example on an asset upload, the partial release and the tag are removed again,
and re-running the workflow retries the whole release.

- **`notes-file`:** a Markdown file, such as install instructions, placed above the generated
  notes. `{version}`, `{tag}` and `{repository}` in it are filled in.
- **`checksums`:** also attaches `SHA256SUMS.txt` covering every asset.
- **Provenance:** run `attest.yml` over the same artifacts between the builds and the release. It
  signs a record, logged publicly with Sigstore, that each file was built by the repo's workflow
  from a given commit. Anyone can then check a downloaded asset with
  `gh attestation verify <file> --repo OWNER/REPO`. It needs a public repo, or GitHub
  Enterprise Cloud for a private one.
- **`dry-run`:** does everything except create the tag and the release, even for a version
  that is already tagged: it downloads the assets, renders the notes, writes the checksums and
  prints the `gh` commands it would run. For testing a release setup without releasing.

To attach build outputs, build them in an earlier job that uploads them as artifacts, and name them
with `assets`. `release-check` says whether a release is pending and at which version, so the build
only runs when there is something to publish, and is stamped with the version being released:

```yaml
jobs:
  check:
    uses: NearlyTRex/Workflows/.github/workflows/release-check.yml@<sha> # vX
    permissions:
      contents: read
    with:
      version-file: pyproject.toml

  installer:
    needs: check
    if: needs.check.outputs.pending == 'true'
    uses: NearlyTRex/Workflows/.github/workflows/inno-setup.yml@<sha> # vX
    permissions:
      contents: read
    with:
      script: packaging/app.iss
      version: ${{ needs.check.outputs.version }}
      artifact: installer

  attest:
    needs: installer
    uses: NearlyTRex/Workflows/.github/workflows/attest.yml@<sha> # vX
    permissions:
      id-token: write
      attestations: write
    with:
      artifacts: installer

  release:
    needs: attest
    uses: NearlyTRex/Workflows/.github/workflows/release.yml@<sha> # vX
    permissions:
      contents: write
    with:
      version-file: pyproject.toml
      assets: installer
      checksums: true
```

## Nightlies

`nightly-release` keeps one prerelease, tagged `nightly`, holding the newest builds, so changes can
be tried before the next version. `nightly-check` skips the builds when nothing has changed since:

```yaml
on:
  schedule:
    - cron: "23 4 * * *"
  workflow_dispatch:

permissions: {}

jobs:
  check:
    uses: NearlyTRex/Workflows/.github/workflows/nightly-check.yml@<sha> # vX
    permissions:
      contents: read

  build:
    needs: check
    if: needs.check.outputs.pending == 'true'
    uses: NearlyTRex/Workflows/.github/workflows/cpp-build.yml@<sha> # vX
    permissions:
      contents: read
    with:
      build-command: ./package.sh
      artifact: app-linux
      artifact-path: dist/*

  nightly:
    needs: build
    uses: NearlyTRex/Workflows/.github/workflows/nightly-release.yml@<sha> # vX
    permissions:
      contents: write
    with:
      assets: app-*
```

The last nightly stays up until every new file is uploaded, and a versioned release is never
replaced. Its notes give the commit and link what changed since the latest release.

- **Immutable releases:** pass `dated: true` to both workflows where they are turned on (Settings →
  General → Releases). GitHub never lets an immutable release's tag be used again, so one moving tag
  works once and then fails. Each nightly is then tagged with its date, such as `nightly-20260102`,
  and the ones before it are deleted once it is out.
- **Nothing to build:** leave `assets` out for a nightly of the source alone. GitHub attaches the
  source itself.
- **Python packages:** give `python-build.yml` `version-label: nightly`, so the package is
  `1.2.3+nightly.20260102` and not taken for the release.
- **Versions from `git describe`:** match only version tags, as in `git describe --match "v*"`, or
  builds after a nightly are named after its tag.
- **Watchers:** GitHub notifies people watching the repo's releases of each nightly.
- **Schedules:** GitHub can start them late, and disables them in a public repo after 60 days
  without activity.

## Pull requests opened by the workflows

GitHub doesn't start workflows by itself on a PR opened with the workflow token. Where checks are
required, start them with **Approve workflows to run** on the release PR.
