# Zhuque Dispatch via delegate_task (2026-06-28 验证)

> 背景：朱雀使用 openai-codex OAuth 认证（gpt-5.5 high reasoning），终端 background/foreground dispatch 均不可靠。
> 2026-06-28 Hermes MoA 2.0 研究任务验证了更可靠的 `delegate_task` 替代方案。

## 验证记录

| 派工方式 | 耗时 | 结果 |
|----------|------|------|
| `terminal(background=true, notify_on_complete=true)` | ~2s | ❌ 进程消失无输出（OAuth 后台认证失败） |
| `terminal` foreground timeout=300s | 300s | ❌ 超时 |
| `terminal` foreground timeout=600s | 600s | ❌ 超时 |
| `delegate_task` | **154s** | ✅ 完整 report（13 次 tool call，含 web_extract ×2, read_file ×6, web_search ×3, write_file ×1） |

## 根因

- `openai-codex` provider 走 OAuth 交互认证——`terminal(background=true)` 在后台进程中没有 TTY 或浏览器可用，认证静默失败，进程直接退出
- `terminal` foreground 超时是因为 gpt-5.5 high reasoning + 多轮 web_search/web_extract 总耗时超 10 分钟，超出 terminal 最大 timeout
- `delegate_task` 的 child agent 继承 parent session 的认证上下文，OAuth token 已就绪，不依赖终端交互

## 何时弃 terminal 走 delegate_task

| 条件 | 推荐方式 |
|------|---------|
| 目标 profile 用 OAuth provider（openai-codex 等） | delegate_task |
| 研究/分析任务预期 > 5 分钟 | delegate_task |
| 需要多次 web_search + 外部读取 | delegate_task |
| 短任务、执行类（CLI 命令、git、cron） | terminal 正常 |
| 目标 profile 用 key-based provider（deepseek、zai） | terminal 可用 |

## 注意事项

- `delegate_task` 的 child agent 没有 memory 和当前会话上下文——必须在 `context` 字段传全量背景信息
- 任务语言偏好（中文/英文）也要在 context 中显式说明
- child agent 的 summary 是自述（self-report），对外部副作用的操作需大象自行验证
- `delegate_task` 运行在 parent session 的 timeout 内——如果 parent 被中断，child 也会中断
