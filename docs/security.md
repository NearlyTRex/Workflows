# Security

| Workflow | Inputs (defaults) | Caller grants |
|---|---|---|
| `security.yml` | `runs-on` (ubuntu-latest), `zizmor` (true), `gitleaks` (true), `pip-audit-files`, `tracked-files` (true), `tracked-files-patterns` | `contents: read` |
| `codeql.yml` | `runs-on` (ubuntu-latest), `languages` (["actions"]), `build-mode` (none), `build-command` | `actions: read`, `contents: read`, `security-events: write` |
| `dependency-review.yml` | `runs-on` (ubuntu-latest), `fail-on-severity` (moderate) | `contents: read` |
| `container-scan.yml` | `runs-on` (ubuntu-latest), `dockerfile` (Dockerfile), `context` (.), `severity` (HIGH,CRITICAL), `config-scan` (false) | `contents: read` |

## `security`

- **zizmor:** audits the workflows and requires every third-party action to be pinned to a
  commit hash.
- **gitleaks:** on pull requests and pushes, scans only the new commits, since everything before
  them was scanned when it landed. Scheduled and manual runs scan the whole history, so a
  secret that was committed and later deleted is still caught, as is anything a newer rule
  recognises. A push it can't place, such as a new branch or a force push, also gets the full
  scan. The log gives each finding's file, line, commit and fingerprint, and nothing from the
  line itself. It reads `.gitleaks.toml` for allowlists, and `.gitleaksignore` for the
  fingerprints of single findings to accept.
- **pip-audit:** checks the listed hash-locked files, and says which version fixes each
  vulnerability. One that has no fix yet, and that the code can't reach, can be accepted in
  `.pip-audit-ignore` at the root of the repo, one to a line with the last day to accept it, at most
  90 days ahead, and the reason, such as
  `CVE-2026-1234 exp:2027-03-01  # only affects the TIFF reader, which nothing here calls`. The
  check fails again after that day, once a fixed version is out, and when no file has the
  vulnerability any more. `gate-guard` reports each line added, and each date moved.
- **tracked-files:** fails if git tracks a file that could hold a credential: `.env` files,
  private keys and certificates. It complements gitleaks, which reads contents and so can miss a
  binary file such as a database an app keeps a token in. `tracked-files-patterns` adds patterns
  (with a `/` they match the path, otherwise the file name); `!pattern` makes an exception, and
  `*.example`, `*.sample` and `*.template` files are always allowed.

## `container-scan`

`container-scan` builds the image and fails on HIGH or CRITICAL vulnerabilities that have a fix
available.

- **`config-scan`:** also fails on misconfigurations in the Dockerfile's directory, such as a
  container that runs as root. A deliberate exception goes in the repo's `.trivyignore`, with a
  comment saying why. Off by default so existing callers don't go red on a library bump;
  `init_repo.py` turns it on for new repos.
