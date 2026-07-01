# opencli doctor 假阳性 — cron guard 中直连探针误报

> 2026-07-01 朱雀研究发现的模式：`opencli daemon status` 显示 connected 但 `opencli doctor` 持续失败。

## 现象

cron wrapper 的 chrome_guard 函数中：

```
[guard] 第1轮状态: Extension: connected (v1.0.21)
[guard] 扩展虽显示 connected 但 doctor 失败，继续修复
[guard] 第2轮状态: Extension: connected (v1.0.21)
[guard] 扩展虽显示 connected 但 doctor 失败，继续修复
[guard] 第3轮状态: Extension: connected (v1.0.21)
[guard] 扩展虽显示 connected 但 doctor 失败，继续修复
[guard] 所有修复尝试失败，继续执行（脚本会 graceful 降级）
```

**关键矛盾**：实际爬虫采集成功（ok=true, llm_ok=true, exit_code=0），但 guard 认为扩展异常。

## 根因

`opencli doctor` 和 `opencli daemon status` 的检查深度完全不同：

| 维度 | `daemon status` | `doctor` |
|------|-----------------|----------|
| 检查方式 | 一次 `GET /status` HTTP 请求 | ① GET /status + ② `BrowserBridge.connect()` + `page.evaluate('1+1')`（端到端实时 JS 执行）+ ③ 再次 GET /status 对比 |
| 超时 | 2 秒 | 8 秒（connectivity check） |
| exit_code | 0（正常） | **始终 0**（CLI 的 action handler 不设 `process.exitCode`） |
| 输出判断 | 只看 `status.extensionConnected` 布尔值 | 收集 issues 数组，渲染到 stdout |

### 因果链

```
cron 19:00 启动
→ 脚本强重启 Chrome 扩展（kill + opencli daemon restart）
→ 初始 status: Extension: disconnected（正常，刚重启）
→ guard 开始修复 → 休息 3+2+5=10 秒
→ 第1轮: daemon status 显示 "Extension: connected" ✓（扩展已重连）
→ 但 doctor 做 page.evaluate('1+1') 需要:
   connect() → bridge._ensureDaemon() → open browser tab → execute JS
   此过程扩展 Service Worker 刚从休眠恢复，
   8 秒超时不足以完成 CDP 连接 + evaluate
→ doctor exit_code=0，但输出含 "[FAIL] Connectivity: failed (timeout)"
→ guard 的 grep -qi "fail" 匹配到 → 判定 doctor 失败
→ 重复 3 轮，每轮 ~10 秒 → 总浪费 ~30 秒
→ 实际爬虫采集用 150s 脚本超时 + 30s 命令超时 + 4 次自动重试 → 采集成功
```

### 证据

1. doctor 源码：action handler 不设 exitCode，仅 `console.log(renderBrowserDoctorReport(report))`
2. doctor `checkConnectivity()`：8 秒超时，success = `page.evaluate('1+1')` 成功
3. guard 脚本：`test_result=$(opencli doctor 2>&1 || echo "doctor_failed")` — doctor exit=0，fallback 永不触发；仅靠 grep 匹配含 fail/error/disconnect 的行
4. 爬虫采集的 `sendCommandRaw`：maxRetries=4 × 500ms + 命令 timeout=30s

## 修复方案

**推荐**：在 chrome_guard 函数中去掉 `opencli doctor` 检查，仅凭 `opencli daemon status` 的 `Extension: connected` 判断。

**理由**：
- `daemon status` 读的是 daemon 自报告的 `extensionConnected` 布尔值（扩展心跳）
- 心跳正常 = 扩展已连接 = 采集能正常工作
- 扩展真断开时 status 会显示 disconnected，guard 仍会触发修复流程
- `doctor` 的端到端 JS 执行测试对于 cron guard 场景过重且过于敏感

**改动点**（每文件 2 处）：
1. 初始检查：替换 doctor 块为直接 return 0（`daemon status` 已确认 connected）
2. 修复循环内验证：替换 doctor 块为直接 return 0

**受影响的文件**：
- `scripts/cron/no_agent/retail-sentiment-a-share-1210.sh`
- `scripts/cron/no_agent/retail-sentiment-a-share-1700.sh`

## 适用场景

该模式出现在以下 cron job 的 chrome_guard 函数中：
- retail-sentiment-a-share-1210（午间）
- retail-sentiment-a-share-1700（晚间）

**注意**：如果其他 cron wrapper 也使用类似的 `opencli doctor` 检查，建议同步修改。
