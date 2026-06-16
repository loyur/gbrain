#!/usr/bin/env bash
# huben_start_chrome.sh — 启动带 CDP 的 Chrome 实例供虎贲转发兜底
#
# 状态：已退役（2026-06-16）。虎贲发帖主路径为 HTTP API 直发，
# run_forward_zsjx.sh 默认 ZSXQ_API_ONLY=1，不再依赖浏览器/CDP。
# 本脚本保留供手动应急（如 API 全量故障需临时恢复浏览器发帖），launchd 常驻任务已卸载。
# 恢复常驻：launchctl load ~/Library/LaunchAgents/com.hermes.huben-cdp.plist
set -euo pipefail

CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE="/Users/loyuruan/.hermes/browser_profiles/fixed-login"
STATE_DIR="$HOME/.hermes/state"
STATE_FILE="$STATE_DIR/huben_chrome_port"
LOG="$HOME/.hermes/logs/supremeformless/huben-start.log"
mkdir -p "$STATE_DIR" "$PROFILE" "$(dirname "$LOG")"

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$LOG"; }

# 1️⃣ 清理残渣
log "清理旧 Chrome 实例..."
for pid in $(pgrep -f "Google Chrome.*--user-data-dir=$PROFILE" 2>/dev/null); do
  kill -9 "$pid" 2>/dev/null || true
done
rm -f "$PROFILE/Singleton"* 2>/dev/null || true
touch "$PROFILE/First Run" 2>/dev/null || true
sleep 1

# 2️⃣ 找可用端口（从 9230 开始）
PORT=9230
while lsof -i :$PORT -P -n 2>/dev/null | grep -q LISTEN; do
  PORT=$((PORT + 1))
done
log "选定端口: $PORT"

# 3️⃣ 直接启动 Chrome（不走 open -a，规避 macOS 进程管理器拦截）
# 先用 launchctl 保证进程以用户会话启动
"$CHROME_BIN" \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port="$PORT" \
  --user-data-dir="$PROFILE" \
  --no-first-run \
  --no-default-browser-check \
  "https://wx.zsxq.com/dweb2/index/group/48884148284128" >/dev/null 2>&1 &

CHROME_PID=$!
log "Chrome PID=$CHROME_PID"

# 4️⃣ 等待 CDP 就绪（最长 30s）
for i in $(seq 1 30); do
  if curl -s "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
    log "✅ CDP 端口 $PORT 已就绪 (PID=$CHROME_PID)"
    echo "$PORT" > "$STATE_FILE"
    echo "FORWARD_BROWSER_CDP_URL=http://127.0.0.1:$PORT"
    exit 0
  fi
  sleep 1
done

# 5️⃣ 超时 — 印调试信息
log "❌ CDP 30s 超时"
log "进程状态:"
ps -p $CHROME_PID -o pid,stat,rss,comm 2>/dev/null || log "  进程已死"
log "端口占用:"
lsof -i :$PORT -P -n 2>/dev/null || log "  $PORT 无监听"
log "当前 Chrome 主进程:"
ps aux | grep "Google Chrome.app/Contents/MacOS/Google Chrome" | grep -v Helper | grep -v grep | awk '{print $2, $11, $12}' | head -3 >> "$LOG" 2>&1
log "提示: 手动执行 kill -9 $CHROME_PID 后，请关闭所有 Chrome 窗口再运行本脚本"
exit 1
