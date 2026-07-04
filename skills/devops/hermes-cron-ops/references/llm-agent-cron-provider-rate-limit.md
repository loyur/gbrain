# LLM-Driven Cron 失败：Provider 速率限制诊断

## 问题模式

LLM-driven cron job（`no_agent=false`，默认）在 agent 启动阶段失败，cron output 显示：

```
RuntimeError: HTTP 429: 您的账户已达到速率限制，请您控制请求频率
```

或：

```
provider rate limit. Fallback chain was exhausted or unavailable.
```

**关键认知**：这是 LLM provider 层面的失败，不是被检查目标服务的失败。agent 在启动第一轮 LLM 调用时就触发了 provider 限流，**从未执行到 cron prompt 中的任何检查逻辑**。

## "Provider" 歧义诊断

"provider rate limit" 中的 "provider" 容易误导。可能是以下之一的限流：

| 实际限流方 | 判断方法 | 示例 |
|---|---|---|
| **LLM provider**（运行 cron agent 的模型 API） | 查 cron output 是否只有 `HTTP 429` 无实际检查结果输出；直接 MCP 调目标服务确认正常 | opencode-go / deepseek / zai 端返回 429 |
| **目标 MCP / 被检查服务** | 如果 cron output 有部分检查结果（如 `gbrain 查询 ✅` 后某步报 429），说明已启动但后续受限 | Rainevo MCP / gbrain / 外部 API |

**诊断步骤**：

1. 读 cron output `~/.hermes/cron/output/<job_id>/<latest>.md` — 有实际检查内容 → 目标服务限流；只有 Error 无 Response → LLM provider 限流
2. 直接调用目标服务的 MCP 工具（如 `mcp_rainevo_get_brain_identity`）确认服务可用
3. `curl` provider endpoint 看是否可达（见下文）
4. 检查 `~/.hermes/logs/gateway.log` 中是否有 `RateLimitError [HTTP 429]` 记录

## 诊断命令

```bash
# 1. provider endpoint 可达性
curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 https://opencode.ai/zen/go/v1  # opencode-go
curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 https://open.bigmodel.cn/api/coding/paas/v4  # zai

# 2. gateway 日志中 rate limit 痕迹
grep -i '429\|rate.limit\|RateLimitError\|fallback.*exhaust' ~/.hermes/logs/gateway.log | tail -10

# 3. 目标服务健康直测（Rainevo MCP 示例）
# 通过 MCP 工具直接调用 — 如果成功，说明 cron 失败是 LLM provider 问题而非目标服务问题
```

## 常见原因

- **opencode-go（deepseek-v4-flash）**：账户级请求频率(QPS)限制或每日配额(TPD)用尽。通常 1-5 分钟后自恢复。
- **zai（glm-5-turbo）**：coding plan 的速率限制或并发限制。返回 429 或是 1113（后者是配错，见 `references/zai-glm-endpoint-trap.md`）。
- **两个 provider 同时受限**：早高峰（09:00-10:00）多个 cron 并发时常见。fallback chain 耗尽导致"无可用 provider"。

## 修复方案

### A. 不动（推荐 — 偶发情况）

LLM provider 429 是弹性限流，下次调度窗口（1 tick 后）通常会自恢复。只做汇报，不干预。

### B. 转为 no_agent 脚本（如果检查逻辑不需要 LLM）

如果 cron prompt 只包含 shell 命令（`gbrain_exec.sh`、`grep`、`ls`）不需要 LLM 推理，直接转为 `no_agent=true`：

```bash
cronjob action=update job_id=<id> no_agent=true script=cron/no_agent/xxx.sh prompt=""
```

注意转换后需验证 `"no_agent": true` 字段已持久化。

### C. 指定替代 provider/model

给 cron job 单独指定一个不会跟主会话抢配额的 provider：

```bash
cronjob action=update job_id=<id> \
  model.provider=zai model.model=glm-5-turbo
```

或指定 opencode-go 的另一个模型（如 `kimi-k2.7-code`，如果配额独立）。

## 与 no_agent 脚本失败的区别

| 维度 | LLM-driven agent 失败 | no_agent 脚本失败 |
|---|---|---|
| cron output 内容 | 只有 Error 头 + HTTP 429，无检查结果 | 有 exit_code、output_tail、实际错误信息 |
| 问题层 | 网关层 — provider chain 不可用 | 执行层 — 脚本异常退出 |
| 恢复方式 | 自动恢复（下一个 tick / 换 model） | 需手动补跑或修复问题 |
| 目标服务状态 | 目标服务（如 Rainevo）通常正常 | 目标服务可能异常 |

## 案例：rainevo-provider-full-check (d9ff8cf23b33)

**时间**：2026-06-29 09:03（工作日 09:00 窗口）
**错误**：`HTTP 429: 您的账户已达到速率限制，请您控制请求频率`
**诊断结果**：
- Rainevo MCP 正常（直调 `get_brain_identity` 返回 brain 0.42.53.0，3554 pages）
- opencode-go endpoint 可达（HTTP 200）
- 结论：opencode-go/deepseek-v4-flash 账户早上 09:00 限流，fallback zai 也受限 → 无可用 provider
- 处理：不动，下次 tick 自恢复
