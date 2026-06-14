#!/usr/bin/env bash
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
SOURCE_AUTH="${OPENCODE_AUTH_SOURCE:-$HOME/.local/share/opencode/auth.json}"
TARGET_AUTH="${QINGLONG_OPENCODE_AUTH_TARGET:-$HERMES_HOME/profiles/qinglong/home/.local/share/opencode/auth.json}"

if [[ ! -f "$SOURCE_AUTH" ]]; then
  echo "missing source OpenCode auth: $SOURCE_AUTH" >&2
  exit 1
fi

target_dir="$(dirname "$TARGET_AUTH")"
mkdir -p "$target_dir"

if [[ -L "$TARGET_AUTH" ]]; then
  current_target="$(readlink "$TARGET_AUTH")"
  if [[ "$current_target" == "$SOURCE_AUTH" ]]; then
    echo "ok: $TARGET_AUTH -> $SOURCE_AUTH"
    exit 0
  fi
  echo "refusing to replace existing symlink: $TARGET_AUTH -> $current_target" >&2
  exit 1
fi

if [[ -e "$TARGET_AUTH" ]]; then
  echo "refusing to replace existing file: $TARGET_AUTH" >&2
  exit 1
fi

ln -s "$SOURCE_AUTH" "$TARGET_AUTH"
echo "linked: $TARGET_AUTH -> $SOURCE_AUTH"
