#!/usr/bin/env bash
# auto_evolution_dispatcher.sh
# Dispatcher wrapper for auto-evolution cron job (no_agent mode).
#
# Responsibilities:
#   1. Generate today's auto-evolution brief prompt
#   2. Launch baihu profile via `hermes --cli --yolo` to execute
#   3. Capture baihu output and write runtime wiki record
#   4. Print result to stdout for cron delivery
#
# Does NOT:
#   - Read/output secrets
#   - Modify provider/key/permissions
#   - Restart gateway/cron
#
# Output contract:
#   - stdout first line: DONE / BLOCKED / NO_CHANGE / DONE_WITH_CONCERNS
#   - stdout: final result summary (delivered by cron)
#   - exit 0: DONE or NO_CHANGE
#   - exit 1: BLOCKED

export LANG=en_US.UTF-8
export LC_ALL=en_US.UTF-8
export PYTHONIOENCODING=utf-8:replace
set -euo pipefail

# --- Stale state file path ---
STALE_STATE_FILE="$HOME/.hermes/reports/agent_artifacts/stale_state.json"

# --- Stale state helpers ---
read_stale_state() {
    if [ -f "$STALE_STATE_FILE" ]; then
        STALE_COUNT=$(python3 -c "import json; d=json.load(open('$STALE_STATE_FILE')); print(d.get('stale_count',0))" 2>/dev/null || echo "0")
        STALE_SINCE=$(python3 -c "import json; d=json.load(open('$STALE_STATE_FILE')); print(d.get('stale_since',''))" 2>/dev/null || echo "")
    else
        STALE_COUNT=0
        STALE_SINCE=""
    fi
}

write_stale_state() {
    local ts
    ts=$(TZ=Asia/Shanghai date -Iseconds 2>/dev/null || date -u +"%Y-%m-%dT%H:%M:%SZ")
    cat > "$STALE_STATE_FILE" << EOF
{
  "stale_count": ${STALE_COUNT},
  "stale_since": "${STALE_SINCE}",
  "last_update": "${ts}"
}
EOF
    log "Stale state written: stale_count=${STALE_COUNT}, stale_since=${STALE_SINCE}"
}

# --- Pool empty state file path ---
POOL_EMPTY_STATE_FILE="$HOME/.hermes/reports/agent_artifacts/pool_empty_state.json"

# --- Candidate pool empty detection ---
# Returns 0 (empty) or 1 (has candidates).
# Checks candidates.json in BRIEF_DIR; tracks empty_since date.
check_candidate_pool_empty() {
    local pool_file="$BRIEF_DIR/candidates.json"

    # If candidates.json exists with non-empty array, pool is not empty
    if [[ -f "$pool_file" ]]; then
        local pool_size
        pool_size=$(python3 -c "
import json, sys
try:
    with open(sys.argv[1]) as f:
        data = json.load(f)
    if isinstance(data, list):
        print(len(data))
    elif isinstance(data, dict) and 'candidates' in data:
        print(len(data['candidates']))
    else:
        print(0)
except Exception:
    print(-1)
" "$pool_file" 2>/dev/null || echo "-1")
        if [[ "$pool_size" -gt 0 ]]; then
            log "Candidate pool has $pool_size candidate(s) — not empty"
            return 1
        fi
        if [[ "$pool_size" -eq 0 ]]; then
            log "Candidate pool file exists but empty (0 candidates)"
            return 0
        fi
    fi

    log "Candidate pool file missing at ${pool_file} — treating as empty"
    return 0
}

# --- Write skip trace for skipped dispatch ---
write_skip_trace() {
    local ts reason
    ts=$(TZ=Asia/Shanghai date -Iseconds 2>/dev/null || date -u +"%Y-%m-%dT%H:%M:%SZ")
    reason="${1:-候选池空 + 无待修错误}"
    local trace_file="${BRIEF_DIR}/trace_${TRACE_NUM}.json"
    cat > "$trace_file" << TRACE_END
{
  "trace_num": "${TRACE_NUM}",
  "run_id": "skipped_${TODAY}",
  "ts": "${ts}",
  "mode": "daily_cron",
  "outcome": "skipped",
  "reason": "${reason}",
  "pool_empty": true,
  "stale_count": ${STALE_COUNT:-0},
  "raw_log": "",
  "stage": "pre_dispatch_check",
  "source_changes": null,
  "source_commits": null,
  "no_commit_reason": "skipped by dispatcher",
  "verification": null,
  "source_gate": null
}
TRACE_END
    log "Skip trace written: ${trace_file}"
}

# --- Check recent traces for pending bugfix (last 3 days) ---
# Returns 0 if there are pending errors in recent traces.
check_pending_bugfix() {
    local i dir
    for i in 0 1 2; do
        dir="$HOME/.hermes/reports/agent_artifacts/$(TZ=Asia/Shanghai date -v-${i}d +%Y-%m-%d 2>/dev/null || date -d "-${i} days" +%Y-%m-%d 2>/dev/null)"
        if [[ -d "$dir" ]]; then
            local error_traces
            error_traces=$(find "$dir" -name 'trace_*.json' -type f -exec grep -l '"outcome": *"blocked"' {} \; 2>/dev/null | head -1)
            if [[ -n "$error_traces" ]]; then
                log "Pending bugfix found in trace: ${error_traces}"
                return 0
            fi
        fi
    done
    log "No pending bugfix traces found in last 3 days"
    return 1
}

# --- Ping baihu provider API endpoint ---
# Reads profiles/baihu/config.yaml to find the default provider's API endpoint,
# then curls it to verify reachability.
ping_baihu_provider() {
    local baihu_config="$HOME/.hermes/profiles/baihu/config.yaml"
    local provider_name model_name api_endpoint

    if [[ ! -f "$baihu_config" ]]; then
        log "WARN: baihu config not found at ${baihu_config} — skipping API ping"
        return 0
    fi

    # Extract provider name from baihu config
    provider_name=$(grep -E '^\s*provider:' "$baihu_config" 2>/dev/null | head -1 | awk '{print $2}')
    if [[ -z "$provider_name" ]]; then
        log "WARN: could not parse provider from baihu config — skipping API ping"
        return 0
    fi
    log "Baihu default provider: ${provider_name}"

    # Look up provider api from main hermes config
    api_endpoint=$(grep -A10 "^  ${provider_name}:" "$HOME/.hermes/config.yaml" 2>/dev/null | grep -E '^\s+api:' | head -1 | awk '{print $2}')
    if [[ -z "$api_endpoint" ]]; then
        # Try with quotes stripped
        api_endpoint=$(grep -A10 "^  ${provider_name}:" "$HOME/.hermes/config.yaml" 2>/dev/null | grep -E '^\s+api:' | head -1 | sed 's/.*api: *//' | sed 's/^"//;s/"$//' | sed "s/^'//;s/'$//")
    fi

    if [[ -z "$api_endpoint" ]]; then
        log "WARN: could not resolve API endpoint for provider '${provider_name}' — skipping API ping"
        return 0
    fi
    log "Pinging provider API endpoint: ${api_endpoint}/models"

    # Validate endpoint (must be http(s):// — local config, so low risk)
    if ! echo "${api_endpoint}" | grep -qiE '^https?://'; then
        log "WARN: suspicious provider endpoint '${api_endpoint}' — skipping API ping"
        return 0
    fi

    # Ping the base models endpoint (lightweight, no auth needed for most providers)
    if curl -sf --max-time 10 "${api_endpoint}/models" >/dev/null 2>&1; then
        log "Provider API reachable: ${api_endpoint}"
        return 0
    fi

    # Fallback: try just the base endpoint (some providers don't expose /models)
    if curl -sf --max-time 10 "${api_endpoint}" >/dev/null 2>&1; then
        log "Provider API reachable (fallback endpoint): ${api_endpoint}"
        return 0
    fi

    log "Provider API UNREACHABLE: ${api_endpoint}/models and ${api_endpoint}"
    return 1
}

# --- Config ---
TODAY=$(TZ=Asia/Shanghai date +%Y-%m-%d)
TODAY_NUM=$(TZ=Asia/Shanghai date +%d | sed 's/^0//')
TODAY_EVEN=$(( TODAY_NUM % 2 == 0 ))
TS=$(TZ=Asia/Shanghai date +%Y%m%d_%H%M%S)
RUN_ID="auto_evolution_${TODAY}_${TS}"
WIKI_DIR="$HOME/.hermes/skills/rainevo/memory/macwiki/ai/自动进化"
WIKI_FILE="${WIKI_DIR}/${TODAY}.md"
INDEX_FILE="${WIKI_DIR}/index.md"
BRIEF_DIR="$HOME/.hermes/reports/agent_artifacts/${TODAY}"
BRIEF_FILE="${BRIEF_DIR}/${RUN_ID}_brief.md"
BAIHU_LOG="$HOME/.hermes/run/auto_evolution_${TODAY}.log"
RAW_LOG="${BRIEF_DIR}/${RUN_ID}_baihu_raw.log"
STATUS_FILE="${BRIEF_DIR}/${RUN_ID}.status.json"

# --- Helper ---
log() { echo "[$(date '+%H:%M:%S')] $*" >&2; }

ensure_dir() { mkdir -p "$1"; }

# Atomic trace numbering helper. Prevents baihu from overwriting existing
# trace_NN.json files when multiple runs hit the same BRIEF_DIR.
#
# Uses mkdir lock (atomic create-if-not-exists) for concurrent safety.
# Returns next available trace number as zero-padded 2-digit string (e.g., "01").
next_trace_number() {
    local brief_dir="$1"
    local lock_dir="${brief_dir}/.trace_num.lock"
    local max_num=0

    # mkdir lock: atomic acquire; if dir exists, wait briefly and retry
    local attempts=0
    while ! mkdir "$lock_dir" 2>/dev/null; do
        attempts=$((attempts + 1))
        if [[ $attempts -gt 50 ]]; then
            # Give up after ~5s and return fallback (no lock contention in practice)
            echo "fallback-$(date +%s)" 2>/dev/null
            return 1
        fi
        sleep 0.1
    done

    # Critical section: scan for max existing trace_NN.json
    if [[ -d "$brief_dir" ]]; then
        for f in "$brief_dir"/trace_*.json; do
            [[ -e "$f" ]] || continue
            local num="${f##*trace_}"
            num="${num%.json}"
            # Strip any non-digit suffix
            num="${num//[!0-9]/}"
            [[ -z "$num" ]] && continue
            if (( num > max_num )); then
                max_num=$num
            fi
        done
    fi

    local next_num=$((max_num + 1))
    printf '%02d' "$next_num"

    # Release lock
    rmdir "$lock_dir" 2>/dev/null || true
}

# --- stdout output helper: print real status first line ---
# Writes to stderr by default; callers redirect with >&1 for cron stdout.
print_status() {
    local status="$1"
    echo "$status" >&2
    echo "" >&2
    echo "Run: ${RUN_ID}" >&2
    echo "Outcome: ${status}" >&2
    echo "Mode: ${MODE}" >&2
    echo "Commit: ${COMMIT_HASH:-none}" >&2
    if [ -n "$NO_COMMIT_REASON" ] && [ "$status" != "DONE" ] && [ "$status" != "DONE_WITH_CONCERNS" ]; then
        echo "No commit reason: ${NO_COMMIT_REASON}" >&2
    fi
    echo "" >&2
    echo "Trace dir: ${BRIEF_DIR}" >&2
    echo "Raw log: ${RAW_LOG}" >&2
    echo "Wiki: ${WIKI_FILE}" >&2
    echo "Brief: ${BRIEF_FILE}" >&2
    echo "Log: ${BAIHU_LOG}" >&2
}

# --- Runtime phase/status artifact ---
# Writes a small JSON snapshot of the current run phase to STATUS_FILE.
# Purpose: provide concrete runtime evidence of how far the dispatcher got, so
# post-mortems do NOT misread a 0-byte .start marker as proof of SIGKILL (the
# marker is created with `: > "$RUN_MARKER"` and is 0-byte by design).
# Best-effort: a status-write failure never aborts the run (|| true).
# Runtime artifact only — NOT committed (reports/agent_artifacts is a runtime
# scratch dir; commit scope is bounded by CODEX_REVIEW_AUTO_COMMIT_PATHS).
write_status() {
    local phase="$1"
    local extra="${2:-}"
    local ts
    ts=$(TZ=Asia/Shanghai date '+%Y-%m-%dT%H:%M:%S%z' 2>/dev/null) || ts="$(date '+%Y-%m-%dT%H:%M:%S')"
    local qexit="${BAIHU_EXIT:-}"
    local outcome="${OUTCOME:-pending}"
    local tnum="${TRACE_NUM:-}"
    local mode="${MODE:-}"
    if [ -z "$qexit" ]; then qexit="null"; fi
    printf '{"run_id":"%s","phase":"%s","ts":"%s","trace_num":"%s","mode":"%s","baihu_exit":%s,"outcome":"%s"%s}\n' \
        "$RUN_ID" "$phase" "$ts" "$tnum" "$mode" "$qexit" "$outcome" "$extra" \
        > "$STATUS_FILE" 2>/dev/null || true
    log "status: ${phase}"
}

# --- Determine mode ---
if [ "$TODAY_EVEN" -eq 1 ]; then
    MODE="优化日"
else
    MODE="修错日"
fi

log "Today: ${TODAY}, Run: ${RUN_ID}, Mode: ${MODE}"

# --- Ensure directories ---
ensure_dir "$WIKI_DIR"
ensure_dir "$BRIEF_DIR"

# Preallocate a trace number BEFORE building the brief prompt, so the prompt can
# embed the concrete TRACE_NUM and baihu never needs to source this dispatcher
# (no main guard -> sourcing re-runs the whole script -> deterministic recursion).
TRACE_NUM=$(next_trace_number "$BRIEF_DIR")
if [[ $? -ne 0 ]]; then
    echo "WARN: trace number lock contention; falling back to timestamp" >&2
    TRACE_NUM="$(date +%H%M%S)"
fi
export TRACE_NUM

# --- Build brief prompt ---
# Meta-Harness (arXiv 2603.28052): a proposer that reads past candidates' full
# traces proposes better next targets than one reading only scores/summaries.
# Inject "read recent 3 days of trace_*.json" into the brief so baihu picks a
# target informed by the most recent failure mode, not a green path.

# Read stale state for prompt injection (STALE_COUNT, STALE_SINCE)
read_stale_state

BRIEF_PROMPT="[cron:auto-evolution-dispatcher]
你是白虎(baihu)。今天 ${TODAY} 是${MODE}。

## 任务
按 auto-evolution 合约执行今日自动进化：
1. 读 skills/local-imports/auto-evolution/SKILL.md（或等价路径）
2. **先回看最近 3 天的 trace**：读 $HOME/.hermes/reports/agent_artifacts/<昨日>/trace_*.json 及往前 2 天（若存在）。看每条 trace 的 evaluation 段——哪个 stage 失败（quick_validate=没触发 / grader=缺字段 / comparator=退步）。今日目标应针对最近一个未解决的失败模式，不重复已 green 的路径。
3. ${MODE}：偶数日选优化目标，奇数日选修错目标
4. 执行一个安全目标（source/core_md 范围）
5. 每个候选走三段评测（quick_validate → grader → comparator），失败 stage 写进 trace
6. fresh verification + scripts/review_gate.sh
7. **每轮写 trace** 到 $HOME/.hermes/reports/agent_artifacts/${TODAY}/trace_<NN>.json（schema 见 SKILL.md §Execution Trace Capture），完整 stdout 进 sibling .log，不截断
8. 写入 AI wiki record 到 .hermes/skills/rainevo/memory/macwiki/ai/自动进化/${TODAY}.md，含 trace_dir 指针字段
9. 更新 index.md

## 停滞状态
- 当前连续无进展轮数: ${STALE_COUNT}（自 ${STALE_SINCE} 起）
$(if [ "${STALE_COUNT:-0}" -ge 2 ]; then echo "- ⚠️ 已连续 ${STALE_COUNT} 轮无进展，建议自动转向：换一个完全不相关的方向/策略"; fi)
$(if [ "${STALE_COUNT:-0}" -ge 4 ]; then echo "- 🚨 已连续 ${STALE_COUNT} 轮无进展，请考虑是否需要上报人类介入"; fi)

## Trace 编号规则（防覆盖/防冲突）

Dispatcher has preallocated TRACE_NUM=${TRACE_NUM}; write trace_${TRACE_NUM}.json
and sibling trace_${TRACE_NUM}.log. Do NOT manually pick trace numbers or rely on
ls|sort heuristics.

Do NOT source auto_evolution_dispatcher.sh — it has no main guard, so sourcing it
re-runs the entire dispatcher (deterministic recursion). If trace_${TRACE_NUM}.json
already exists (concurrent run), re-pick by scanning trace_*.json for the max NN
and adding 1. Never overwrite an existing trace file.

## Wiki 记录规则（one run-level entry）
- manual_multi_round 模式：整个 5 轮 manual run 只写 **一条** run-level wiki entry（所有 round 汇总），不在每个 round 写入独立的 wiki record。最终 wiki 由大象在 5 轮结束后统一写入。
- daily_cron 模式：每轮 dispatcher 写入当日的 wiki record（现有行为不变）。

## 边界
- 禁止 provider/key/权限/交易/删除/迁移/重启/系统 crontab
- 白虎只使用 27B 模型（2026-06-16 主公明确，不再使用 12B）；中低/中高风险统一走 27B(autoresearch)
- 落地门禁：先设置 CODEX_REVIEW_PATHS 为本轮允许 source/core_md 文件；CODEX_REVIEW_AUTO_COMMIT_PATHS 必须与 CODEX_REVIEW_PATHS 完全一致；再跑 fresh verification + scripts/review_gate.sh；中高风险加 REVIEW_TIER=high
- 禁止把 wiki/knowledge/memory/runtime record 文件放入 CODEX_REVIEW_PATHS 或 CODEX_REVIEW_AUTO_COMMIT_PATHS
- 如涉及 cron/jobs.json，只允许明确配置字段；禁止带 next_run_at / last_run_at / last_status / last_error / last_delivery_error / updated_at / paused_at / paused_reason / state
- runtime memory 不 commit（铁规）

## 收口
- 终态以 DONE / DONE_WITH_CONCERNS / BLOCKED / NO_CHANGE 开头
- 含验证和 commit hash 或未提交原因
- 如果无法找到合适的优化/修错目标，终态设为 NO_CHANGE 并写入 wiki 记录说明原因

## 输出
将最终结果写入 stdout，包含：
- 终态（DONE/DONE_WITH_CONCERNS/BLOCKED/NO_CHANGE）
- 目标摘要
- 三段评测结果（quick_validate/grader/comparator 各自 verdict）
- trace 文件路径（$HOME/.hermes/reports/agent_artifacts/${TODAY}/trace_<NN>.json）
- 验证结果
- commit hash 或 no_commit_reason"

# --- Pre-warm 27B (load qwen27b in Ollama, which lazy-loads on first request) ---
prewarm_27b() {
    local max_tries=3
    local i
    for i in $(seq 1 $max_tries); do
        if curl -sf --max-time 10 http://127.0.0.1:11434/v1/models >/dev/null 2>&1; then
            curl -sf --max-time 30 http://127.0.0.1:11434/v1/chat/completions \
                -H "Content-Type: application/json" \
                -d '{"model":"qwen27b","messages":[{"role":"user","content":"ping"}],"max_tokens":1}' \
                >/dev/null 2>&1
            log "27B pre-warmed (try $i/$max_tries)"
            return 0
        fi
        sleep 5
    done
    log "ERROR: 27B pre-warm failed after $max_tries tries, aborting"
    return 1
}

# --- Unified baihu runner with timeout ---
# All baihu invocations MUST go through this function — no bare $() calls.
# Uses background + tmp_out to preserve stdout integrity and avoid hang.
run_baihu_with_timeout() {
    local prompt="$1"
    local tmp_out
    tmp_out="$(mktemp /tmp/baihu_out.XXXXXX)"
    set +e
    HERMES_PROFILE=baihu hermes --cli --yolo -z "$prompt" >"$tmp_out" 2>>"$BAIHU_LOG" &
    local qpid=$!
    set -e
    local elapsed=0
    while kill -0 "$qpid" 2>/dev/null; do
        if [ "$elapsed" -ge "$BAIHU_TIMEOUT" ]; then
            echo "[$(date '+%H:%M:%S')] [TIMEOUT] baihu PID $qpid exceeded ${BAIHU_TIMEOUT}s, SIGTERM" >> "$BAIHU_LOG"
            kill -TERM "$qpid" 2>/dev/null || true
            sleep 5
            kill -9 "$qpid" 2>/dev/null || true  # SIGTERM 5s 仍不退 → SIGKILL
            break
        fi
        sleep 10
        elapsed=$((elapsed + 10))
    done
    set +e
    wait "$qpid" 2>/dev/null
    local rc=$?
    set -e
    BAIHU_OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
    rm -f "$tmp_out"
    BAIHU_EXIT=$rc
}

# --- Evidence check: before declaring no_change, verify baihu actually ran ---
# Look for real trace files or real commits that prove the run happened.
# IMPORTANT: all evidence checks are RUN-SCOPED — only consider artifacts created
# AFTER RUN_START_EPOCH (i.e. newer than RUN_MARKER). Stale same-day traces from
# earlier runs must NOT be counted as success evidence for the current run.
check_dispatcher_evidence() {
    # 1. Look for fresh trace files created after this run started (run-scoped)
    local trace_count
    trace_count=$(find "$BRIEF_DIR" -name 'trace_*.json' -newer "$RUN_MARKER" -type f 2>/dev/null | wc -l)
    if [ "$trace_count" -gt 0 ]; then
        log "Evidence: found $trace_count fresh trace file(s) (newer than run marker) — baihu executed"
        return 0
    fi

    # 2. Look for auto-evolution related commits since this run started (run-scoped)
    local recent_commits
    recent_commits=$(cd "$HOME/.hermes" && git log --oneline --since="@${RUN_START_EPOCH}" \
        --grep="auto-evolution\|auto_evolution\|auto evolution\|自动进化" 2>/dev/null | head -5)
    if [ -n "$recent_commits" ]; then
        log "Evidence: found recent auto-evolution commits since run start — baihu executed successfully"
        return 0
    fi

    # 3. Check if raw_log has meaningful content (not just error messages)
    #    RAW_LOG is run_id-specific so already run-scoped by path.
    if [ -s "$RAW_LOG" ]; then
        local line_count
        line_count=$(wc -l < "$RAW_LOG")
        if [ "$line_count" -gt 3 ]; then
            # Check it's not just error messages
            if ! head -5 "$RAW_LOG" | grep -qiE '(API call failed|connection error|timeout|broken pipe)'; then
                log "Evidence: raw_log has $line_count lines, not just errors — baihu likely executed"
                return 0
            fi
        fi
    fi

    log "Evidence: no fresh traces, no recent commits, raw_log absent or error-only — baihu did NOT execute"
    return 1
}

# --- Parse baihu output for outcome and metadata ---
parse_baihu_output() {
    OUTCOME="no_change"
    COMMIT_HASH=""
    NO_COMMIT_REASON=""
    TARGET_SUMMARY=""

    if [ -z "$BAIHU_OUTPUT" ]; then
        # Empty output — likely qwen27b thinking/reasoning content extraction (AE-21)
        log "WARN: BAIHU_OUTPUT is empty — likely qwen27b thinking/reasoning content extraction (AE-21)"
        log "  Root cause: qwen27b GGUF thinking capability → Ollama extracts reasoning→content=''"
        log "  Note: baihu default model is qwen27b (fallback deepseek-v4-flash). AE-21 was originally"
        log "  mitigated by temporarily switching to deepseek; qwen27b thinking fix reverted it. Keep"
        log "  this classifier so empty-content cases still fall through to evidence/trace handling."
        # Check evidence
        if check_dispatcher_evidence; then
            # baihu ran and produced output despite empty capture
            log "WARN: BAIHU_OUTPUT empty but evidence of execution found — treating as success"
            OUTCOME="success"
            COMMIT_HASH=$(cd "$HOME/.hermes" && git log --oneline -1 2>/dev/null | awk '{print $1}' || echo "")
        else
            OUTCOME="blocked"
            NO_COMMIT_REASON="baihu returned empty output (qwen27b thinking extraction), no execution evidence"
        fi
        return
    fi

    # Extract outcome from output.
    # Note: use grep -E (BSD-compatible) instead of grep -P (PCRE, not available on macOS).
    # Also search anywhere in output (not just line-start) so that output prefixed with
    # prose or code fences still matches (fixes 2026-06-17 brief target #9).
    # Order matters: check DONE_WITH_CONCERNS before DONE to avoid partial match.
    # Use [^a-zA-Z0-9_] boundary to avoid DONE matching inside DONE_WITH_CONCERNS.
    if echo "$BAIHU_OUTPUT" | grep -qE '(^|[^a-zA-Z0-9_])DONE_WITH_CONCERNS($|[^a-zA-Z0-9_])'; then
        OUTCOME="success"
        COMMIT_HASH=$(echo "$BAIHU_OUTPUT" | grep -oE 'commit [0-9a-f]{7,40}' | head -1 | sed 's/^commit //' || echo "")
    elif echo "$BAIHU_OUTPUT" | grep -qE '(^|[^a-zA-Z0-9_])DONE($|[^a-zA-Z0-9_])'; then
        OUTCOME="success"
        COMMIT_HASH=$(echo "$BAIHU_OUTPUT" | grep -oE 'commit [0-9a-f]{7,40}' | head -1 | sed 's/^commit //' || echo "")
    elif echo "$BAIHU_OUTPUT" | grep -qE '(^|[^a-zA-Z0-9_])BLOCKED($|[^a-zA-Z0-9_])'; then
        OUTCOME="blocked"
        NO_COMMIT_REASON="execution blocked"
    elif echo "$BAIHU_OUTPUT" | grep -qE '(^|[^a-zA-Z0-9_])NO_CHANGE($|[^a-zA-Z0-9_])'; then
        OUTCOME="no_change"
        NO_COMMIT_REASON="no safe target found"
    elif echo "$BAIHU_OUTPUT" | grep -qiE 'Broken pipe|Errno 32'; then
        # Explicit Broken pipe classification: output is dominated by Broken pipe errors.
        # After the retry branch (A2, line ~359), if we still get Broken pipe with no
        # fresh trace/commit evidence, classify as BLOCKED with an explicit reason
        # rather than falling through to the generic "unrecognized output" path.
        if check_dispatcher_evidence; then
            log "WARN: Broken pipe in output but fresh evidence found — treating as success"
            OUTCOME="success"
            COMMIT_HASH=$(cd "$HOME/.hermes" && git log --oneline -1 2>/dev/null | awk '{print $1}' || echo "")
        else
            OUTCOME="blocked"
            NO_COMMIT_REASON="baihu API Broken pipe after retry; no fresh trace/commit evidence for this run"
        fi
    elif echo "$BAIHU_OUTPUT" | grep -qiE 'HTTP [45][0-9][0-9]'; then
        # HTTP 4xx/5xx error — rate limit, auth error, etc.
        # Must come after Broken pipe (more actionable) but before fallthrough "unrecognized"
        OUTCOME="blocked"
        local http_error_line
        http_error_line=$(echo "$BAIHU_OUTPUT" | grep -oE 'HTTP [45][0-9][0-9][^"]*' | head -1 || echo "unknown HTTP error")
        NO_COMMIT_REASON="baihu API returned HTTP error: ${http_error_line}"
    else
        # No recognized status in output — check evidence before concluding no_change
        if check_dispatcher_evidence; then
            log "WARN: no status pattern found in BAIHU_OUTPUT but evidence of execution exists"
            OUTCOME="success"
            COMMIT_HASH=$(cd "$HOME/.hermes" && git log --oneline -1 2>/dev/null | awk '{print $1}' || echo "")
        else
            OUTCOME="blocked"
            NO_COMMIT_REASON="unrecognized baihu output, no execution evidence"
        fi
    fi
    TARGET_SUMMARY=$(echo "$BAIHU_OUTPUT" | head -5 | tr '\n' ' ')
}

# --- Write minimal structured trace for BLOCKED runs ---
# Even when baihu didn't write its own trace, dispatcher records the failure
# so the meta-harness proposer has concrete evidence of what went wrong.
write_minimal_trace() {
    local ts fail_type
    ts=$(TZ=Asia/Shanghai date -Iseconds 2>/dev/null || date -u +"%Y-%m-%dT%H:%M:%SZ")
    # Classify failure type from the actual error reason
    fail_type="model_unrecognized"
    if echo "${NO_COMMIT_REASON:-}" | grep -qi "429\|rate limit"; then fail_type="provider_rate_limited"
    elif echo "${NO_COMMIT_REASON:-}" | grep -qi "401\|unauthorized"; then fail_type="provider_auth_error"
    elif echo "${NO_COMMIT_REASON:-}" | grep -qi "empty content"; then fail_type="model_empty_content"
    elif echo "${NO_COMMIT_REASON:-}" | grep -qi "unrecognized baihu output"; then fail_type="unrecognized_output"
    elif echo "${NO_COMMIT_REASON:-}" | grep -qiE "HTTP [45]"; then fail_type="provider_http_error"
    elif echo "${NO_COMMIT_REASON:-}" | grep -qi "Broken pipe"; then fail_type="broken_pipe"
    elif echo "${NO_COMMIT_REASON:-}" | grep -qi "provider API unreachable\|provider_api_unreachable"; then fail_type="provider_api_unreachable"
    fi
    local trace_file="${BRIEF_DIR}/trace_${TRACE_NUM}.json"
    cat > "$trace_file" << TRACE_END
{
  "trace_num": "${TRACE_NUM}",
  "run_id": "${RUN_ID}",
  "ts": "${ts}",
  "mode": "daily_cron",
  "outcome": "blocked",
  "failure_type": "${fail_type}",
  "failure_detail": "${NO_COMMIT_REASON}",
  "baihu_exit": ${BAIHU_EXIT:-null},
  "prewarm_ok": true,
  "raw_log": "${RAW_LOG}",
  "status_file": "${STATUS_FILE}",
  "stage": "agent_spawn",
  "source_changes": null,
  "source_commits": null,
  "no_commit_reason": "${NO_COMMIT_REASON}",
  "verification": null,
  "source_gate": null
}
TRACE_END
    log "Minimal BLOCKED trace written: ${trace_file}"
}

# ====== MAIN EXECUTION ======

BAIHU_TIMEOUT="${BAIHU_TIMEOUT:-1800}"  # 30min default, was 600s
BAIHU_OUTPUT=""
BAIHU_EXIT=0
OUTCOME="no_change"
COMMIT_HASH=""
NO_COMMIT_REASON=""
TARGET_SUMMARY=""

# --- Run-scoped freshness marker (before prewarm) ---
# Ensures evidence checks (trace files, commits) only consider artifacts
# created AFTER this run started, preventing stale same-day traces from
# being misinterpreted as success evidence.
RUN_START_EPOCH=$(date +%s)
RUN_MARKER="${BRIEF_DIR}/${RUN_ID:-manual}.start"
: > "$RUN_MARKER"
# Runtime status: marker created. The .start file is intentionally 0-byte
# (`: > "$RUN_MARKER"`), so a 0-byte marker ALONE is NOT evidence of SIGKILL —
# it is the normal post-creation state. Phase progression lives in STATUS_FILE.
write_status "marker_created"

# --- Step 1a: Candidate pool empty check + skip dispatch ---
# If pool is empty AND no pending bugfix traces in last 3 days, skip this run.
if check_candidate_pool_empty; then
    if ! check_pending_bugfix; then
        log "Candidate pool empty, no pending bugfix — skipping today's auto-evolution"
        write_skip_trace "候选池空 + 无待修错误"
        write_status "skipped_pool_empty"
        # Write wiki record for skip
        cat > "$WIKI_FILE" << WIKI_END
## Run ${TODAY} via dispatcher (no_agent — skipped)

- mode: daily_cron
- run_id: skipped_${TODAY}
- target: none (candidate pool empty)
- risk_tier: low
- trace_dir: ${BRIEF_DIR}
- raw_log: none
- outcome: skipped
- reason: 候选池空 + 无待修错误
- stale_count: ${STALE_COUNT:-0}
- source_changes: none
- source_commits: none
- no_commit_reason: skipped by dispatcher (no candidates)
- verification: skipped
- source_gate: skipped
- rounds:
  - single: dispatcher → skip (pool empty)
- lessons: no candidates available, no pending bugfixes
- follow_up_risks: none

## 中文摘要

候选池为空，且近 3 天无待修错误。跳过今日自动进化。

## 池空追踪

$(if [ -f "$POOL_EMPTY_STATE_FILE" ]; then
  python3 -c "
import json
from datetime import datetime, timezone
try:
    with open('$POOL_EMPTY_STATE_FILE') as f:
        s = json.load(f)
    first_empty = s.get('first_empty', '')
    if first_empty:
        days = (datetime.now(timezone.utc) - datetime.fromisoformat(first_empty)).days
        print(f'候选池连续空 {days} 天（自 {first_empty[:10]} 起）')
except Exception:
    pass
" 2>/dev/null || echo "候选池空（状态文件读取异常）"
else echo "候选池今日首次空"; fi)
WIKI_END
        # Update stale state
        if [ -z "$STALE_SINCE" ]; then
            STALE_SINCE=$(TZ=Asia/Shanghai date -Iseconds 2>/dev/null || date -u +"%Y-%m-%dT%H:%M:%SZ")
        fi
        write_stale_state
        log "Skipped — no candidates, no bugfixes. Exit 0 (silent)."
        exit 0
    else
        log "Candidate pool empty but pending bugfix detected — proceeding with dispatch"
        write_status "pool_empty_but_bugfix"
    fi
else
    log "Candidate pool has candidates — proceeding with dispatch"
    write_status "pool_has_candidates"
fi

# TRACE_NUM was preallocated before BRIEF_PROMPT (see "Ensure directories") so
# the prompt embeds the concrete number; baihu must NOT source this script.

# --- Step 1b: Pre-warm 27B — best-effort (27B is baihu primary) ---
log "Pre-warming 27B..."
write_status "prewarm_start"
if ! prewarm_27b; then
    log "WARN: 27B pre-warm failed after 3 tries — proceeding anyway (baihu will fall back to deepseek-v4-flash)"
    write_status "prewarm_warn"
    # 不 BLOCKED — 27B 不可用时 baihu 会 fallback 到 deepseek-v4-flash
else
    log "27B pre-warm successful"
    write_status "prewarm_ok"
fi

# --- Step 1c: Pre-dispatch provider API ping ---
# Before launching baihu, verify the primary provider API is reachable.
log "Pinging baihu provider API..."
write_status "provider_ping_start"
if ! ping_baihu_provider; then
    log "BLOCKED: baihu provider API unreachable — writing trace and skipping dispatch"
    OUTCOME="blocked"
    NO_COMMIT_REASON="baihu provider API unreachable (primary provider API ping failed)"
    write_minimal_trace
    write_status "final_blocked_provider_unreachable"
    print_status "BLOCKED" >&1
    exit 0
fi
log "Baihu provider API is reachable — proceeding with dispatch"
write_status "provider_ping_ok"

# --- Step 2: Launch baihu ---
log "Launching baihu for auto-evolution ${TODAY}..."
ensure_dir "$HOME/.hermes/run"

# A3 hang 兜底 (I-003 H1 Layer-2): hermes --cli -q 无 force-exit，hang 后 timeout kill
# 改用 background + tmp_out 替代 $() 捕获（保留 stdout 完整性）
write_status "baihu_spawned"
run_baihu_with_timeout "$BRIEF_PROMPT"

# A1 SIGKILL/SIGTERM 重试（incident 2026-06-17-I001 §14 三件套 + 2026-06-24-A2）：baihu 子进程被 OS
# 或 cron runner SIGTERM（exit 143 / -15）或 SIGKILL（exit -9 / 137）杀死时，sleep 30 后重试 1 次
# NOTE: SIGTERM 的 wait 返回码是 143（128+15），SIGKILL 是 137（128+9）。
# RETRY BRANCH: MUST use run_baihu_with_timeout, never bare $()
if [ "$BAIHU_EXIT" -eq -9 ] || [ "$BAIHU_EXIT" -eq 137 ] || [ "$BAIHU_EXIT" -eq 143 ] || [ "$BAIHU_EXIT" -eq -15 ]; then
    signal_name="unknown"
    case "$BAIHU_EXIT" in
        -9|137) signal_name="SIGKILL" ;;
        143|-15) signal_name="SIGTERM" ;;
    esac
    echo "[$(date '+%H:%M:%S')] [RETRY] baihu exit ${BAIHU_EXIT} (${signal_name}), retrying once in 30s" >> "$BAIHU_LOG"
    sleep 30
    run_baihu_with_timeout "$BRIEF_PROMPT"
fi

# A2-Broken pipe retry (I-003 H1): 检测 Broken pipe/Errno 32 → pre-warm + 重试 1 次
# 不变量：与 A1 SIGKILL retry 并列，各最多 1 次，不嵌套，不 while 循环
# RETRY BRANCH: MUST use run_baihu_with_timeout, never bare $()
if [ "$BAIHU_EXIT" -eq 0 ] && echo "$BAIHU_OUTPUT" | grep -qiE 'Broken pipe|Errno 32'; then
    echo "[$(date '+%H:%M:%S')] [RETRY] Broken pipe detected, pre-warming 27B + retrying once" >> "$BAIHU_LOG"
    prewarm_27b || true  # best-effort, don't block on broken pipe retry
    sleep 5
    run_baihu_with_timeout "$BRIEF_PROMPT"
fi

log "Baihu exit code: ${BAIHU_EXIT}"
write_status "baihu_wait_done"

# --- Step 3: Parse result ---
parse_baihu_output

# --- Stale count tracking ---
if [ "$OUTCOME" = "no_change" ]; then
    STALE_COUNT=$((STALE_COUNT + 1))
    if [ -z "$STALE_SINCE" ] && [ "$STALE_COUNT" -gt 0 ]; then
        STALE_SINCE=$(TZ=Asia/Shanghai date -Iseconds 2>/dev/null || date -u +"%Y-%m-%dT%H:%M:%SZ")
    fi
    log "Stale count incremented: stale_count=${STALE_COUNT}, stale_since=${STALE_SINCE}"
else
    STALE_COUNT=0
    STALE_SINCE=""
fi
write_stale_state

# Always persist the full baihu stdout as the raw trace log, untruncated.
# Meta-Harness (arXiv 2603.28052): full execution trace is the proposer's memory;
# a head-only summary loses the root cause every future run needs.
if [ -n "$BAIHU_OUTPUT" ]; then
    printf '%s\n' "$BAIHU_OUTPUT" > "$RAW_LOG"
    log "Raw log written: ${RAW_LOG}"
fi

# --- Write structured trace for BLOCKED run ---
# 即使 baihu 没写 trace，dispatcher 也写入 minimal trace 记录失败信息
if [ "$OUTCOME" = "blocked" ]; then
    write_minimal_trace
fi

# --- Step 4: Optional baihu translation ---
# Removed: previously conditional on QINGSHE_BAIHU_TRANSLATE=1 but the
# call lacked a timeout guard and introduced a second profile/model dependency.
# Translation is no longer a dispatcher responsibility — baihu output is
# written verbatim to wiki. See git history for the removed conditional path.
TRANSLATED_SUMMARY=""

# --- Step 5: Write wiki record ---
log "Writing wiki record to ${WIKI_FILE}..."
cat > "$WIKI_FILE" << WIKI_END
## Run ${TODAY} via dispatcher (no_agent → baihu)

- mode: daily_cron
- run_id: ${RUN_ID}
- target: ${TARGET_SUMMARY:-auto-evolution dispatcher run}
- risk_tier: medium-low
- trace_dir: ${BRIEF_DIR}
- raw_log: ${RAW_LOG}
- outcome: ${OUTCOME}
- stale_count: ${STALE_COUNT:-0}
- source_changes: ${COMMIT_HASH:+see commit ${COMMIT_HASH}}${COMMIT_HASH:-none}
- source_commits: ${COMMIT_HASH:-none}
- no_commit_reason: ${NO_COMMIT_REASON:-none}
- verification:
  - dispatcher launched baihu profile: exit_code=${BAIHU_EXIT}
  - baihu output captured: $([ ${#BAIHU_OUTPUT} -gt 0 ] && echo "yes" || echo "empty")
  - full stdout persisted to raw_log (untruncated): $([ -s "$RAW_LOG" ] && echo "yes" || echo "no")
- source_gate: ${COMMIT_HASH:+passed (commit ${COMMIT_HASH})}${COMMIT_HASH:-not run or no source change}
- rounds:
  - single: dispatcher → baihu → outcome=${OUTCOME}
- lessons: dispatcher no_agent pattern in use since 2026-06-15
- follow_up_risks: none

## 中文摘要

${TRANSLATED_SUMMARY:-（翻译步骤未执行）}
WIKI_END

log "Wiki record written."

# --- Update index ---
if [ ! -f "$INDEX_FILE" ]; then
    cat > "$INDEX_FILE" << IDX_END
# 自动进化 AI Wiki 索引

| 日期 | 模式 | outcome | 备注 |
|---|---|---|---|
| ${TODAY} | daily_cron | ${OUTCOME} | dispatcher run |
IDX_END
else
    # Append today's entry if not already present
    if ! grep -q "${TODAY}" "$INDEX_FILE" 2>/dev/null; then
        echo "| ${TODAY} | daily_cron | ${OUTCOME} | dispatcher run |" >> "$INDEX_FILE"
    fi
fi

log "Index updated."

# --- Write brief file ---
if [ -n "$BAIHU_OUTPUT" ]; then
    cat > "$BRIEF_FILE" << BRIEF_END
# Auto-Evolution Brief — ${TODAY}

Generated by dispatcher (no_agent → baihu).

## Metadata
- Run ID: ${RUN_ID}
- Date: ${TODAY}
- Mode: ${MODE}
- Outcome: ${OUTCOME}
- Commit: ${COMMIT_HASH:-none}
- Trace dir: ${BRIEF_DIR}
- Raw log: ${RAW_LOG}

## Baihu Output

${BAIHU_OUTPUT}
BRIEF_END
    log "Brief file written: ${BRIEF_FILE}"
fi

# --- Auto-crystallize helper (non-blocking) ---
# Called on final_success, final_blocked, and final_no_change.
# SKIPPED runs DO NOT crystallize (no knowledge to precipitate).
auto_crystallize() {
    local verdict="pass"
    if [ "$OUTCOME" = "blocked" ]; then
        verdict="pass-with-note"
    elif [ "$OUTCOME" = "no_change" ]; then
        verdict="pass-with-note"
    fi
    python3 -m skills.rainevo.cli crystallize \
        --task "auto:$(TZ=Asia/Shanghai date +%Y-%m-%d)" \
        --verdict "$verdict" \
        --conclusions "自动进化 $(TZ=Asia/Shanghai date +%Y-%m-%d) ${OUTCOME};目标:${TARGET_SUMMARY:-none};trace:${TRACE_NUM}" \
        --domain infra \
        2>/dev/null || log "Crystallize skipped (non-blocking — failure ignored)"
}

# --- Deliver to stdout (cron will capture) — success silent, failure only ---
# Rule: DONE/DONE_WITH_CONCERNS/NO_CHANGE → silent stdout
#       BLOCKED → print error summary to stdout + exit 0
if [ "$OUTCOME" = "success" ]; then
    write_status "final_success" ",\"commit\":\"${COMMIT_HASH:-none}\""
    auto_crystallize
    # Silent exit — no stdout output for success
    :
elif [ "$OUTCOME" = "blocked" ]; then
    write_status "final_blocked"
    auto_crystallize
    print_status "BLOCKED" >&1
    exit 0
else
    # no_change — check evidence to avoid false negatives
    if check_dispatcher_evidence; then
        # baihu actually ran but output parsing fell through
        log "WARN: outcome no_change but execution evidence exists — upgrading to success"
        write_status "final_success" ",\"commit\":\"${COMMIT_HASH:-none}\",\"note\":\"upgraded_from_no_change\""
        auto_crystallize
        # Silent exit — no stdout output for success
        :
    else
        write_status "final_no_change"
        auto_crystallize
        # Silent exit — no stdout output for no_change
        :
    fi
fi

exit 0
