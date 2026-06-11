#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$REPO_ROOT"

mkdir -p "$REPO_ROOT/.githooks"
if [ ! -x "$REPO_ROOT/.githooks/pre-commit" ]; then
  chmod +x "$REPO_ROOT/.githooks/pre-commit"
fi

git config core.hooksPath .githooks

echo "已启用 Hermes home 级 pre-commit 检查：python3 scripts/check_hermes_layout.py --strict"
