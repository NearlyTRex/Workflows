#!/bin/sh
# Runs gitleaks over the git history, or only over a range of it.
#
#   entrypoint.sh                  # the whole history
#   entrypoint.sh BASE..HEAD       # only the commits in that range
#
# findings.tmpl prints where each finding is and nothing from the line itself.
# --verbose would print the text around a redacted secret, which can hold another
# secret, in a log that anyone can read in a public repo.
set -eu

range=${1:-}
set -- --redact --no-banner --exit-code 1 \
    --report-format template --report-template /findings.tmpl --report-path -
if [ -n "$range" ]; then
    set -- "$@" --log-opts="$range"
fi
# One stream, so the summary can't land in the middle of a finding
exec gitleaks git "$@" . 2>&1
