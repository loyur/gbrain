#!/usr/bin/env bash
# huben_health_check.sh — 虎贲转发前置健康检查库
# 被 huben-forward-{final,regular}.sh source 调用
# 任一检查失败 → exit 78 (EX_CONFIG)
#
# 可通过环境变量跳过单项检查：
#   HUBEN_SKIP_COOKIE_CHECK=1  — 跳过 cookies 过期检查
#   HUBEN_SKIP_CLI_CHECK=1     — 跳过 zsxq-cli 存在检查
#   HUBEN_SKIP_CDP_CHECK=1     — 跳过 CDP 端口检查
#   HUBEN_SKIP_RATE_CHECK=1    — 跳过 rate_state 时效检查

# Ensure common PATH for tool discovery
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

_huben_health_check() {
  local errors=()
  local now
  now=$(date +%s)

  # 1. Cookies 文件存在且 mtime < 5 天
  if [[ -z "${HUBEN_SKIP_COOKIE_CHECK:-}" ]]; then
    local cookies_file="${HOME}/.config/zsxq_cookies.json"
    if [[ ! -f "$cookies_file" ]]; then
      errors+=("cookies 文件不存在: $cookies_file")
    else
      local cookie_mtime cookie_age max_age
      cookie_mtime=$(stat -f "%m" "$cookies_file" 2>/dev/null || echo 0)
      cookie_age=$(( now - cookie_mtime ))
      max_age=$(( 5 * 86400 ))
      if [[ "$cookie_age" -gt "$max_age" ]]; then
        errors+=("cookies 已过期 ${cookie_age}s (>${max_age}s): $cookies_file")
      fi
    fi
  fi

  # 2. zsxq-cli 在 PATH
  if [[ -z "${HUBEN_SKIP_CLI_CHECK:-}" ]]; then
    if ! command -v zsxq-cli >/dev/null 2>&1; then
      errors+=("zsxq-cli 不在 PATH")
    fi
  fi

  # 3. CDP 端口在听（浏览器 fallback 需要）— 软警告（默认跳过）
  # CDP 常驻浏览器已退役（API 直发为主路径），chrome_cdp_proxy 不再维护。
  # 两个 huben wrapper 均显式 HUBEN_SKIP_CDP_CHECK=1；此处默认也跳过，
  # 仅当显式 HUBEN_SKIP_CDP_CHECK=0 时才检查（保留向后兼容的应急入口）。
  # 端口优先从 FORWARD_BROWSER_CDP_URL 提取，其次从 state/huben_chrome_port 读取。
  if [[ "${HUBEN_SKIP_CDP_CHECK:-1}" == "0" ]]; then
    local cdp_url="${FORWARD_BROWSER_CDP_URL:-}"
    local cdp_port=""
    if [[ -n "$cdp_url" ]]; then
      cdp_port="$(echo "$cdp_url" | sed -E 's#^.*:([0-9]+)$#\1#')"
    fi
    if [[ -z "$cdp_port" ]]; then
      local state_file="${HERMES_HOME:-$HOME/.hermes}/state/huben_chrome_port"
      if [[ -f "$state_file" ]]; then
        cdp_port="$(cat "$state_file" 2>/dev/null | tr -d '[:space:]')"
      fi
    fi
    cdp_port="${cdp_port:-9230}"
    if ! lsof -i :"$cdp_port" >/dev/null 2>&1; then
      printf '%s\n' "[huben_health_check] WARN: CDP 端口 ${cdp_port} 未监听（浏览器 fallback 可能不可用；HTTP API 主路径不受影响）" >&2
    fi
  fi

  # 4. rate_state 距 last_success < 24h
  if [[ -z "${HUBEN_SKIP_RATE_CHECK:-}" ]]; then
    local rate_state="${HERMES_HOME:-$HOME/.hermes}/state/supremeformless/huben_forward_rate_state.json"
    if [[ -f "$rate_state" ]]; then
      local last_success_age
      last_success_age=$(python3 -c "
import json, sys, time
try:
    with open('$rate_state') as f:
        data = json.load(f)
    ts = data.get('last_success_at')
    if ts is None:
        sys.exit(0)
    if isinstance(ts, (int, float)):
        age = time.time() - float(ts)
    else:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
        age = (datetime.now(timezone.utc) - dt).total_seconds()
    print(int(age))
except Exception:
    pass
" 2>/dev/null || echo "")
      if [[ -n "$last_success_age" ]] && [[ "$last_success_age" -gt $(( 24 * 3600 )) ]]; then
        errors+=("rate_state last_success ${last_success_age}s 前 (>24h)")
      fi
    fi
  fi

  # Report
  if [[ ${#errors[@]} -gt 0 ]]; then
    echo "[huben_health_check] FAILED — ${#errors[@]} issue(s):" >&2
    local err
    for err in "${errors[@]}"; do
      echo "  - $err" >&2
    done
    exit 78  # EX_CONFIG
  fi

  echo "[huben_health_check] OK" >&2
}

_huben_health_check
