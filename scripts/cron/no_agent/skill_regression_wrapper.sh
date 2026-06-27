#!/usr/bin/env bash
# skill_regression_wrapper.sh — no_agent wrapper for skill-regression-gate-daily cron
# Runs the regression script and outputs structured JSON for cron delivery.
set -euo pipefail

cd "$(dirname "$0")/../../.."  # scripts/cron/no_agent/ → ~/.hermes/

LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONIOENCODING=utf-8:replace \
  python3 scripts/skill_regression_gate.py --write-report --json
# exit code propagates: 0=pass, 1=fail
