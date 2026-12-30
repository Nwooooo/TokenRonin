#!/usr/bin/env bash
# TokenRonin installer (macOS / Linux)
set -euo pipefail
target="$HOME/.claude/skills/token-ronin"
if [ -e "$target" ]; then
  echo "Target already exists: $target"
  echo "Back it up or remove it first; installer will not overwrite."
  exit 1
fi
mkdir -p "$(dirname "$target")"
cp -R "$(cd "$(dirname "$0")" && pwd)" "$target"
echo "Installed to $target"
