#!/usr/bin/env bash
# huben_start_chrome.sh — 启动带 CDP 的 Chrome 实例供虎贲转发兜底
# 用法: bash huben_start_chrome.sh
# 输出: 将实际端口写入 ~/.hermes/state/huben_chrome_port
set -euo pipefail

CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE="/Users/loyuruan/.hermes/browser_profiles/fixed-login"
STATE_DIR="$HOME/.hermes/state"
STATE_FILE="$STATE_DIR/huben_chrome_port"
mkdir -p "$STATE_DIR" "$PROFILE"

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

# 1️⃣ 清理残渣
log "清理旧实例..."
for pid in $(pgrep -f "Google Chrome.*--user-data-dir=$PROFILE" 2>/dev/null); do
  kill -9 "$pid" 2>/dev/null || true
done
rm -f "$PROFILE/Singleton"* 2>/dev/null || true
touch "$PROFILE/First Run" 2>/dev/null || true
sleep 1

# 2️⃣ 找出一个可用端口（从 9230 开始，避开已占用的）
PORT=9230
while lsof -i :$PORT -P -n 2>/dev/null | grep -q LISTEN; do
  PORT=$((PORT + 1))
done
log "选定端口: $PORT"

# 3️⃣ 启动 Chrome（用 open -n 绕开 macOS 沙箱限制）
open -n -a "Google Chrome" --args \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port="$PORT" \
  --user-data-dir="$PROFILE" \
  --no-first-run \
  --no-default-browser-check \
  --new-window \
  "https://wx.zsxq.com/dweb2/index/group/48884148284128"

# 4️⃣ 等待 CDP 就绪（最长 30s）
for i in $(seq 1 30); do
  if curl -s "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
    log "✅ CDP 端口 $PORT 已就绪"
    echo "$PORT" > "$STATE_FILE"
    echo "FORWARD_BROWSER_CDP_URL=http://127.0.0.1:$PORT"
    exit 0
  fi
  sleep 1
done

# 5️⃣ 超时
log "❌ CDP 端口 $PORT 30s 内未就绪，Chrome 可能被 macOS 阻止"
exit 1
