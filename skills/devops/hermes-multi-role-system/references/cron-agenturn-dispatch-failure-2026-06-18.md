# agentTurn Cron Dispatch Failure: 空 HERMES_CRON_JOB 诊断

> 2026-06-18 21:30 CST 实战：`a8fc70e87d0d`（评分效果验证-闭环）调度到 default profile 而非目标 qingshe profile。

## 场景

cron job 配置：
- job_id: `a8fc70e87d0d`
- name: 评分效果验证-闭环
- agentId: `qingshe`（目标 profile）
- schedule: `30 21 * * 1-5`（工作日 21:30 CST）
- payload.kind: `agentTurn`
- last_run_at: `2026-06-17T21:30:47`（周三）
- next_run_at: `2026-06-19T21:30`（周五）—— 跳过周四

实际结果：2026-06-18 21:30（周四）session 启动但所有 CRON env 变量为空，落在 default profile。

## 诊断过程

### 步骤 1：检查环境变量

所有 HERMES_CRON_* 环境变量为空。这是异常信号——即使没有 job ID env，其他 CRON 变量也应被设置以指示 cron 上下文。

### 步骤 2：jobs.json 调度匹配

当前时间 `2026-06-18 21:30 CST`（周四，工作日），匹配 job `a8fc70e87d0d`（评分效果验证-闭环）：
- schedule: `30 21 * * 1-5`
- agentId: `qingshe`（非 main）
- payload.kind: `agentTurn`
- last_status: "ok"（周三执行正常）
- next_run_at: `2026-06-19T21:30`—— 跳过周四

### 步骤 3：output 目录验证

`cron/output/a8fc70e87d0d/` 最新文件为 `2026-06-17_21-30-47.md`（周三），无周四文件。

### 步骤 4：根因定位

scheduler 固定加载 default `config.yaml`（scheduler.py L1582-L1588），不读取 `agentId` 字段。`agentTurn` job 无论设什么 `agentId` 都始终在 main profile 运行。本 case 中 dispatch 失败后 session 启动但无 job context。

## 根因

Hermes cron scheduler 的 `run_job()` 固定加载 main/default config。`job.get("agentId")` 在整个 scheduler LLM agent 路径中从未用于 profile 切换。详见 `hermes-multi-role-system/SKILL.md` §"⚠️ Cron agentId 路由陷阱"。

## 处理建议

| 方案 | 适合 | 操作 |
|------|------|------|
| A. 转 no_agent | 纯脚本 job（无 LLM 推理） | `payload.kind: "noAgentScript"` |
| B. 手动补跑 | 恢复型，主公立即需要结果 | `hermes --profile qingshe chat -q "$(cat /tmp/brief.md)"` |
| C. 接受跳过 | 非关键任务 | 等下次 schedule 自然触发 |
