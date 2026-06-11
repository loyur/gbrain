#!/bin/bash
# run_codex_task.sh — Codex 写任务统一执行包装器
# 兼容旧参数: A => medium, B => high
# 注意: A/B 仅表示推理强度，不再代表角色路由

set -euo pipefail

WORKSPACE="/Users/loyuruan/.hermes"
RECEIPT_DIR="${WORKSPACE}/execution_receipt"
LOG_FILE="${RECEIPT_DIR}/codex.log"
CODEX_BIN="${CODEX_BIN:-}"
MODEL="gpt-5.4"
ROUTE="A"

if [[ -z "$CODEX_BIN" ]]; then
    if [[ -x "/opt/homebrew/bin/codex" ]]; then
        CODEX_BIN="/opt/homebrew/bin/codex"
    else
        CODEX_BIN="$(command -v codex || true)"
    fi
fi

if [[ -z "$CODEX_BIN" || ! -x "$CODEX_BIN" ]]; then
    echo "找不到可执行的 codex CLI，请设置 CODEX_BIN 或安装 codex" >&2
    exit 1
fi

usage() {
    cat <<'EOF'
用法:
  run_codex_task.sh [--route A|B] "<任务描述>"

说明:
  兼容旧 route 参数:
    A -> reasoning=medium
    B -> reasoning=high
  当前语义:
    route 仅表示 Codex 推理强度，不代表卧龙/项羽/张良角色路由
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --route)
            ROUTE="${2:-}"
            shift 2
            ;;
        --route=*)
            ROUTE="${1#*=}"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            break
            ;;
        -*)
            echo "未知参数: $1" >&2
            usage >&2
            exit 1
            ;;
        *)
            break
            ;;
    esac
done

TASK_DESC="$*"
if [[ -z "$TASK_DESC" ]]; then
    usage >&2
    exit 1
fi

ROUTE=$(echo "$ROUTE" | tr "a-z" "A-Z")
case "$ROUTE" in
    A)
        REASONING_EFFORT="medium"
        ;;
    B)
        REASONING_EFFORT="high"
        ;;
    *)
        echo "无效 route: $ROUTE，必须是 A 或 B" >&2
        exit 1
        ;;
esac

mkdir -p "$RECEIPT_DIR"

# ============ 全局锁（防止并发覆盖证据包）============
LOCK_ROOT="${WORKSPACE}/.locks"
LOCK_DIR="${LOCK_ROOT}/run_codex_task.lock"

_acquire_lock() {
    mkdir -p "$LOCK_ROOT"
    local waited=0
    while ! mkdir "$LOCK_DIR" 2>/dev/null; do
        if [[ $waited -eq 0 ]]; then
            echo "[$(date)] [LOCK] 等待上一个任务完成..." >&2
        fi
        sleep 2
        waited=$((waited + 2))
        if [[ $waited -ge 60 ]]; then
            echo "[$(date)] [LOCK] 等待超时（60s），强制获取锁" >&2
            rmdir "$LOCK_DIR" 2>/dev/null || true
        fi
    done
    echo "$$" > "${LOCK_DIR}/pid"
    echo "$waited" > "${LOCK_DIR}/waited_secs"
}

_release_lock() {
    rmdir "$LOCK_DIR" 2>/dev/null || true
}

_acquire_lock
trap _release_lock EXIT
# =====================================================

# ============ 任务前快照 ============
echo "[$(date)] 记录任务前快照..." >> "$LOG_FILE"
cd "$WORKSPACE"
{
    # Git tracked files
    git ls-files -z 2>/dev/null | xargs -0 sha256sum 2>/dev/null
    # Untracked allowlist (.py, .sh, .json, .md)
    git ls-files --others --exclude-standard -z 2>/dev/null \
        | xargs -0 -I{} sh -c 'case "{}" in *.py|*.sh|*.json|*.md) echo "{}" ;; esac' 2>/dev/null \
        | xargs sha256sum 2>/dev/null
} | sort -k2 > "${RECEIPT_DIR}/before.sha256"
echo "before.sha256: $(wc -l < "${RECEIPT_DIR}/before.sha256") files" >> "$LOG_FILE"

# ============ 执行 Codex ============
echo "[$(date)] 开始执行 Codex..." >> "$LOG_FILE"
echo "route=$ROUTE model=$MODEL reasoning=$REASONING_EFFORT" >> "$LOG_FILE"
START_TIME=$(date +%s)

cd "$WORKSPACE"
set +e
"$CODEX_BIN" exec \
    --skip-git-repo-check \
    --full-auto \
    --ephemeral \
    -C "$WORKSPACE" \
    -c "model=\"$MODEL\"" \
    -c "model_reasoning_effort=\"$REASONING_EFFORT\"" \
    "$TASK_DESC" \
    2>&1 | tee "${LOG_FILE}.raw"
EXIT_CODE=${PIPESTATUS[0]}
set -e
echo "exit_code=$EXIT_CODE" > "${RECEIPT_DIR}/exit_code"
echo "[$(date)] Codex 退出码: $EXIT_CODE" >> "$LOG_FILE"

# ============ 任务后快照 ============
echo "[$(date)] 记录任务后快照..." >> "$LOG_FILE"
cd "$WORKSPACE"
{
    # Git tracked files
    git ls-files -z 2>/dev/null | xargs -0 sha256sum 2>/dev/null
    # Untracked allowlist (.py, .sh, .json, .md)
    git ls-files --others --exclude-standard -z 2>/dev/null \
        | xargs -0 -I{} sh -c 'case "{}" in *.py|*.sh|*.json|*.md) echo "{}" ;; esac' 2>/dev/null \
        | xargs sha256sum 2>/dev/null
} | sort -k2 > "${RECEIPT_DIR}/after.sha256"

# ============ 差异比对 ============
diff "${RECEIPT_DIR}/before.sha256" "${RECEIPT_DIR}/after.sha256" \
    | grep "^[<>]" \
    | awk '{print $3}' \
    | grep -v "^$" \
    | sort -u > "${RECEIPT_DIR}/changed_files.txt" || true

CHANGED_COUNT=$(grep -c . "${RECEIPT_DIR}/changed_files.txt" 2>/dev/null || echo "0")
echo "改动文件数: $CHANGED_COUNT" >> "$LOG_FILE"

# ============ 生成结构化回执 ============
END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))

cat > "${RECEIPT_DIR}/execution_receipt.json" << EOF
{
  "timestamp": "$(date -Iseconds)",
  "route": "$ROUTE",
  "model": "$MODEL",
  "reasoning_effort": "$REASONING_EFFORT",
  "task_desc": "$TASK_DESC",
  "exit_code": $EXIT_CODE,
  "duration_seconds": $DURATION,
  "changed_files_count": $CHANGED_COUNT,
  "changed_files": $(cat "${RECEIPT_DIR}/changed_files.txt" 2>/dev/null | jq -R . | jq -s . || echo "[]"),
  "before_snapshot": "${RECEIPT_DIR}/before.sha256",
  "after_snapshot": "${RECEIPT_DIR}/after.sha256",
  "log_file": "${LOG_FILE}",
  "workspace": "$WORKSPACE"
}
EOF

# ============ 输出摘要 ============
echo ""
echo "========== 证据包已生成 =========="
echo "  目录: $RECEIPT_DIR"
echo "  路由: $ROUTE"
echo "  模型: $MODEL ($REASONING_EFFORT)"
echo "  退出码: $EXIT_CODE"
echo "  改动文件: $CHANGED_COUNT"
echo "  耗时: ${DURATION}s"
echo "================================="

# 如果 exit_code 非 0，打印警告
if [[ "$EXIT_CODE" -ne 0 ]]; then
    echo "⚠️  WARNING: Codex 退出码非 0"
    exit "$EXIT_CODE"
fi

exit 0
