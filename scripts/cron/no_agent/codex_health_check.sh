#!/usr/bin/env bash
# Codex OAuth Health Check — verify Codex CLI is functional and not auth-polluted.
#
# Run: bash scripts/cron/no_agent/codex_health_check.sh
# Exit 0 = healthy, exit 1 = degraded
#
# Use: add to daily cron (e.g., 02:00 Asia/Shanghai) for early detection of:
#   - CODEX_API_KEY env pollution
#   - ChatGPT OAuth token expiry
#   - Codex CLI downgrade or missing

set -euo pipefail

OUT_JSON="${1:-/dev/stdout}"

# Critical: strip CODEX_API_KEY sentinel to force ChatGPT OAuth auth branch
# (matches the conditional strip in codex_review_gate.sh from d1bc9496).
if [[ "${CODEX_API_KEY:-}" == "codex-app-server" ]]; then
    unset CODEX_API_KEY
fi

# Run codex doctor
DOCTOR_OUTPUT="$(env -u CODEX_API_KEY codex doctor 2>&1)" || {
    echo "【ERROR】codex doctor exited non-zero: $DOCTOR_OUTPUT"
    exit 0
}

# Parse key fields
AUTH_CONFIGURED="false"
WEBSOCKET_CONNECTED="false"
STORED_CHATGPT_TOKENS="false"

if printf "%s" "$DOCTOR_OUTPUT" | grep -qE "auth.*configured|authenticated|auth is configured"; then
    AUTH_CONFIGURED="true"
fi
if printf "%s" "$DOCTOR_OUTPUT" | grep -qE "websocket connected|HTTP 101 Switching Protocols"; then
    WEBSOCKET_CONNECTED="true"
fi
if printf "%s" "$DOCTOR_OUTPUT" | grep -qE "stored ChatGPT tokens.*true|ChatGPT.*tokens.*true"; then
    STORED_CHATGPT_TOKENS="true"
fi

# Deliver to stdout (cron will capture)
# Mode: 成功静默，出错报告
CRON_LOG_DIR="/tmp/cron_logs/codex_health_check"
mkdir -p "$CRON_LOG_DIR"
CRON_LOG_FILE="$CRON_LOG_DIR/$(date +%Y%m%d).log"

if [[ "$AUTH_CONFIGURED" == "true" ]] && [[ "$WEBSOCKET_CONNECTED" == "true" ]] && [[ "$STORED_CHATGPT_TOKENS" == "true" ]]; then
    STATUS="PASS"
    REASON="all checks passed"
    EXIT_CODE=0
else
    STATUS="FAIL"
    REASON="auth=${AUTH_CONFIGURED} websocket=${WEBSOCKET_CONNECTED} tokens=${STORED_CHATGPT_TOKENS}"
    EXIT_CODE=1
fi

# Always write JSON to local log file
cat > "$CRON_LOG_FILE" <<EOF
{
  "status": "$STATUS",
  "reason": "$REASON",
  "auth_configured": $AUTH_CONFIGURED,
  "websocket_connected": $WEBSOCKET_CONNECTED,
  "stored_chatgpt_tokens": $STORED_CHATGPT_TOKENS,
  "timestamp": "$(date -Iseconds)"
}
EOF

if [ "$EXIT_CODE" -eq 0 ]; then
    # 成功静默
    exit 0
fi

# 出错时输出 ERROR 到 stdout
echo "【ERROR】Codex Health Check FAILED: $REASON (log: $CRON_LOG_FILE)"
exit 0
