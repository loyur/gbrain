# Huben-Forward Cookie Expiry False Positive — 2026-06-18

> **Update (commit 531098f1)**: `huben_health_check.sh` now **auto-refreshes cookies** when mtime > 4 days (via `browser_cookie3` from Chrome). This false-positive error should no longer occur. If you still see it, browser_cookie3 is likely unavailable or Chrome isn't logged into zsxq. The manual fix below remains as a fallback reference.

## 症状

`huben-forward-regular` cron job failed with:
```
[huben_health_check] FAILED — 1 issue(s):
- cookies 已过期 432056s (>432000s): /Users/loyuruan/.config/zsxq_cookies.json
```

## 根因

health check 检查 `~/.config/zsxq_cookies.json` 的文件 mtime 是否在 5 天内（5 × 86400s = 432000s）。
mtime 超期 → exit 78，转发生效前就退出。**文件 mtime 旧 ≠ token 实际失效**——token 可能仍然有效。

## 鉴别流程

```bash
# 1. 确认错误类型
# 如果是 cookie 过期 => 走下方修复
# 如果是 rate_state / zsxq-cli 不在 PATH => 需青龙/朱雀

# 2. 验证 token 实际是否有效
token=$(python3 -c "import json; print(json.load(open('$HOME/.config/zsxq_cookies.json'))['zsxq_access_token'])")
curl -sS -m 5 "https://api.zsxq.com/v2/users/self" \
  -H "Cookie: zsxq_access_token=${token};" \
  -o /dev/null -w "HTTP %{http_code}"
# HTTP 200 = token 仍有效，false positive
# HTTP 401 = token 真过期
```

## 修复

### Case A: False positive（HTTP 200）

Token 仍有效，仅文件 mtime 触发硬上限。两步修复：

```bash
# 1. 从 Chrome 提取 cookie
python3 -c "
import browser_cookie3, os, json, datetime
from pathlib import Path
cj = browser_cookie3.chrome(
    cookie_file=os.path.expanduser('~/Library/Application Support/Google/Chrome/Default/Cookies')
)
cookies = {c.name: c.value for c in cj if 'zsxq.com' in c.domain and c.value}
now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%dT%H:%M:%S+08:00')
cookies['domain'] = '.zsxq.com'
cookies['updated_at'] = now
cookies['source'] = 'chrome_browser_cookie3_extraction'
Path(os.path.expanduser('~/.config/zsxq_cookies.json')).write_text(json.dumps(cookies, indent=2))
"

# 2. 验证 health check 通过
bash ~/.hermes/scripts/cron/lib/huben_health_check.sh 2>&1
# 期望: [huben_health_check] OK
```

3. 等待下次 cron 自然触发（`cronjob list` 看 `next_run_at`），无需手动补跑。

### Case B: Token 真过期（HTTP 401）

需要主公手动在 Chrome 登录 `wx.zsxq.com` → 确认可以发帖 → 然后运行上述提取脚本。

## 提取工具

`browser-cookie3` 库：从 Chrome SQLite Cookie 库解密提取（macOS Keychain 支持）。
- 安装：`pip3 install browser-cookie3`
- 路径：macOS Chrome Cookie 库位于 `~/Library/Application Support/Google/Chrome/Default/Cookies`
