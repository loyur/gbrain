# 虎贲发帖 CDP 浏览器通道模式（2026-06-16）

## 背景

`forward_zsjx_to_huben.py` 的 BrowserSession 在 Playwright 启动时走双路径：

1. **首选**：`connect_over_cdp(cdp_url)` — 连接已有的浏览器实例（CDP 端口）
2. **fallback**：`launch_persistent_context(headless=True)` — 自启 headless Chrome

自启 headless 在 2026-06-16 连续超时 180s（`TimeoutError: BrowserType.launch_persistent_context: Timeout 180000ms exceeded`），原因可能：Chrome profile 锁 / 资源不足 / macOS 限制。

## 修复

**端口从 9223 改为 9230**，连接主公常驻浏览器（手动启动，`--remote-debugging-port=9230`）。

### 持久化改动

`run_forward_zsjx.sh` 第 17-19 行：

```bash
# ── CDP 通道：连接主公常驻浏览器（固定 9230 端口）──
export FORWARD_BROWSER_CDP_URL="${FORWARD_BROWSER_CDP_URL:-http://127.0.0.1:9230}"
```

### 浏览器启动命令

```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9230 \
  --user-data-dir=/Users/loyuruan/.hermes/browser_profiles/fixed-login \
  --no-first-run \
  --no-default-browser-check
```

## 工作原理

脚本 `_start()` 第 205-210 行：

```python
# 先尝试连接已有浏览器
self._browser = self._playwright.chromium.connect_over_cdp(self._cdp_url)
self._connected_cdp = True
# 取第一个 context（用户的当前标签页）
self._context = self._browser.contexts[0]
```

连接成功后，脚本注入 zsxq token cookie，即可发帖。

## 运维约束

- **浏览器必须常驻**（关闭则 cron 失败）
- **重启命令**同上（用户手动敲，不设 launchd，用户偏好）
- **健康检查**：`huben_health_check.sh` 对 9223 的 WARN 是软警告（不 fail），当前是噪声可忽略
- **扩展复用**：后续需要浏览器/CDP 通道的脚本（散户情绪等），直接设 `FORWARD_BROWSER_CDP_URL=http://127.0.0.1:9230`
- **脚本默认端口改后**：`forward_zsjx_to_huben.py` 第 165 行的默认 9223 由 `run_forward_zsjx.sh` 的环境变量覆盖

## Pitfall 相关

- **Pitfall 52**（CDP 阻塞项违反"先朱雀后选项"）：本案中主公直接说"做持久化" → 绕过（主公已决策不派朱雀）。确认主公明确指令时可直做。
