# GLM Router Proxy — RemoteDisconnected 诊断

> 2026-07-04 实战 | 每日信息汇总-evening compile 失败

## 现象

```
zai/glm-5-turbo failed: local provider failed; falling back:
RemoteDisconnected: Remote end closed connection without response
```

- cron 正常完成（exit 0），但 compile 步骤报 RC=1
- deepseek_audit 也因源头数据不完整被 blocking
- 代理日志在该时间窗口没有对应请求记录

## 分诊流程（5 步）

```bash
# 1. 确认代理进程存活
ps aux | grep glm_router | grep -v grep

# 2. 确认监听
lsof -i :8888 2>/dev/null

# 3. 健康检查
curl -s --connect-timeout 5 http://127.0.0.1:8888/healthz
# 期望: {"status": "ok"}

# 4. 代理日志 — 检查失败时间窗口
grep "2026-07-04 20:3[0-5]" ~/.hermes/logs/glm_router.log
# RemoteDisconnected 的特征：失败时间窗口内没有对应请求的日志行
# 因为连接在 proxy 的 request logging 之前就被上游 RST 了

# 5. 直测 API（确认 proxy 当前可用）
curl -s --max-time 60 http://127.0.0.1:8888/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"glm-5-turbo","messages":[{"role":"user","content":"回复OK"}],"max_tokens":64}'
# 期望: {"choices":[{"message":{"content":"OK"}}], ...}
```

## 判断标准

| 发现 | 判断 | 操作 |
|------|------|------|
| 4 检查通过 + 5 成功 | 瞬态上游 RST | 直接补跑 |
| 1 或 2 失败 | proxy 已死 | `python3 scripts/glm_router_proxy.py --port 8888 --healthz` |
| 3 失败但 1+2 正常 | proxy 死锁 | kill + 重启 |
| 4 有大量 (35-60s) 延时请求 | proxy 积压 | 同样补跑即可（上游慢但没断） |

## 2026-07-04 案例

- **时间段**: 20:30~20:33（每日信息汇总 compile）+ 21:13（重跑）
- **代理日志**: 20:25:33 (200, 24.57s) 和 20:35:38 (200, 19.45s) 都成功 — 中间 20:30~20:33 无日志
- **连续失败**: 两次跑（20:33 + 21:13）都报同一错误
- **恢复**: 21:16 直测成功 (200, 3.34s) — 补跑即过
- **根因**: zai 上游 API 的 TCP 连接重置，proxy 的 25s 超时+429 fallback 未覆盖此场景
