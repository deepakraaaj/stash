#!/usr/bin/env bash
# One-line installer, no git needed:
#   curl -fsSL https://raw.githubusercontent.com/deepakraaaj/stash/main/get.sh | bash
set -euo pipefail

# Wrapped in a function so a half-downloaded script never runs.
main() {
  local tmp
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "Downloading Stash..."
  curl -fsSL https://github.com/deepakraaaj/stash/archive/refs/heads/main.tar.gz | tar -xz -C "$tmp"
  bash "$tmp/stash-main/install.sh"
}
main
