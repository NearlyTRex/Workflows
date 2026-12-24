#!/usr/bin/env bash
# Install the packages in APT on Linux, or in BREW on macOS, by RUNNER_OS. In bash, since a
# container may have no Python until this installs it.
set -euo pipefail

case "$RUNNER_OS" in
  Linux) read -ra packages <<< "${APT:-}" ;;
  macOS) read -ra packages <<< "${BREW:-}" ;;
  *) packages=() ;;
esac
if [ "${#packages[@]}" -eq 0 ]; then
  exit 0
fi

if [ "$RUNNER_OS" = macOS ]; then
  brew install "${packages[@]}"
  exit 0
fi

# A container job usually runs as root, without sudo.
sudo=(sudo)
if [ "$(id -u)" = 0 ]; then
  sudo=()
fi
"${sudo[@]}" apt-get update
"${sudo[@]}" apt-get install -y --no-install-recommends "${packages[@]}"
