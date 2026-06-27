# Cron False-Green Hardening

> 把 agentTurn（LLM 驱动）cron 改为 no_agent wrapper，消除"模型幻觉式成功"风险。
> 实战案例：2026-06-27 `skill-regression-gate-daily` P1.1 修复（commit c0bd3d72）

## 背景

Cron 的 `agentTurn` 模式让 LLM 自行运行命令并汇报结果。当 prompt 要求"运行 `python3 scripts/X.py`"时，模型可能：
- 复述相邻/历史任务的结果（如输出 unified-upgrader 摘要而非 regression 报告）
- 编造命令执行成功但实际没跑
- 跳过脚本直接凭知识回答

这比红灯更危险——系统报告"成功"但实际门禁未生效。

## 判别标准

一个 cron 适合改为 no_agent wrapper 当：
- 1. 脚本有确定的命令行接口（参数、输出格式固定）
- 2. 结果可结构化（JSON / exit code / 文件产出）
- 3. LLM 的"解释"不增加价值（脚本输出本身即是可读报告）
- 4. 脚本运行时间 ≤60min（no_agent 无 LLM 推理延迟）

不适合改为 no_agent 当：
- 脚本需要 LLM 推理判断（如"提取报告中重要信息并做摘要"）
- 无固定脚本，需要 agent 自由决策
- 需要条件分支/多步骤决策

## 改造步骤

### Step 1：识别候选
```bash
cd ~/.hermes
# 查找 agentTurn cron
python3 -c "
import json
with open('cron/jobs.json') as f:
    data = json.load(f)
jobs = data if isinstance(data, list) else data.get('jobs', [])
for j in jobs:
    payload = j.get('payload', {})
    if payload.get('kind') == 'agentTurn':
        print(f'{j.get(\"id\",\"?\")[:12]} | {j.get(\"name\",\"?\")[:40]} | agentTurn')
"
```

### Step 2：确认脚本入口
确认要改的 cron 对应脚本路径。例：
```bash
# 找 job 的 prompt 或 payload 中的入口
jq '.[] | select(.id=="<job_id>") | {prompt, script, no_agent}' cron/jobs.json
```

### Step 3：写 no_agent wrapper
创建 `scripts/cron/no_agent/<wrapper_name>.sh`：
```bash
#!/usr/bin/env bash
set -euo pipefail
LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 PYTHONIOENCODING=utf-8:replace

cd "$(dirname "$0")/../../"

python3 scripts/<target_script>.py --json --write-report
# exit code 透传：0=pass, 1=fail
```

**路径注意**：wrapper 在 `scripts/cron/no_agent/`，上溯 3 级到 repo root：
- `$(dirname "$0")` → `scripts/cron/no_agent/` (第 0 级)
- `../..` → `scripts/` (第 1 级) 
- `../../..` → repo root (第 2 级)
让 `cd "$(dirname "$0")/../../.."` 到 repo root 再运行。

### Step 4：更新 cron job 配置
```bash
# 用 cronjob action=update 或直接改 jobs.json
# 关键变更：
# - no_agent: true
# - script: "cron/no_agent/<wrapper_name>.sh"
# - prompt: "no-agent script: scripts/cron/no_agent/<wrapper_name>.sh"
# - 移除原 agentTurn prompt
```

**Cronjob 陷阱**：`cronjob action=create` 传 `script` 参数不会自动设 `no_agent=true`，必须显式传。

### Step 5：验证
```bash
# V1: 语法
bash -n scripts/cron/no_agent/<wrapper_name>.sh

# V2: 执行+字段检查
bash scripts/cron/no_agent/<wrapper_name>.sh | python3 -c "
import sys, json
data = json.load(sys.stdin)
assert 'status' in data
assert 'caseCount' in data
print(f'PASS: {data[\"caseCount\"]} cases, {data.get(\"failed\",0)} failed')
"

# V3: exit code
bash scripts/cron/no_agent/<wrapper_name>.sh && echo "PASS (exit 0)" || echo "FAIL (exit 1)"

# V4: review gate
bash scripts/review_gate.sh --uncommitted
```

## 实战——skill-regression-gate-daily（2026-06-27）

- 旧行为：agentTurn prompt 让 LLM 运行 `python3 scripts/skill_regression_gate.py --write-report --json`
- 发现：2026-06-27 output 写的是 unified-upgrader 摘要而不是 regression 报告
- 修复：创建 `scripts/cron/no_agent/skill_regression_wrapper.sh`，改为 no_agent wrapper
- commit: `c0bd3d72`
- 变更：1 新文件（wrapper）+ jobs.json 配置修改

## pitfall：路径级数

wrapper 脚本的 cd 路径级数必须精确：

| 脚本位置 | 到 repo root 的 cd 级数 |
|---|---|
| `scripts/cron/no_agent/` | `../..` 到 `scripts/`，再 `../..` 到 repo root = 共 `../../..` |
| `scripts/` | `..` 即可 |
| `scripts/cron/` | `..` 到 `scripts/` 再 `..` 到 repo root = 共 `../..` |

**坑**：第一次写 wrapper 时用了 `../../` 而不是 `../../../` → 路径变为 `scripts/scripts/skill_regression_gate.py` → exit 1。
