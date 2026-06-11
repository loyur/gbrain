#!/bin/bash
set -euo pipefail

WORKSPACE="${WORKSPACE:-/Users/loyuruan/.hermes}"
TOOL_HOME="${UNDERSTAND_ANYTHING_HOME:-$HOME/.understand-anything}"
CANDIDATE_DIR="$TOOL_HOME/candidate/repo"
ACTIVE_DIR="$TOOL_HOME/repo"
REPO_URL="https://github.com/Lum1104/Understand-Anything.git"
LOG_DIR="$WORKSPACE/logs/understand_anything"
LOG_FILE="$LOG_DIR/update_sunday.log"
TIMESTAMP="$(date '+%F %T %Z')"

mkdir -p "$LOG_DIR" "$TOOL_HOME"

{
  echo "==== understand-anything update: $TIMESTAMP ===="
  echo "workspace=$WORKSPACE"
  echo "tool_home=$TOOL_HOME"

  if [ ! -e "$CANDIDATE_DIR" ]; then
    echo "repo=missing; cloning $REPO_URL"
    git clone "$REPO_URL" "$CANDIDATE_DIR"
  elif [ ! -d "$CANDIDATE_DIR/.git" ]; then
    echo "ERROR: $CANDIDATE_DIR exists but is not a git checkout"
    exit 2
  else
    echo "candidate=present"
    echo "candidate_before=$(git -C "$CANDIDATE_DIR" rev-parse --short HEAD)"
    git -C "$CANDIDATE_DIR" fetch --prune origin main
    git -C "$CANDIDATE_DIR" merge --ff-only origin/main
  fi

  SKILLS_SRC="$CANDIDATE_DIR/understand-anything-plugin/skills"
  PLUGIN_SRC="$CANDIDATE_DIR/understand-anything-plugin"
  if [ ! -d "$SKILLS_SRC" ] || [ ! -d "$PLUGIN_SRC" ]; then
    echo "ERROR: expected plugin paths are missing after update"
    exit 3
  fi

  candidate_head="$(git -C "$CANDIDATE_DIR" rev-parse HEAD)"
  echo "candidate_after=${candidate_head:0:8}"
  echo "candidate_branch=$(git -C "$CANDIDATE_DIR" branch --show-current)"
  echo "candidate_status=$(git -C "$CANDIDATE_DIR" status --short | wc -l | tr -d ' ') changed files in candidate repo"
  if [ -d "$ACTIVE_DIR/.git" ]; then
    active_head="$(git -C "$ACTIVE_DIR" rev-parse HEAD)"
    echo "active=${active_head:0:8}"
    if [ "$active_head" = "$candidate_head" ]; then
      echo "activation=not_needed"
    else
      echo "activation=pending_manual_review"
    fi
  else
    echo "active=missing"
    echo "activation=pending_manual_install"
  fi
  echo "note=cron updates candidate checkout only; it does not modify runtime symlinks"
  echo "HERMES_CRON_OK understand-anything-candidate-update"
  echo
} >> "$LOG_FILE" 2>&1

tail -n 80 "$LOG_FILE"
