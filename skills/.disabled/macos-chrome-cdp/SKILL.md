---
name: macos-chrome-cdp
description: Provision, verify, and troubleshoot Chrome instances with remote debugging (CDP) on macOS for Hermes automation (huben-forward, notebooklm, xueqiu crawler, etc.)
brain_first: false
---

# macOS Chrome CDP Provision

Provision a persistent Chrome instance with `--remote-debugging-port` on macOS for browser-based automation fallback.

## When to Use

- Setting up CDP for a new automation component (huben, notebooklm, xueqiu)
- CDP port 9230/9223 not listening after reboot
- Health check shows CDP port unavailable
- Need to verify browser-based fallback works

## Architecture

```
┌─────────────────────────────────────────────────┐
│  Hermes automation (huben, notebooklm, etc.)    │
│  → FORWARD_BROWSER_CDP_URL=http://127.0.0.1:9230│
└──────────────┬──────────────────────────────────┘
               │ CDP (Chrome DevTools Protocol)
               ▼
┌─────────────────────────────────────────────────┐
│  macOS Chrome instance                           │
│  port=9230  profile=.../fixed-login              │
│  → launched via launchd at login                 │
└─────────────────────────────────────────────────┘
```

## Port Resolution (Centralized State File)

**Priority chain** (all components should follow this):
1. Environment variable (`FORWARD_BROWSER_CDP_URL`)
2. State file (`~/.hermes/state/huben_chrome_port`) — written by startup script
3. Default (9230 for huben, 9223 for xueqiu/notebooklm)

**Why a state file:** Chrome may land on a different port if 9230 is busy. The startup script (`scripts/huben_start_chrome.sh`) writes the actual port to `state/huben_chrome_port`, and all consumers read from there.

**Startup script usage:**
```bash
bash ~/.hermes/scripts/huben_start_chrome.sh
# Output: FORWARD_BROWSER_CDP_URL=http://127.0.0.1:9230
# Writes: ~/.hermes/state/huben_chrome_port
```

The script:
- Kills zombie Chrome instances with the target profile
- Finds the next available port (starts from 9230, auto-increments)
- Launches Chrome with CDP via `open -na`
- Waits for CDP to respond, writes port to state file
- Outputs the CDP URL for immediate use

**Bash pattern for reading the state file in consumer scripts:**
```bash
if [[ -z "${FORWARD_BROWSER_CDP_URL:-}" ]]; then
  state_file="${HERMES_HOME:-$HOME/.hermes}/state/huben_chrome_port"
  if [[ -f "$state_file" ]]; then
    cdp_port="$(cat "$state_file" | tr -d '[:space:]')"
    if [[ -n "$cdp_port" ]]; then
      export FORWARD_BROWSER_CDP_URL="http://127.0.0.1:${cdp_port}"
    fi
  fi
fi
export FORWARD_BROWSER_CDP_URL="${FORWARD_BROWSER_CDP_URL:-http://127.0.0.1:9230}"
```

## Port Conventions

| Component | CDP Port | Env Var | Default in Code |
|-----------|----------|---------|-----------------|
| huben-forward | 9230 | `FORWARD_BROWSER_CDP_URL` | `http://127.0.0.1:9230` |
| xueqiu-cdp | 9223 | `XUEQIU_CHROME_PORT` | 9223 |
| notebooklm | 9223 | varies | 9223 |

**Rule:** Never hardcode CDP ports in health checks or scripts. Always read from the relevant env var and fall back to a reasonable default.

## Launchd Plist (Preferred — Persists Across Reboots)

**Recommended: use the startup wrapper script** (handles zombie cleanup, port discovery):

Create `~/Library/LaunchAgents/com.hermes.<name>-cdp.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.hermes.huben-cdp</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>/Users/loyuruan/.hermes/scripts/huben_start_chrome.sh</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <false/>
    <key>StandardOutPath</key>
    <string>/Users/loyuruan/.hermes/logs/supremeformless/huben-cdp-stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/loyuruan/.hermes/logs/supremeformless/huben-cdp-stderr.log</string>
</dict>
</plist>
```

**Legacy plist** (direct Chrome launch — works but may produce zombie on restart):

```xml
<dict>
    <key>ProgramArguments</key>
    <array>
        <string>/Applications/Google Chrome.app/Contents/MacOS/Google Chrome</string>
        <string>--remote-debugging-address=127.0.0.1</string>
        <string>--remote-debugging-port=9230</string>
        <string>--user-data-dir=/Users/loyuruan/.hermes/browser_profiles/fixed-login</string>
        <string>--no-first-run</string>
        <string>--no-default-browser-check</string>
        <string>https://wx.zsxq.com/dweb2/index/group/48884148284128</string>
    </array>
</dict>
```

Load:
```bash
launchctl load ~/Library/LaunchAgents/com.hermes.<name>-cdp.plist
```

Unload:
```bash
launchctl unload ~/Library/LaunchAgents/com.hermes.<name>-cdp.plist
```

## Manual Startup (One-Time)

```bash
open -na 'Google Chrome' --args \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9230 \
  --user-data-dir=/Users/loyuruan/.hermes/browser_profiles/fixed-login \
  --no-first-run --no-default-browser-check \
  'https://wx.zsxq.com/dweb2/index/group/48884148284128'
```

## Verification

```bash
# 1. Port listening
lsof -i :9230 -P -n

# 2. CDP responding
curl -s http://127.0.0.1:9230/json/version

# 3. Pages/tabs open
curl -s http://127.0.0.1:9230/json | python3 -c "
import json,sys
pages = json.load(sys.stdin)
for p in pages:
    print(f'{p.get(\"title\",\"\")[:60]} | {p.get(\"url\",\"\")[:80]}')
"

# 4. Integration — run huben health check
bash ~/.hermes/scripts/cron/lib/huben_health_check.sh
```

## Pitfalls

### 1. Zombie Chrome Process (RSS=32)
Launching Chrome from Hermes terminal background or `subprocess.Popen` on macOS often results in a stuck process (`RSS=32`, port not listening). This is a macOS GUI sandbox limitation — non-interactive contexts cannot start GUI Chrome reliably.

**Fix:** Use launchd plist (auto-start at login) or ask user to run `open -na` manually. Do NOT retry with `open -n -a` or Python subprocess — all produce the same zombie.

### 2. Profile Lock Contention
If Chrome crashes, the user data dir may retain `SingletonLock`/`SingletonSocket` files that prevent a new instance from starting.

**Fix:** Remove lock files before restart:
```bash
rm -f /Users/loyuruan/.hermes/browser_profiles/<name>/Singleton*
```

### 3. Port Already in Use
If another Chrome instance is already bound to the port, the new one will silently fail.

**Fix:** Check with `lsof -i :<port>` and kill the old instance first.

### 5. Background Process Launch on macOS
`background=true` in Hermes terminal or `subprocess.Popen` for Chrome directly gives `exit 127` (command not found in background shell). Even when the binary path is absolute, the non-interactive context produces a zombie (`RSS=32`, port not listening).

**Fix:** Always use `open -na 'Google Chrome' --args ...` for GUI Chrome, or launchd plist for auto-start at login. Do NOT use `nohup`, `&`, `launchctl submit`, or Python subprocess to start GUI Chrome.

### 6. Stale launchd Jobs from Failed Launches
After a failed `launchctl submit`, the job remains registered even though Chrome is a zombie. This blocks a clean restart.

**Fix:** Check and remove the stale job first:
```bash
launchctl list | grep com.hermes
launchctl remove com.hermes.<name>-cdp
```

### 7. Hardcoded Port in Health Checks
All health checks and integration scripts must read CDP ports from env vars or the state file. Never use `lsof -i :9223` or any other hardcoded port — the Chrome instance may be on a different port after reboot or port conflict.

### 8. Headless vs GUI
Headless Chrome (`--headless`) CAN be started from Hermes terminal, but it doesn't maintain a persistent session across restarts. For long-running CDP, use the GUI instance with launchd.

## Configuration Best Practice

- CDP ports and URLs MUST be read from environment variables, not hardcoded
- Each component exports its own CDP URL env var with a sensible default
- Health checks should extract ports from the same env vars to stay consistent
- Example pattern (bash):
  ```bash
  cdp_url="${FORWARD_BROWSER_CDP_URL:-http://127.0.0.1:9230}"
  cdp_port="$(echo "$cdp_url" | sed -E 's#^.*:([0-9]+)$#\1#')"
  lsof -i :"$cdp_port"
  ```
