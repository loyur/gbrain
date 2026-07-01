#!/usr/bin/env bash
# skill_regression_wrapper.sh — no_agent wrapper for skill-regression-gate-daily cron
# Runs the regression script and outputs structured output only on failure.
set -euo pipefail

cd "$(dirname "$0")/../../.."  # scripts/cron/no_agent/ → ~/.hermes/

output=$(LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONIOENCODING=utf-8:replace \
  python3 scripts/skill_regression_gate.py --write-report --json 2>&1)
exit_code=$?

if [ "$exit_code" -eq 0 ]; then
  # Success: silent — no output to stdout, all diagnostics to stderr
  echo "$output" >&2
  exit 0
else
  # Failure: output error summary to stdout for cron delivery
  echo "[skill-regression-gate-daily] FAILED (exit code $exit_code)"
  echo "$output" | tail -20
  exit 0
fi
