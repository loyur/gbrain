# 27B Broken pipe 根因与 delegate_task 验证执行路径

> 2026-06-18 实战沉淀

## 背景

2026-06-18 auto-evolution cron（05:00）失败，qingshe_raw.log 仅 56 字节：`API call failed after 3 retries: [Errno 32] Broken pipe`。通常诊断为"27B 未启动"，但即使在手动启动 27B 后，dispatcher 触发 qingshe 仍可复现 Broken pipe（27B 在线状态下第二次 pre-warm 后重试仍超时）。

## 根因分层

### Layer 1：不是 cron，也不是 provider/key/permission
cron 正常触发；qingshe profile 配置可读；git/review_gate 在手动跑中成功。问题在 qingshe 进程与 27B API 的运行时连接稳定性。

### Layer 2：Broken pipe 来源
`API call failed after 3 retries` 是 Hermes conversation_loop.py 的用户态最终响应文本，不是 bash stdout pipe 断裂。真正失败点在 qingshe 调本地 OpenAI-compatible endpoint 时。

### Layer 3：27B 在线仍复发的原因（核心发现）
27B llama-server 带 `--sleep-idle-seconds 300`。auto-evolution 一个候选回合包含：

1. 读文件/查 trace
2. 生成 patch 或方案
3. 跑 baseline/eval
4. 写 trace/log
5. 跑 fresh verification
6. 跑 scripts/review_gate.sh
7. git commit / show / status
8. 写 wiki / index

这些步骤中可能超过 5 分钟没有模型调用。llama-server 进入 sleep 状态，qingshe 进程内的 httpx keep-alive 连接变 stale。下一次模型调用复用旧连接时，客户端写请求触发 `Errno 32 Broken pipe`。

**dispatcher 的 pre-warm 只保护第一跳（qingshe 启动时），不保护长任务中后段的模型调用。**

### Layer 4：dispatcher timeout 漏洞
- 初次调用有 `run_qingshe_with_timeout`（600s timeout）
- SIGKILL retry 和 Broken pipe retry 仍用裸 `$()` 调用，未套 timeout helper
- 600s 对含 review_gate + git + trace/wiki + 可能一次 retry 的完整流程偏紧

### Layer 5：post-processing 依赖 baihu 翻译扩大故障面
dispatcher 在 qingshe 完成后又调 `hermes --profile baihu` 翻译，引入第二个 profile 启动成本和 LLM 调用风险。

## 已验证的可靠路径：delegate_task

2026-06-18 通过 `delegate_task` 直跑 3 轮 manual_multi_round，全部成功：

| 轮次 | 目标 | Commit |
|---|---|---|
| 1 | auto-evolution SKILL.md token reduction | `298b69ea` |
| 2 | rules/gates.md 自检块去重 | `e67d0d2a` |
| 3 | rules/routing.md 冗余剪枝 | `a0a426c9` |

验证流程全部走完：三段评测 + fresh verification + `scripts/review_gate.sh --uncommitted` + commit + wiki record。

**优点：**
- 完全绕过 dispatcher → qingshe CLI 长链
- 使用主会话的 LLM provider，不受 27B sleep idle 影响
- 无 post-processing 翻译依赖
- 可直接执行完整 review_gate + commit + wiki 流程

**约束：**
- 只在主会话（大象）有 execution tools 时可用
- cron 自然触发的 no_agent 模式无法使用 delegate_task

## 适用场景

| 场景 | 推荐路径 | 理由 |
|---|---|---|
| Cron 每日 05:00 自然触发 | dispatcher → qingshe（需方案 A 加固） | cron no_agent 模式无法 delegate |
| 主公手动要求跑多次 | delegate_task（直接派） | 已验证可靠，绕过 dispatcher 问题 |
| 调试/排查 dispatcher 问题 | delegate_task | 分离执行问题与 dispatcher 问题 |
