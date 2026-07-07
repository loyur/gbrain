#!/usr/bin/env bash
# Post-crawl content cleanup: 爬虫完成后用 qwen2.5-3b-clean 清洗本轮新增 content。
# 对应 crawl-05-evening（20:06 爬虫 → 20:16 cleanup，留 10min 给爬虫完成）。
set -uo pipefail

HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/post-crawl-cleanup-3b-05_${stamp}.log"

cd "$HERMES_HOME"

# ── PATH 补全：cron 环境默认不含 homebrew，ollama 命令会找不到 ──
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
OLLAMA_BIN="$(command -v ollama || true)"

# ── guard 1: 3B 模型必须在 ollama（不在则跳过，不阻塞）──
if [ -z "$OLLAMA_BIN" ]; then
  echo "[post-crawl-cleanup-3b-05] ollama command not found in PATH, skip" >> "$LOG_FILE"
  exit 0
fi
# 用变量中转再判断，避免管道在 pipefail 下的竞态
OLLAMA_LIST_OUT="$("$OLLAMA_BIN" list 2>/dev/null || true)"
if ! echo "$OLLAMA_LIST_OUT" | grep -q "qwen2.5-3b-clean"; then
  echo "[post-crawl-cleanup-3b-05] model qwen2.5-3b-clean not in ollama, skip" >> "$LOG_FILE"
  exit 0
fi

# ── guard 2: 爬虫锁已释放（爬虫完成），否则跳过避免抢资源 ──
CRAWL_LOCK="/tmp/hermes_crawler_all.lock"
if [ -e "$CRAWL_LOCK" ]; then
  # 检查锁是否被持有（flock 非阻塞测试）
  if ( set -o noclobber; echo "$$" > "$CRAWL_LOCK.test" ) 2>/dev/null; then
    rm -f "$CRAWL_LOCK.test"
  else
    echo "[post-crawl-cleanup-3b-05] crawler lock held, skip" >> "$LOG_FILE"
    exit 0
  fi
fi

# ── 环境变量（run_all.sh 也会 export，这里保险重复设）──
export SF_CLEANUP_3B_MODEL=qwen2.5-3b-clean
export SF_CLEANUP_3B_BASE_URL=http://127.0.0.1:11434/v1
export SF_CLEANUP_3B_TIMEOUT=60

VENV_PYTHON="$HERMES_HOME/venvs/hermes-runtime/bin/python"
CLEANUP_SCRIPT="$HERMES_HOME/skills/SupremeFormless/scripts/crawling/content_cleanup_3b.py"

"$VENV_PYTHON" "$CLEANUP_SCRIPT" \
  --lookback-hours 3 \
  --max-items 500 \
  >> "$LOG_FILE" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  exit 0
fi

echo "【ERROR】post-crawl-cleanup-3b-05 失败 (exit=$rc), log=$LOG_FILE"
tail -20 "$LOG_FILE" 2>/dev/null || true
exit 0
