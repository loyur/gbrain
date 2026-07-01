# 2026-06-30: review 时序对齐 — subagent 自主 commit 与主公"review后commit"期望

## 背景

主公在 Feishu 中回复"review后commit"（对朱雀方案的回复），但 concurrent subagent session 已自主完成 review_gate + commit。主公的期望是 review 在 commit 之前，且由大象本人（或显式可见地）走完 review 流程。

## 教训

- 即使子任务 pipeline 内已跑 review_gate，主公仍期望**自己能看到 review 通过后才 commit**
- 子任务的 autonomous commit 对主公可能是不可见的（异步后台进程）
- 解决方案：主公回复"同意/好/确认"后，**等子任务通知回到会话 + 确认 review 结果后**再允许子任务 commit，或在 brief 中显式声明「review_gate PASS 后等待主公确认再 commit」

## 派工 brief 建议

高后果/账务核心任务，brief 验收段加：

> **Commit 前 gate**：子任务 review_gate PASS 后，**不自动 commit**，回传 review verdict 给大象确认。大象发"commit"再手动 commit。

低风险任务可维持现状（review_gate PASS 后自动 commit）。
