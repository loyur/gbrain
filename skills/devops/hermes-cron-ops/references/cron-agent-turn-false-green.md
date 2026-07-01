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

---

## 变种 B：Prompt 含内联代码碎片 → agent 无法执行 + Broken pipe

### 问题

Promp 中嵌入了**大量内联 Python/shell 代码**（`python -c "..."` 多行块），LLM 无法实际执行。表现分为两类：

| 类型 | 表现 | 触发条件 |
|------|------|----------|
| **假绿**（False Green） | LLM 跳过执行、**编造**类似结构的报告，exit 0，无真正结果 | 代码较简单、LLM 有足够相邻记忆供"创作" |
| **Broken pipe**（崩溃） | `RuntimeError: [Errno 32] Broken pipe`，output 只含 prompt 无 response | 代码复杂多层嵌套、LLM 在尝试解析/执行时管道断连 |

### 与"假绿"和"间歇性 Broken pipe"的关键区别

| 模式 | 根因 | 修复路径 | 判别要点 |
|------|------|----------|----------|
| **假绿（主模式，文件上半部分）** | LLM 跳过命令、编造输出 | 创建 no_agent wrapper 调用现有脚本 | prompt 引用了**外部可执行脚本**（`python3 scripts/foo.py`） |
| **变种 B（本节）** | Prompt 中嵌入了**完整 Python 代码块**，无外部脚本可引用 | 将代码提取为 standalone .py 文件，建 wrapper | prompt 含 `python -c "..."` 或 `venv/bin/python -c \'...\'` **内联代码** |
| **间歇性 Broken pipe**（`llm-agent-intermittent-broken-pipe-to-no-agent.md`） | Agent 管道瞬态竞争，大多数运行正常 | _SafeWriter 双重 retry | exit 0/1 多数正常，偶发 Broken pipe |

### 实战案例（2026-06-30：评分效果验证-闭环 a8fc70e87d0d）

**现状**：prompt 含 100+ 行内联 Python 代码（数据库查询 + numpy 相关性 + 分桶胜率 + 回望状态），代码在 markdown 代码块中用 `python -c "..."` 包裹。LLM 无法执行该代码。

**症状演化**：
- 2026-06-12~06-15：LLM **编造**数据（假绿）—— 输出完整报告但数字不可靠
- 2026-06-16~06-25：间歇性 SILENT/诊断/成功（不稳定）
- 2026-06-29~06-30：**Broken pipe 连续两天**（管道崩溃稳定化）

**修复步骤**（具体操作命令见 `references/cron-agentturn-embedded-code-extraction-recipe.md`）：

1. **抽取代码**：将 prompt 中所有 Python 代码（数据库连接→取评分→相关性→分桶→分布→回望状态）复制为 standalone `scoring-validate-closed-loop.py`
2. **修复 LSP 警告**：处理 `list[float | None]` 等类型安全（用 `[v for v in ... if v is not None]`）
3. **创建 shell wrapper**：参照标准 `scoring-feedback-loop.sh` 模板，加 cron_guard / mem_preflight
4. **手动测试**：`cd ~/.hermes && PYTHONPATH=... timeout 120 .../venv/bin/python <script>.py` → exit 0 + 完整报告
5. **更新 jobs.config.json**：将 `payload.kind` 从 `agentTurn` 改为 `noAgentScript`，设 `scriptPath`
6. **清理**：删除测试产出的日志文件，留备份

### 什么时候走「提取脚本」vs「间歇性 Broken pipe 双重 retry」？

- **走提取脚本**（本变种）：prompt 中嵌有完整的可执行代码（`python -c "..."` / shell commands）+ 分析逻辑是确定性计算（SQL + numpy + 格式化输出）+ 不需要 LLM 推理/总结/判断
- **走双重 retry**：LLM 真正需要做推理/总结/判断（如 cron-heal-watcher 巡检）+ 只是偶发 Broken pipe + 转 no_agent 会丧失分析能力

### 提取脚本的验收标准

```bash
# 1. 脚本直接运行成功
cd ~/.hermes && PYTHONPATH=~/.hermes timeout 120 skills/SupremeFormless/venv/bin/python \
  scripts/cron/no_agent/<name>.py

# 2. 输出格式与原 prompt 要求的报告结构一致（包含所有字段）
# 3. 输出通过 cron deliver 通道可读（Markdown 格式，无多余 shell 转义）
# 4. 统计数字可复现（同一数据库状态下多次输出一致）
```

### 配置修改注意事项

**直接编辑 `jobs.config.json`**（而非 `jobs.json`）是正确做法，因为后者是运行时文件、含 `last_status` 等 transient 字段、可能在 `.gitignore` 中。

#### 字段地图：agentTurn → noAgentScript 转换

将 agentTurn job 原地改为 noAgentScript 时，`jobs.config.json` 需要以下完整字段（参考同类 no_agent script job 如 `0b1d13eceee1` 的结构）：

| 层级 | 字段 | 旧值（agentTurn） | 新值（noAgentScript） | 必需 |
|------|------|-------------------|----------------------|------|
| payload | `kind` | `"agentTurn"` | `"noAgentScript"` | ✅ |
| payload | `message` | 超长 prompt（移除） | `"Runs scripts/cron/no_agent/<name>.sh without LLM."` | 推荐 |
| payload | `scriptPath` | 无 | `"cron/no_agent/<name>.sh"` | ✅ |
| payload | `timeoutSeconds` | 原值（如1200） | `900`（下调，脚本执行更快） | 推荐 |
| 顶层 | `no_agent` | 无 | `true` | ✅ **关键遗漏点** |
| 顶层 | `script` | 无 | `"cron/no_agent/<name>.sh"` | ✅ **关键遗漏点** |
| 顶层 | `prompt` | 无 | `"no-agent script: scripts/cron/no_agent/<name>.sh"` | ✅ **关键遗漏点** |
| 顶层 | `agentId` | 保持不变 | 保持不变 | — |

⚠️ **踩坑（2026-06-30 实战）**：只改 `payload.kind` 和 `payload.scriptPath` 不​够——scheduler 还会检查顶层 `no_agent`、`script`、`prompt` 字段。三个顶层字段缺失会导致 scheduler 仍按 agentTurn 逻辑处理。必须全部补全，结构才算完整。

**推荐用 Python 修改（patch 工具无法匹配超长 truncated 字段）：**

```bash
# 用 python3 json.dump 完整替换 job 对象
python3 -c "
import json, sys
from pathlib import Path

path = Path.home() / '.hermes' / 'cron' / 'jobs.config.json'
data = json.loads(path.read_text())

for job in data['jobs']:
    if job['id'] == '<target-id>':
        # 保留顶层不会变的字段
        job['payload'] = {
            'kind': 'noAgentScript',
            'message': 'Runs scripts/cron/no_agent/<name>.sh without LLM.',
            'scriptPath': 'scripts/cron/no_agent/<name>.sh',
            'timeoutSeconds': 900
        }
        job['no_agent'] = True
        job['script'] = 'cron/no_agent/<name>.sh'
        job['prompt'] = 'no-agent script: scripts/cron/no_agent/<name>.sh'
        # agentId 保持不变
        break

path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
print('DONE')
"

# 验证完整结构
python3 -c "
import json
with open(Path.home() / '.hermes' / 'cron' / 'jobs.config.json') as f:
    data = json.load(f)
j = [x for x in data['jobs'] if x.get('id') == '<target-id>'][0]
print(json.dumps(j, ensure_ascii=False, indent=2))
"
```
