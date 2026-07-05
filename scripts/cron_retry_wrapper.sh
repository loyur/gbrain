#!/usr/bin/env bash
#
# cron_retry_wrapper.sh
# Wraps a cron job command with rate-limit retry + DeepSeek fallback.
#
# Usage:
#   bash ~/.hermes/scripts/cron_retry_wrapper.sh "<original_command>" [hermes_agent_args...]
#
# Logic:
#   1. Run the original command.
#   2. If it fails with a rate-limit signal, wait 180s and retry once (same command).
#   3. If retry also fails, re-run with DeepSeek model.
#
# Exit codes:
#   0  = success (either on first try or after retry/fallback)
#   1  = all attempts failed
#
set -euo pipefail

WRAPPER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_PREFIX="[cron_retry $(date +'%Y-%m-%dT%H:%M:%S')]"

rate_limit_detected() {
    local output="$1"
    # Generic rate-limit patterns (applies to zai / deepseek / openai / ollama)
    echo "$output" | grep -qiE "(rate.limit|rate limit|429|too many requests|RateLimitError)" && return 0
    return 1
}

log() {
    echo "$LOG_PREFIX $*" >&2
}

main() {
    if [[ $# -lt 1 ]]; then
        echo "Usage: $0 <command> [hermes_agent_args...]" >&2
        exit 1
    fi

    local original_cmd="$1"
    shift
    local hermes_args=("$@")

    log "Attempt 1: running: $original_cmd"
    local output exit_code

    output=$(eval "$original_cmd" 2>&1) && exit_code=0 || exit_code=$?

    if [[ $exit_code -eq 0 ]]; then
        log "Attempt 1 succeeded."
        echo "$output"
        return 0
    fi

    log "Attempt 1 failed (exit $exit_code). Checking for rate limit..."
    log "Output: ${output:0:500}"

    if rate_limit_detected "$output"; then
        log "Rate limit detected. Waiting 180s before retry..."
        sleep 180

        log "Attempt 2 (retry): running: $original_cmd"
        output=$(eval "$original_cmd" 2>&1) && exit_code=0 || exit_code=$?

        if [[ $exit_code -eq 0 ]]; then
            log "Attempt 2 succeeded."
            echo "$output"
            return 0
        fi

        log "Attempt 2 also failed (exit $exit_code)."
        log "Output: ${output:0:500}"
    fi

    # Fallback: re-run with DeepSeek model
    log "Falling back to DeepSeek..."

    # Try to extract the message from agentTurn exec command
    # Pattern: exec:..."message_content"
    # We'll try to call Hermes with DeepSeek if it looks like an agentTurn.
    local deepseek_cmd=""
    if [[ "$original_cmd" == exec:* ]]; then
        # It's an agentTurn exec command
        # Try to run via Hermes with DeepSeek.
        local message_content
        message_content="${original_cmd#exec:}"
        deepseek_cmd="hermes -m deepseek/deepseek-chat -z '$message_content'"

        log "DeepSeek fallback command: $deepseek_cmd"
        output=$(eval "$deepseek_cmd" 2>&1) && exit_code=0 || exit_code=$?

        if [[ $exit_code -eq 0 ]]; then
            log "DeepSeek fallback succeeded."
            echo "$output"
            return 0
        fi
        log "DeepSeek fallback also failed (exit $exit_code)."
        log "Output: ${output:0:500}"
    else
        log "Command does not appear to be an agentTurn exec; cannot apply DeepSeek fallback via Hermes."
        log "Falling back to re-running original command without wrapper."
        output=$(eval "$original_cmd" 2>&1) && exit_code=0 || exit_code=$?
        echo "$output"
        return $exit_code
    fi

    log "All attempts exhausted."
    echo "$output"
    return $exit_code
}

main "$@"
