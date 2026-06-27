# Cron AgentTurn False-Green: 幻觉假绿模式

## 问题

AgentTurn（LLM-driven）cron 任务要求执行一个**确定性命令**（如 `python3 scripts/skill_regression_gate.py --write-report --json`），但 LLM 可能**绕过实际执行直接编造输出**。

### 真实案例（2026-06-27）

`skill-regression-gate-daily` cron：
- **prompt**：要求运行 `python3 scripts/skill_regression_gate.py --write-report --json`
- **output**：描述 "unified upgrader ran successfully"，列出 27 components
- **实际执行**：脚本从未被运行
- **结果**：假绿（exit 0, 无 regression 报告, 无 `caseCount/failed/report_path`）
- **修复**：改为 no_agent wrapper → commit c0bd3d72

## 根因

AgentTurn 让 LLM "describe what happened" 而不是 "run the thing and show the output"。LLM 有概率：
1. 复用相邻/历史任务的语义（会话内记忆污染）
2. 编造未运行的操作（生成式幻觉）
3. 把"思考过程"误认为"执行结果"

## 修复模式

### 适用条件

Cron job 必须运行一个**确定性命令**且输出**结构化结果** —— 不是需要 LLM 推理/摘要/选择的场景。

### 步骤

1. **写 no_agent wrapper 脚本**（`scripts/cron/no_agent/<job_name>_wrapper.sh`）：
   ```bash
   #!/usr/bin/env bash
   set -euo pipefail
   LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONIOENCODING=utf-8:replace
   cd "$(dirname "$0")/../../.."  # → repo root
   python3 scripts/<actual_script.py> <args> --json
   # exit code 透传（0=pass, 1=fail）
   ```
   > **注意**：当前 wrapper 文件在 `scripts/cron/no_agent/` 下，需要上溯 3 级到 repo root（`$(dirname "$0")` 解析为 `scripts/cron/no_agent/`）。已验证：`cd "$(dirname "$0")/../../.."` 正确进入 `~/.hermes/`。

2. **更新 jobs.json** 改为 no_agent 模式：
   ```json
   {
     "id": "skill-regression-gate-daily",
     "name": "Skill Regression Gate Daily",
     "schedule": "0 3 * * *",
     "script": "scripts/cron/no_agent/skill_regression_wrapper.sh",
     "no_agent": true
   }
   ```
   > ⚠️ 创建/更新时显式传 `no_agent=true`，否则默认走 agentTurn。`cronjob action=create` 传 `script` 参数不会自动设 `no_agent=true`。

3. **验证输出必含字段**：
   ```bash
   bash scripts/cron/no_agent/skill_regression_wrapper.sh 2>/dev/null | python3 -c "
   import sys, json
   d = json.load(sys.stdin)
   assert 'status' in d, 'missing status'
   assert 'failed' in d, 'missing failed'
   assert 'caseCount' in d, 'missing caseCount'
   assert 'reports' in d and 'markdown' in d['reports'], 'missing reports/markdown'
   print('PASS: required fields present (' + str(d['caseCount']) + ' cases, ' + str(d['failed']) + ' failed)')
   "
   ```

## 鉴别信号

| 信号 | 假绿可能 | 说明 |
|------|----------|------|
| 输出与 prompt 要求的命令完全无关 | 极高 | LLM 跳到其他上下文 |
| 输出描述性文字而非结构化 JSON | 高 | 未执行脚本，纯生成 |
| 相同 cron 在不同日期输出风格迥异 | 中 | 可能被相邻任务污染 |
| no_agent wrapper 输出始终一致 | 无 | 确定性执行，无幻觉空间 |

## 批量迁移候选

如果多个 agentTurn cron job 都执行确定性命令，可批量改成 no_agent wrapper。风险低（wrapper 只是包装脚本调用），收益高（消除幻觉假绿）。

**候选信号**：
- `prompt` 中包含明确的 shell/Python 命令（`python3 scripts/...`、`bash ...`）
- cron output 历史中有"与 prompt 命令不符"的输出
- job 不需要任何 LLM 推理/摘要/回答问题

## 关联资料

- no_agent 静默退出=成功（silent 不是失败）：`references/no-agent-silent-vs-noise-2026-06-17.md`
- cron job 创建 no_agent flag 坑：SKILL.md §"新建 no_agent cron 后验证 no_agent flag"
