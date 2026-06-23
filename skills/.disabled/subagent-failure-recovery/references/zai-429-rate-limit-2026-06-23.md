# zai 429 Rate Limit 实战（2026-06-23 持仓账务任务）

> Session-specific transcript。SKILL.md 案例 4 的详细支撑。
> 任务：11.88 融资买入 高测股份 49700股（T+0 部分回补）

## 时间线

| 步骤 | 时间 | 动作 | 结果 |
|---|---|---|---|
| 1 | 13:43 | 派 `hermes --profile qinglong chat -q "<brief>"` | zai 429 三次重试失败，0 tool calls 中断 |
| 2 | 13:44 | 试 `hermes --resume 20260623_140741_194c79 -p qinglong` | 非 TTY 退化为空 TUI（"qinglong ❯" 提示符，22s 退出，0 tool calls） |
| 3 | 13:45 | `sleep 30s` + 重新发起新 qinglong session | 等结果中 |

## 错误原文

```
⚠️ Rate limited — switching to fallback provider...
⏱️ Rate limited. Waiting 2.7s (attempt 2/3)...
⚠️  API call failed (attempt 2/3): RateLimitError [HTTP 429]
   🔌 Provider: zai  Model: glm-5.2
   🌐 Endpoint: https://api.z.ai/api/coding/paas/v4
   📝 Error: HTTP 429: The service may be temporarily overloaded, please try again later
   📋 Details: {'code': '1305', 'message': 'The service may be temporarily overloaded, please try again later'}

❌ Rate limited after 3 retries — HTTP 429: The service may be temporarily overloaded
Resume this session with:
  hermes --resume 20260623_140741_194c79 -p qinglong
Session:        20260623_140741_194c79
Duration:       1m 13s
Messages:       1 (1 user, 0 tool calls)
```

## Resume TUI 退化原文

```
Warning: Input is not a terminal (fd=0).
 ⚕ glm-5.2 │ ctx -- │ [░░░░░░░░░░] -- │ 23s │ ⏲ 0s 
───────────────────────────────────────────────────────────────────────
qinglong ❯ 
───────────────────────────────────────────────────────────────────────

Resume this session with:
  hermes --resume 20260623_140741_194c79 -p qinglong
Session:        20260623_140741_194c79
Duration:       22s
Messages:       1 (1 user, 0 tool calls)
```

## 关键判定

- **zai 429 ≠ token 耗尽**：是 provider 临时过载，不是 subagent 逻辑问题
- **resume 在 non-TTY 退化**：`hermes --resume` 设计为 interactive TUI 续接，background + 非 TTY 输入会变空 TUI 闲退
- **新 session 必胜**：等 30-60s + `hermes --profile qinglong chat -q "..."` 新 session 通常能跑通（zai 限流是短窗口）

## 关联 Pitfall

- `supremeformless-portfolio-pool` §"Pitfall 6 — zai provider 429 rate limit 兜底"（如该 skill 在 default profile 可访问）—— 含同主题 brief 模板

## 相关 user memory（已记）

"**持仓操作简化（2026-06-23 主公确立）**：直接派青龙处理，不走朱雀方案；同日同标的同 trade_type 多笔 trade_time 默认 10:00:00（主公未指定时不再询问）。"
