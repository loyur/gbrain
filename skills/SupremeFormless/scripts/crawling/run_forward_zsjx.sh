#!/bin/bash
set -euo pipefail

SUPREME_DIR="/Users/loyuruan/.hermes/skills/SupremeFormless"
RUNTIME_PYTHON="/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python"
cd "$SUPREME_DIR/../.."
FORWARD_BROWSER_PROFILE_DIR="${HOME}/.hermes/browser_profiles/zsxq_forward"
mkdir -p "$FORWARD_BROWSER_PROFILE_DIR"

export PYTHONPATH="/Users/loyuruan/.hermes:${PYTHONPATH:-}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"
export FORWARD_BROWSER_PROFILE="${FORWARD_BROWSER_PROFILE:-$FORWARD_BROWSER_PROFILE_DIR}"
export FORWARD_ENABLE_27B_CLEANUP="${FORWARD_ENABLE_27B_CLEANUP:-1}"
export SF_CRAWLER_CLEANUP_27B_MODEL="${SF_CRAWLER_CLEANUP_27B_MODEL:-qwen27b}"
export SF_CRAWLER_CLEANUP_27B_TIMEOUT="${SF_CRAWLER_CLEANUP_27B_TIMEOUT:-45}"

# ── CDP 通道：连接主公常驻浏览器（固定 9230 端口）──
# 用户手动启动：chrome --remote-debugging-port=9230 --user-data-dir=.../fixed-login
export FORWARD_BROWSER_CDP_URL="${FORWARD_BROWSER_CDP_URL:-http://127.0.0.1:9230}"

# ── 超时配置（从环境变量读取，默认 0=禁用）──
SOFT_TIMEOUT="${FORWARD_SOFT_TIMEOUT:-0}"
HARD_TIMEOUT="${FORWARD_HARD_TIMEOUT:-0}"

# ── 每轮转发上限 ──
# 默认 200 条（45s × 200 = 9000s = 2.5h 安全预算）
# FORWARD_ZSXQ_LIMIT 显式设置时覆盖默认值
MAX_FORWARD="${FORWARD_ZSXQ_LIMIT:-200}"

# ── 动态限流：如果积压量 × 50s > SOFT_TIMEOUT，自动收缩上限 ──
if [[ "$SOFT_TIMEOUT" -gt 0 ]]; then
  SINCE_DATE="$(date -v-2d +%Y-%m-%d)"
  PENDING_COUNT=$("$RUNTIME_PYTHON" -c "
import sys; sys.path.insert(0, '/Users/loyuruan/.hermes')
try:
    from skills.SupremeFormless.core.settings import get_db_url
    import psycopg
    with psycopg.connect(get_db_url()) as conn, conn.cursor() as cur:
        cur.execute(\"SELECT COUNT(*) FROM news_data WHERE source IN ('基业长青','金斧头','短评&信息') AND COALESCE(extended_fields->>'forwarded_to_huben','false') <> 'true' AND COALESCE(pub_date, created_at) >= %s::date\", ('$SINCE_DATE',))
        print(cur.fetchone()[0])
except Exception:
    print(0)
" 2>/dev/null || echo "0")
  # floor(SOFT_TIMEOUT / 50), 最小 50
  DYNAMIC_CAP=$(( SOFT_TIMEOUT / 50 ))
  if [[ "$DYNAMIC_CAP" -lt 50 ]]; then
    DYNAMIC_CAP=50
  fi
  if [[ "$PENDING_COUNT" -gt 0 ]] && (( PENDING_COUNT * 50 > SOFT_TIMEOUT )); then
    if [[ "$DYNAMIC_CAP" -lt "$MAX_FORWARD" ]]; then
      echo "[run_forward_zsjx] 积压=$PENDING_COUNT 条, 收缩上限=$DYNAMIC_CAP (SOFT_TIMEOUT=${SOFT_TIMEOUT}s)" >&2
      MAX_FORWARD="$DYNAMIC_CAP"
    fi
  fi
fi

# 发帖任务：主路径 HTTP API（zsxq-cli 转发），浏览器/CDP 仅作 fallback；增量全发。
ARGS=(
  --post-delay-seconds "${FORWARD_ZSXQ_DELAY_SECONDS:-5}"
  --post-delay-jitter-seconds "0"
  --browser-timeout "${FORWARD_BROWSER_TIMEOUT:-180}"
  --max-forward-per-run "$MAX_FORWARD"
  --no-use-pub-date-window
  --created-since-date "$(date -v-2d +%Y-%m-%d)"
  --enable-27b-cleanup
  --skip-jiuyan
  --pretty
)

# 传入软/硬超时参数
if [[ "$SOFT_TIMEOUT" -gt 0 ]]; then
  ARGS+=(--soft-timeout "$SOFT_TIMEOUT")
fi
if [[ "$HARD_TIMEOUT" -gt 0 ]]; then
  ARGS+=(--hard-timeout "$HARD_TIMEOUT")
fi

"$RUNTIME_PYTHON" skills/SupremeFormless/scripts/crawling/forward_zsjx_to_huben.py "${ARGS[@]}" 2>&1
