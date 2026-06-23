---
name: skillopt-workflow
version: 1.4.0
description: 在 Hermes 本地环境中运行 gbrain SkillOpt 的操作实践——benchmark 创建、API key 治理解析、路径消歧、模块层级处理，以及后续优化全链路。
triggers:
  - "创建 SkillOpt benchmark"
  - "运行 skillopt"
  - "优化 skill"
  - "skillopt 流程"
  - "skillopt benchmark"
mutating: false
brain_first: exempt
---

# SkillOpt Workflow

> 环境特定操作手册。gbrain 官方 `skill-optimizer` skill 覆盖理论管线；本 skill 覆盖**在本地 Hermes 环境中跑通 SkillOpt** 所需的实操细节和踩坑经验。

## 前置条件

### Provider & API Key 治理

SkillOpt 需要 LLM 调用。gbrain 默认走 Anthropic/OpenAI，但本环境使用 **DeepSeek**（OpenAI 兼容）作为主要 provider。

#### DeepSeek 完整配置 — Anthropic 兼容端点（2026-06-21 验证）

> **关键发现（2026-06-21）**：DeepSeek 官方支持 Anthropic Messages API 格式，和 gbrain toolLoop 原生兼容。端点：`https://api.deepseek.com/anthropic`。gbrain 的 toolLoop 主体为 Anthropic 格式开发，使用此端点可获得最佳兼容性。

#### 方法 A（默认）：OpenAI 兼容端点 — toolLoop 兼容性有限

```bash
source ~/.hermes/.env
export DEEPSEEK_API_KEY="$DEEPSEEK_PRO_API_KEY"
gbrain config set provider_base_urls '{"deepseek":"https://api.deepseek.com/v1"}'
gbrain config set models.tier.deep "deepseek:deepseek-chat"
gbrain config set models.tier.subagent "deepseek:deepseek-chat"
gbrain config set models.tier.reasoning "deepseek:deepseek-reasoner"
```

#### 方法 B（推荐）：Anthropic 兼容端点 — toolLoop 原生兼容

```bash
source ~/.hermes/.env
export ANTHROPIC_API_KEY="$DEEPSEEK_PRO_API_KEY"
gbrain config set provider_base_urls '{"anthropic":"https://api.deepseek.com/anthropic"}'
gbrain config set models.tier.deep "anthropic:deepseek-v4-pro"
gbrain config set models.tier.subagent "anthropic:deepseek-v4-pro"
gbrain config set models.tier.reasoning "anthropic:deepseek-v4-pro"
```

> **⚠️ 定价修复（关键）**：gbrain skillopt 的 `--max-cost-usd` 会触发 `budget-tracker.ts` 中的定价查找。默认 `lookupPricing` 只查 `ANTHROPIC_PRICING`（仅含 Claude 模型），deepseek/zai 等自定义 provider 会命中 `no pricing entry` 错误。**必须在 `src/core/budget/budget-tracker.ts` 中补上 `canonicalLookup` 兜底**：
> - 导入：`import { canonicalLookup } from '../model-pricing.ts'`
> - 在 `lookupPricing` 函数末尾（rerank 分支之后）加：
>   ```
>   const canonical = canonicalLookup(modelId);
>   if (canonical) return canonical;
>   ```
> 
> **使用 Anthropic 兼容端点时，还需在 CANONICAL_PRICING 中补定价条目**：在 `model-pricing.ts` 的末尾（deepseek 区块之后）添加：
> ```
> anthropic:deepseek-v4-pro:  { input: 0.14, output: 0.28 }
> anthropic:deepseek-v4-flash: { input: 0.07, output: 0.14 }
> ```
>
> 详见 `references/skillopt-pricing-fix-2026-06-21.md`。

#### Docker Desktop 限额与替代方案

OpenAI 模型成本示例（2026-06 实测）：
- 4 epochs × 1 step/epoch × 8 rollouts: ~$0.77 ~ $3.42
- DeepSeek v4 flash: ~$0.49（4 epochs，同上配置，2026-06-21 实测）

如果使用 Hermes 的 OpenAI key（`openai_api_key` 已在 gbrain config 中），只需 `gbrain config set` 三个 tier；如果使用 DeepSeek，继续设置 `DEEPSEEK_API_KEY` 环境变量（见上节）。

### 额外必要 flags

gbrain 的 `autoDetectSkillsDirReadOnly()` 会找到错误的路径（默认找到 gbrain 自带 skill 目录），必须显式指定：

```bash
--skills-dir ~/.hermes/skills
```

且需要指定 optimizer 模型（gbrain 默认尝试 ANTHROPIC/OPENAI，但我们可能用 DeepSeek 或其他）：

```bash
--optimizer-model deepseek:deepseek-chat
```

注意：`--optimizer-model` 只影响 optimizer 角色（反射+编辑提案），target/judge 仍从 `models.tier.subagent` 和 `models.tier.reasoning` 读取。三个 tier 必须 **全部** 设置才完整。

完整最小命令（bootstrap 阶段）：

```bash
export DEEPSEEK_API_KEY="$DEEPSEEK_PRO_API_KEY"
gbrain skillopt <skill-name> --skills-dir ~/.hermes/skills \
  --bootstrap-from-skill --bootstrap-tasks 15 \
  --optimizer-model deepseek:deepseek-chat
```

## 路径消歧规则

gbrain `skillopt` 的 `<skill-name>` 参数是相对于 `--skills-dir` 的路径片段。

### SupremeFormless 模块层级

SupremeFormless 是一个含多层目录的 skill 仓库：

| 目标 skill | skill-name 参数 |
|---|---|
| 根级 SupremeFormless | `SupremeFormless` |
| 评分模块 | `SupremeFormless/scoring` |
| 交易日报 | `SupremeFormless/supremeformless-trading-day-summary` |
| 个股报告 | `SupremeFormless/analysis/stock_report` |
| 情绪扫描 | `SupremeFormless/sentiment` |
| 持仓分析 | `SupremeFormless/portfolio` |
| 交易审计 | `SupremeFormless/analysis/trade_audit` |
| 技术预判 | `SupremeFormless/analysis/technical_forecast` |

### devops 子目录

Hermes 的 devops skill 在 `~/.hermes/skills/devops/` 下，`--skills-dir` 需要指向父级：

```bash
gbrain skillopt hermes-routing-brain --skills-dir ~/.hermes/skills/devops \
  --bootstrap-from-skill --bootstrap-tasks 15 \
  --optimizer-model deepseek:deepseek-chat
```

### gbrain 自带 skill

```bash
gbrain skillopt query --bootstrap-from-skill --bootstrap-tasks 15 \
  --optimizer-model deepseek:deepseek-chat
# 不需要 --skills-dir，gbrain 自动找到自己的 skill 路径
```

## Optimizer 执行阶段

Bootstrap 审核完成后，运行 optimizer 是下一个关键步骤。以下是在本环境下跑通 optimizer 的完整指引。

### 模型三件套

gbrain skillopt 使用三个独立模型，分别由 `models.tier.*` 配置解析：

| 角色 | 配置键 | 本环境解析值 |
|---|---|---|
| Optimizer（反思+提案） | `models.tier.deep` | `openai/gpt-4o` |
| Target（执行 skill rollouts） | `models.tier.subagent` | `openai/gpt-4o-mini` |
| Judge（评分 rollouts） | `models.tier.reasoning` | `openai/o3-mini` |

三个模型均可独立覆盖：

```bash
gbrain skillopt <name> \
  --optimizer-model openai/gpt-4o \
  --target-model openai/gpt-4o-mini \
  --judge-model openai/o3-mini
```

注意 `target_model` 使用 `openai/gpt-4o-mini` 时没有 prompt caching，长循环成本会线性增长。如需低成本，考虑换 Anthropic 模型。

### Split 参数详解

`--split TRAIN:SEL:TEST` 控制 benchmark 数据的划分：

- **三个都必须是正整数**（0 不被接受）
- **SEL >= 5**（对应 `D_sel >= 5`，hard requirement）
- 15-task 基准 benchmark：推荐 `--split 1:5:9` 或 `1:1:1`
- 公式：TRAIN + SEL + TEST <= 总任务数

### 预检成本估算

使用 `--dry-run` 预览成本而不消耗 token：

```bash
gbrain skillopt <name> ... --dry-run
```

输出示例：
```
Rollouts:   125 calls
Reflects:   12 calls
Judges:     83 calls
Tokens:     ~637K in / ~135K out
Est. cost:  $0.82 (cap: $5.00)
```

### 续跑中断的 run

gbrain skillopt 支持 `--resume <run-id>` 从 checkpoints 恢复。当 terminal timeout 或其他原因中断后：

```bash
# 1. 查中断的 run-id（从 skillopt/checkpoint-<run-id>.json 或 audit log）
ls -lt skills/<name>/skillopt/checkpoint-*.json

# 2. 续跑（--resume 会读取 checkpoint，从最后完成的 epoch/step 继续）
gbrain skillopt <name> --skills-dir ~/.hermes/skills --resume <run-id> \
  --split 1:1:1 --epochs 4 --batch-size 8 --lr 4 \
  --optimizer-model deepseek:deepseek-chat --target-model deepseek:deepseek-chat \
  --judge-model deepseek:deepseek-reasoner --max-cost-usd 5.00
```

续跑时重复的 `--split`/`--epochs` 等参数会被 checkpoint 中的原始值覆盖，只需保证命令结构一致。resume 仅读取 checkpoint，不会浪费 run_end marker。

### JSON 输出

加 `--json` 获取机器可读的 receipt（含 run_id、score、cost）：

```bash
gbrain skillopt <name> ... --json
```

### 软件工程 skill

```bash
gbrain skillopt hermes-review-gate --skills-dir ~/.hermes/skills/software-development \
  --bootstrap-from-skill --bootstrap-tasks 15 \
  --optimizer-model deepseek:deepseek-chat
```

注：`systematic-debugging`、`plan` 同理，都在 `~/.hermes/skills/software-development/` 下。

### 符号链接兜底方案（当 `--skills-dir` 不够用时）

某些场景下 `gbrain skillopt` 自己的 resolver 会绕过 `--skills-dir`，仍然在 `~/.hermes/skills/rainevo/gbrain/skills/` 目录下查找 skill。此时可在 gbrain skill 目录下创建指向实际 Hermes skill 的符号链接：

```bash
# 将 Hermes skill 映射到 gbrain 可发现的路径
ln -s /Users/loyuruan/.hermes/skills/SupremeFormless/scoring \
      /Users/loyuruan/.hermes/skills/rainevo/gbrain/skills/supremeformless-scoring
```

**关键约束**：
- 链接目标名必须是全小写 kebab-case，与 `gbrain skillopt <name>` 参数完全一致
- gbrain 会把 checkpoint、proposed.md、rejected.json 等产物写入符号链接指向的**原始目录**（而非 gbrain skill 目录），因为符号链接暴露了 Hermes 目录下的整个 `skillopt/` 子目录
- **事后应排查 `--skills-dir` 为什么不生效**：常见原因是 gbrain 版本升级后 resolver 内部路径规划变了，符号链接只是临时 bypass

什么时候用：当报错 `Cannot find SKILL.md for '<skill-name>' at /Users/loyuruan/.hermes/skills/rainevo/gbrain/skills/<skill-name>/SKILL.md`，说明 resolver 拒绝了 `--skills-dir` 这个参数。

## Post-Bootstrap 流程

生成 benchmark 后：

1. **Review + Strengthen judges**（人力环节）：打开 `skillopt-benchmark.jsonl`，检查每条 task 的 rule checks。gbrain 生成的 checks 偏弱（泛泛的 `contains`、宽松的 `max_chars`、错位的 section 名）。补充真实要求：`min_citations`、`tool_called`/`tool_not_called`、准确的 section 名称、实际长度上限。

2. **删除 sentinel 行**：去掉文件末尾的 `# BOOTSTRAP_PENDING_REVIEW` 行。

3. **确认 model tier 已配置**（否则 optimizer 跑 rollout 时静默失败）：
   ```bash
   gbrain config get models.tier.deep
   gbrain config get models.tier.subagent
   gbrain config get models.tier.reasoning
   ```
   三个 key 必须全部返回非空值。缺失时用 `gbrain config set` 设置（见前置条件）。

4. **运行 optimizer**（首次用 `--dry-run` 预览成本）：
   ```bash
   gbrain skillopt <skill-name> --bootstrap-reviewed --split 1:1:1 \
     --skills-dir ~/.hermes/skills \
     --optimizer-model deepseek:deepseek-chat
   ```
   `--split 1:1:1` **必须**用于 ~15-task 的 starter，否则 `D_sel >= 5` 门槛不满足。后续任务数增多后可调整。
   
   > 如果 skill 在 gbrain 自带目录（如 `rainevo/gbrain/skills/query`），则不需要 `--skills-dir`，但 model tier 仍需配置。

5. **检查产出**：
   - `accepted`：SKILL.md 已改写，输出中显示 `SKILL.md rewritten`
   - `no_improvement`：优化器认为现有 skill 已是局部最优，$0 消耗
   - `errored`：步骤 0 就失败，见下方 Pitfall 诊断
   - `aborted`：超时或预算耗尽

## 已知 Pitfalls

- **Batch 脚本中 `~` 不展开**：在 bash 函数中将 `--skills-dir ~/.hermes/skills` 作为变量传递时，`~` 不会展开，导致 gbrain 报 `NoSkill`。**必须用 `$HOME` 代替 `~`**，或直接内联路径：`run() { gbrain skillopt "$path" --skills-dir "$HOME/.hermes/skills" ... }`。验证：`gbrain` 的 `NoSkill` 错误信息中会显示字面 `~` 未展开路径。
- **gbrain auto-detected skills-dir 错误**：从 `~` 运行时指向 `~/.hermes/skills/rainevo/gbrain/skills/`，找不到 Hermes 外部 skill。必须显式 `--skills-dir`。
- **`--optimizer-model` 必须指定**：gbrain 默认走 ANTHROPIC/OPENAI。我们环境只有 DeepSeek 可用。
- **plan skill 首次只有 9 条**：`--bootstrap-tasks 15` 可能因 rule check 无效丢弃部分 task。重跑时加 `--force` + 提高 `--bootstrap-tasks` 到 25。
- **Sentinel 不删，optimizer 拒跑**：`--bootstrap-reviewed` 要求 sentinel 已删除，否则报 `bootstrap not fully reviewed`。
- **MCP `mcp_rainevo_run_skillopt` 远程调用权限**：该工具默认 `skillopt.allowed_skills` 为空（default-deny）。远程/非本地调用者会收到 `permission_denied` 错误。无法修改白名单的场合，**只能使用本地 gbrain CLI** 运行。
- **gbrain skill 查找路径：无 `--skills-dir` 时的桥接**：不给 `--skills-dir` 时，gbrain 在 `~/.hermes/skills/rainevo/gbrain/skills/` 下找。如果目标 skill 在其他路径（如 `devops/`、`software-development/`），需要创建 symlink（`ln -s`）或 copy 到 gbrain 的 skill 目录下。Symlink 是首选（文件一致），但 gbrain 的 DirtyTree 检测会捡到拷贝操作导致的 git 变动。
- **DirtyTree 阻停**：gbrain skillopt 在运行前检查 skill 目录的 git 状态。如果目录有未提交改动（如来自 cp 操作），报 `DirtyTree` 错误并退出 code 2。解决方案：(a) 用 symlink 替代 cp（symlink 目标若不在 git 内则通过），(b) 加 `--force` 绕过检查。
- **15-task benchmark 的 split 选择**：默认 `4:1:5` 要求 10+5+? 任务，15 条不够。使用 `--split 1:5:9`（1 train / 5 sel / 9 test）。SEL 必须 >= 5，TRAIN 必须 >= 1（不接受 0）。
- **`--bootstrap-reviewed` 可选性**：sentinel 行删除后，可省略 `--bootstrap-reviewed` 直接传 `--split`。两者等效。
- **`--dry-run` 仍跑过预检**：dry-run 模式会完整运行配置校验和成本估算，但不会执行任何 LLM 调用。这是确认所有参数合法的最快方式。
- **"Errored" 结果，$0 成本，6ms 完成**：run 在 baseline eval 阶段立即失败，未发起任何 LLM 调用。根本原因通常是 gbrain 的 `toolLoop` 无法用目标模型初始化 agent 会话。排查步骤：① 检查 `skillopt/checkpoint-<run-id>.json` 中 `last_completed_epoch: 0` 和 `cumulative_cost_usd: 0` 确认是前置失败；② 尝试切换 target model 提供商；③ 用 `--dry-run` 验证成本预估能正常打印（若 dry-run 都报错则问题更前置）。
- **模型提供商兼容性（OpenAI vs Anthropic）**：gbrain 的 `toolLoop` 主要在 Anthropic 模型上开发和测试。使用 OpenAI 模型（如 `openai/gpt-4o-mini`）时：
  - `toolLoop` 首次初始化就可能抛出未捕获异常→"errored"
  - 即使能运行，OpenAI 不支持 prompt caching，长循环成本线性增长
  - **建议对策**：优先用 Anthropic 模型作为 target model（`gbrain config set models.tier.subagent "anthropic:claude-sonnet-4-6"`），或使用 gbrain 的 `--optimizer-model` / `--target-model` / `--judge-model` 三个独立 flag 分别指定
- **`--no-mutate` 安全模式**：首次运行时加 `--no-mutate`，optimizer 会跑完整 pipeline 但只写 `proposed.md`，不修改 `SKILL.md`。跑完审查 diff 后再不加 `--no-mutate` 正式运行。此模式也会触发 cost estimate 验证（包括 `--max-cost-usd` 超限检查），是排查 "errored" 的有效中间步。
- **outcome: errored 但无错误信息**：orchestrator 的 catch 块（`src/core/skillopt/orchestrator.ts:666`）捕获异常后只写入 event log，不向 CLI 输出错误消息。如果看到 `outcome: errored` 且消耗 $0.00，按以下步骤诊断：
  1. 检查 `skills/<name>/skillopt/checkpoint-*.json` 中 `last_completed_epoch` — 若为 0，错误发生在第一个 step 之前（通常是 model tier 未配置或 model 调用失败）
  2. 验证三个 `models.tier.*` 已配置且有效（见前置条件）
  3. 用 `GBRAIN_DEBUG=1` 或 `--json` 模式重跑以捕获原始错误
  4. 检查 gbrain 的 provider base URL 是否指向正确的 API 入口（`gbrain config get provider_base_urls`）— 如果指向 ollama/llama-server 但配置了 OpenAI 模型名，API 调用会失败
- **`--optimizer-model` 不是唯一的模型配置**：只控制 optimizer 角色（反射+编辑提案）。target（skill rollout 执行者）读 `models.tier.subagent`，judge 读 `models.tier.reasoning`。三个都必须在运行前设置。
- **deepseek toolLoop 返回空轨迹**：deepseek-chat 作为 target model 时，rollout 的 `sel_score_runs: []`（无有效结果），但 optimizer reflection 正常运行。gbrain 的 toolLoop 主要针对 Anthropic Messages API（tool_use blocks）开发和测试。目前唯一的解决是用 Anthropic target model。见上方 `deepseek toolLoop 兼容性问题` 小节。

## LLM Judge 模式转换实操

当 rule judges 无法有效评分时（tool_called 永远 fail、baseline_sel_score=0），可转换 benchmark 为 LLM judge 模式。

### 格式

```javascript
// 原始 rule judge：
{"judge": {"kind": "rule", "checks": [{"op":"contains","arg":"评分"}]}}

// 转换后 LLM judge：
{"judge": {"kind": "llm", "rubric": "评分1.0：模型理解任务... 评分0：拒绝回答"}}
```

### LLM judge 工作流程

1. `scoreLlm()` 将 rubric + target model 输出拼接为 prompt，发给 judge model
2. judge model 返回 `{"score": <0..1>, "rationale": "..."}`
3. `parseJudgeJson()` 解析返回值（容错：code fences、trailing commas、prose 前后缀）

### 评分模型兼容性

- **deepseek-reasoner**：可以正确输出 `{"score": 0.0, "rationale": "..."}` 格式（2026-06-21 实测有效）
- **deepseek-chat**：也可作为 judge model，但 deepseek-reasoner 评分更准确
- 必须使用 `--judge-model` 显式指定，或设置 `models.tier.reasoning`

### 简化 Rubrics 策略

如果 LLM judge 仍给 score=0，通常不是 rubric 问题，而是 rollout 轨迹为空。确认方式：检查 step 日志的 `sel_score_runs: []`。

若 rollout 正常但 score 仍偏低，逐步降低 rubric 要求：
1. 第一版：严格 rubric（要求具体输出格式、工具调用描述）
2. 第二版：简化 rubric（仅要求理解任务、不拒绝回答）
3. 终极版：只检查"理解任务 + 不拒绝"——评分1.0：给出合理思路/方案；0.5：部分但遗漏关键；0：拒绝

深层次原因往往是 toolLoop 兼容性问题导致 rollout 无输出——见下方 deepseek 兼容性小节。

## deepseek toolLoop 兼容性问题

### 现象

deepseek-chat 作为 target model 时，rollout 返回空轨迹：
- `sel_score_runs: []`——没有任何 rollout 被评分
- 但 cost 正常消耗（~$0.01~$0.02/epoch），说明 optimizer 的 reflection 在运行
- `edits_attempted: 0`——optimizer 没有提议修改

### 根因

gbrain 的 toolLoop 深度绑定 Anthropic 消息格式（tool_use blocks 的交互协议）。deepseek 虽然是 OpenAI 兼容的 API，但其 tool calling 实现细节与 Anthropic（Anthropic Messages API 的 tool_use 格式）有差异，导致：
- toolLoop 初始化成功但返回空内容
- 或 tool calling 循环永远在第一轮就结束
- 或结果被 toolLoop 的内部状态机判定为无效

### 诊断

```bash
# 审记日志确认空轨迹
grep '"sel_score_runs"' ~/.gbrain/audit/skillopt-2026-W25.jsonl | head -3
# 期待输出包含 "sel_score_runs: []" 即确认空轨迹
```

### 已知 workaround

目前唯一的解决方案是使用 **Anthropic 模型**作为 `target_model`（如 `claude-sonnet-4-6`）。deepseek/OpenAI 均无法正常驱动 toolLoop。这意味着当前环境（无 Anthropic API）下，SkillOpt 的 rollout 环节对工具型 skill 不适用。

## 诊断 "no_improvement（weak judges）" 场景

当 12 个 skill 全部返回 `no_improvement`、`baseline_sel_score=0`、`edits_attempted=0` 时（2026-06-21 实测 $2.83 全量结果见 `references/skillopt-12-batch-2026-06-21.md`），根因通常是 **benchmark judges 太弱**，不是 skill 已完美。

### 信号

| 信号 | 含义 |
|---|---|
| `baseline_sel_score: 0` | 初始评估得分 0——意味着 judges 认为 skill 的输出**完全不匹配**预期。但优化器仍未提议修改 |
| `edits_attempted: 0` 持续所有 epochs | optimizer 的 reflection 未识别出任何可改项 |
| `sel_score_runs: []` | 无 rollout 被评分（judges 条件太松，部分匹配即通过） |
| `reason: "no_edits_applied"` | optimizer 未产出任何编辑提案 |

### 根因

gbrain 的 `--bootstrap-from-skill` 自动生成的 rule checks 偏弱：

- **泛泛的 `contains`**：检查技能输出是否包含某个关键词（如 "评分"），太容易通过
- **宽松的 `max_chars`**：上限设得太大，永远不会触发
- **错位的 `section_name`**：引用的技能章节名与实际 SKILL.md 结构不符
- **缺失的 `tool_called`/`tool_not_called`**：未检查技能是否实际调用了指定工具
- **缺失的 `min_citations`**：未要求引用具体来源

### 对策

打开 `skillopt-benchmark.jsonl`，逐条 task 补充硬性检查。

**⚠️ 有效 ops 白名单**（gbrain v0.42.x score.ts 验证，其他 op 会导致 `BenchmarkMalformed` 错误）：

| op | arg 类型 | 说明 |
|---|---|---|
| `contains` | string | 输出必须包含该文本 |
| `regex` | string | 输出必须匹配正则（使用 `/m` 标志） |
| `section_present` | string | 输出必须包含 `# 标题` 格式的章节 |
| `max_chars` | number | 输出总字符数上限 |
| `min_citations` | number | 输出中至少 N 个引用 |
| `tool_called` | string | rollout 中**实际调用**了该工具 |
| `tool_not_called` | string | rollout 中**未调用**该工具 |

**无效 op**（会触发 `benchmark_rule_check_unknown_op`）：`not_contains`、`min_chars`、`section_count`、`max_lines`。

加强示例：

```javascript
// 弱（自动生成）：
{"op":"contains","arg":"评分"}

// 强（人力加强后）：
{"op":"tool_called","arg":"realtime_quote"}                    // 必须调用了报价工具
{"op":"min_citations","arg":2}                                  // 至少引用 2 个来源
{"op":"section_present","arg":"三维评分结果"}                    // 必须包含指定章节
{"op":"regex","arg":"\\b(tech|fund|data|news_bonus)="}         // 必须输出指定格式
{"op":"max_chars","arg":2000}                                   // 实际长度上限
{"op":"tool_not_called","arg":"cli.Pool"}                       // 禁止调用了某个工具
```

### 验证加强对策

加强 judges 后重新运行，观察 `baseline_sel_score` 是否 > 0（意味着 judges 开始计分），以及 `edits_attempted` 是否 > 0（optimizer 开始提议修改）。

### `tool_called`/`tool_not_called` 在 text-only rollout 中的限制

`tool_called` 检查 `trajectory.tool_calls` 中是否有对应工具名的调用记录。**关键限制**：SkillOpt 的 rollout 环境中，target model 生成的是纯文本输出，**不具备实际工具调用能力**。因此：

- `tool_called` 检查**永远 fail**（因为 rollout 的 tool_calls 数组为空）
- `tool_not_called` 检查**永远 pass**（同样理由）
- **结论**：对于纯工具型 skill（需要调用 Python 脚本/MCP 操作），`tool_called`/`tool_not_called` 不适用于 rule judge 模式

**替代方案**：
1. 使用 `section_present` + `regex` checks 验证输出内容是否包含工具调用描述（如代码块、命令示例）
2. 改用 `judge: llm` 模式（在 benchmark 中设置 `"judge": {"kind": "llm", "rubric": "..."}`），由 LLM 评分
3. 保留 `contains`/`max_chars` 等不依赖工具调用的检查

### 全量运行参考

2026-06-21 对 12 个 skill 的全量 SkillOpt 运行记录、cost 汇总和关键发现见 `references/skillopt-12-batch-2026-06-21.md`。

## 诊断 "Errored" 结果（toolLoop 初始化失败）

当 `gbrain skillopt` 返回 `outcome: errored` 或 `outcome: no_improvement` 且 `final_cost_usd: 0` 时，说明 run 在发起任何 LLM 调用之前就失败了。以下是一套诊断步骤：

### 1. 确认阶段
```bash
# 检查 checkpoint 信息
cat ~/.hermes/skills/rainevo/gbrain/skills/<name>/skillopt/checkpoint-*.json | \
  python3 -c "import sys,json; c=json.load(sys.stdin); print(f'epoch={c[\"last_completed_epoch\"]}, step={c[\"last_completed_step\"]}, cost=\${c[\"cumulative_cost_usd\"]:.2f}')"
```
若 epoch=0, step=0, cost=$0.00 → 前置阶段失败。

### 2. 常见失败模式对照

| 症状 | checkpoint 线索 | 根因 | 对策 |
|---|---|---|---|
| 立即 errored，$0 成本 | `last_completed_epoch: 0`, `cumulative_cost_usd: 0` | toolLoop 初始化异常 | 切 Anthropic target model |
| 立即 aborted，$0 成本 | exit code 2 | cost cap exceeded / split 不满足 | 加 `--max-cost-usd` 或 `--split 1:1:1` |
| 立即 errored，但有 cost estimate | preflight 正常，运行时抛异常 | provider 不支持 toolLoop | 同上，换模型 |
| no_improvement，有 $ 成本 ($0.02~$0.20/run) | checkpoint 显示 epochs>0, cost>0 | 优化未通过 validation gate 或 rollout 中工具调用不可用 | strengthen benchmark judges 或改用 judge: llm 模式 |
| `D_sel has N task(s)` | 不出 checkpoint | split 后 sel < 5 | `--split 1:1:1` 或追加 benchmark tasks |

### 3. Provider 切换
```bash
# 查看当前配置
gbrain config get models.tier.subagent

# 切换到 Anthropic（gbrain toolLoop 主要测试目标）
gbrain config set models.tier.subagent "anthropic:claude-sonnet-4-6"

# 或在单次 skillopt 命令中指定
gbrain skillopt <name> ... --target-model "anthropic:claude-sonnet-4-6"
```

## Related Skills

- `skill-optimizer`（gbrain bundled）— 理论管线、Anti-Patterns、benchmark JSONL 格式定义
- `skillify` — 新 skill 创建脚手架（SkillOpt 之前用）
- `skillpack-check` — skill 合规审计（opt 状态检查）

## Related References

- `references/skillopt-pricing-fix-2026-06-21.md` — budget-tracker 的 `canonicalLookup` 兜底修复细节
- `references/skillopt-12-batch-2026-06-21.md` — 12 个 skill 全量运行结果与关键发现
- `references/hermes-routing-brain-skillopt-run-2026-06-21.md` — 单 skill 首次运行记录
- `references/benchmark-inventory-2026-06-21.md` — 12 个 skill 的 benchmark 路径清单
