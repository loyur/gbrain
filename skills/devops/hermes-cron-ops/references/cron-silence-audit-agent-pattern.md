# Agent Cron 静默合规审核与修复

## 背景

主公铁律：**全部 cron 必须静默执行，只有出错才通知。**

no_agent 脚本天然合规（stdout 空=静默，非空=推送）。但 **agent cron（无 no_agent 标志的 LLM 驱动任务）** 每次运行都会产生 LLM 输出，即使 prompt 写了"成功：静默"，LLM 也不保证零输出。

## 审核流程（2026-07-08 实战验证）

### 第 1 步：拉全量 cron 列表

```bash
cronjob action=list
```

### 第 2 步：筛选非合规 job

遍历结果，标记两类：
- **A 类（no_agent=true）**：天然合规，跳过
- **B 类（无 no_agent 标志）**：agent 驱动，需审核

### 第 3 步：分诊

| 类型 | 判断 | 修复方案 |
|------|------|---------|
| **B1 — 有 script 的 agent cron**（创建时传了 script 但漏设 no_agent） | `prompt_preview` 含 "no-agent script: ..." 说明意图是 no_agent | `cronjob action=update` 补设 no_agent=true，删 enabled_toolsets 等多余字段 |
| **B2 — 无 script 的 agent cron**（纯 LLM 驱动，需推理） | `deliver` 当前为 "feishu" 或 "origin" | `cronjob action=update` 改 `deliver="local"`（成功输出存本地，不推飞书） |
| **B3 — 无 script + 无静默 prompt** | prompt 不含"成功静默"指令 | `cronjob action=update` 改 deliver=local + prompt 头部加静默规则 |

### 第 4 步：修改（通过 cronjob API，不动 jobs.json）

```bash
# B1 模式：补设 no_agent
cronjob action=update job_id="<id>" no_agent=true script="<path>" deliver="feishu"

# B2 模式：改 deliver
cronjob action=update job_id="<id>" deliver="local"

# B3 模式：改 deliver + 加 prompt
cronjob action=update job_id="<id>" deliver="local" prompt="【通知规则】成功：静默，不输出任何内容。失败：输出错误摘要。\n\n<原有功能指令>"
```

### 第 5 步：验证

```bash
cronjob action=list | grep -A 20 "<job_id>"
# 检查 deliver、no_agent、enabled_toolsets 等字段是否正确
```

### 第 6 步：产物

cron 配置是 Hermes 运行时状态（`jobs.json` 不在 git 管理），无需 review gate 和 commit。

## 实战案例（2026-07-08：6 个违规 agent cron）

| # | job_id | 发现类型 | 根因 | 修复 |
|---|--------|---------|------|------|
| 1 | `4ea7577b` | B1 | H4 优化时漏设 no_agent | 补 no_agent=true，删 enabled_toolsets |
| 2 | `4b40b2df3c12` | B1 | H1 新建 cron 漏设 no_agent | 补 no_agent=true，补 script 路径 |
| 3 | `a8fc70e87d0d` | B2 | 评分效果验证，prompt 有静默但不保证 | deliver feishu → local |
| 4 | `9d76dc1a74b2` | B2 | wiki-review-notify，prompt 有静默但不保证 | deliver feishu → local |
| 5 | `14431a9b076d` | B2 | 读书笔记，prompt 有静默但不保证 | deliver feishu → local |
| 6 | `44239524` | B3 | 白虎代码审查，无静默指令+每轮产出报告 | deliver feishu → local + 加静默 prompt |

## 关键认知

### Agent cron 的静默不可靠

仅靠 prompt 写"成功：静默"不够。LLM 始终可能产生输出（如思维链残留、空响应时意外输出）。**正确方案**是改 `deliver=local`，这样成功输出只落到本地日志，只有异常（exit 非零 + stdout 非空）才会被 scheduler 推送。

### 新建 cron 的铁律

任何时候新建 cron，必须确认：
1. 如果功能可用 bash/Python 脚本实现 → 用 `no_agent=true` + `script=<路径>`
2. 如果必须 LLM 推理 → `deliver="local"` + 头部加静默规则
3. 创建后用 `cronjob action=list` 验证 `"no_agent": true` 或 `"deliver": "local"` 已生效

### 与全局政策的关系

本审核是 [全局政策：成功静默] 的**定期复核**环节，不是替代一次性改写。因为：
- 新 cron 随时被创建（可能漏设静默）
- 旧 cron 的 prompt/schedule 可能被修改（静默指令被覆盖）
- Agent cron 的 prompt 静默机制需要持续确认 deliver 是否正确

建议每 1-2 个月做一次全量 cron 静默合规扫查。
