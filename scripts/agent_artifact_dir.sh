#!/usr/bin/env bash
# agent_artifact_dir.sh — Creates a per-task artifact directory with collision-safe names
#
# Usage: scripts/agent_artifact_dir.sh <agentId> <task-slug>
#
# Creates directory under: reports/agent_artifacts/YYYY-MM-DD/<agentId>-<task-slug>-<random>/
# Uses mktemp for the final component to avoid collisions.
# Writes a manifest.json with metadata.
#
# Supports HERMES_WORKSPACE env var (defaults to hardcoded path as fallback).

set -euo pipefail

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  cat <<'USAGE'
Usage: scripts/agent_artifact_dir.sh <agentId> <task-slug>

Creates and prints a per-task artifact directory under:
  reports/agent_artifacts/YYYY-MM-DD/<agentId>-<task-slug>-<random>/

Writes manifest.json with metadata (agent_id, task_slug, created_at).
Supports HERMES_WORKSPACE environment variable.
USAGE
  exit 0
fi

agent_id="${1:-agent}"
task_slug="${2:-task}"

sanitize() {
  printf '%s' "$1" \
    | LC_ALL=C tr -cs 'A-Za-z0-9_.-' '-' \
    | sed -E 's/^-+//; s/-+$//; s/-{2,}/-/g'
}

safe_agent="$(sanitize "$agent_id")"
safe_slug="$(sanitize "$task_slug")"

if [[ -z "$safe_agent" ]]; then
  safe_agent="agent"
fi
if [[ -z "$safe_slug" ]]; then
  safe_slug="task"
fi

# Determine workspace root: env var first, then hardcoded fallback
if [[ -n "${HERMES_WORKSPACE:-}" ]]; then
  root="${HERMES_WORKSPACE}/reports/agent_artifacts"
else
  root="/Users/loyuruan/.hermes/reports/agent_artifacts"
fi

datedir="$root/$(date +%F)"

# Use mktemp for collision-safe directory creation
dir="$(mktemp -d "$datedir/${safe_agent}-${safe_slug}-XXXXXXXXX" 2>/dev/null || true)"
if [[ -z "$dir" ]]; then
  # Fallback if mktemp fails: use timestamp
  dir="$datedir/${safe_agent}-${safe_slug}-$(date +%H%M%S)-$$"
  mkdir -p "$dir"
fi

# Write manifest.json
cat > "$dir/manifest.json" <<EOJSON
{
  "agent_id": "$(printf '%s' "$safe_agent" | sed 's/"/\\"/g')",
  "task_slug": "$(printf '%s' "$safe_slug" | sed 's/"/\\"/g')",
  "created_at": "$(date -Iseconds)",
  "workspace": "$(printf '%s' "$root" | sed 's/"/\\"/g')"
}
EOJSON

printf '%s\n' "$dir"
