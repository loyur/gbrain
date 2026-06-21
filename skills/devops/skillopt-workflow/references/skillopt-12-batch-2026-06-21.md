# 12-Skill SkillOpt Batch Run（2026-06-21）

## 配置

- **Provider**: deepseek (deepseek-chat for optimizer+target, deepseek-reasoner for judge)
- **Epochs**: 4, **Batch size**: 8, **LR**: 4
- **Budget**: $5.00/skill, **Split**: 1:1:1
- **Pricing fix**: `budget-tracker.ts` 补了 `canonicalLookup` 兜底

## 结果

| # | Skill | 结果 | cost | 耗时 | epochs |
|---|---|---|---|---|---|
| 1 | supremeformless-scoring | no_improvement | $2.30 | ~8min | 4/4 |
| 2 | hermes-routing-brain | no_improvement | $0.12 | 6s | 4/4 |
| 3 | query | no_improvement | $0.03 | 2s | 4/4 |
| 4 | supremeformless-trading-day-summary | no_improvement | $0.05 | 2s | 4/4 |
| 5 | stock_report | no_improvement | $0.05 | 2s | 4/4 |
| 6 | supremeformless-sentiment | no_improvement | $0.04 | 2s | 4/4 |
| 7 | supremeformless-portfolio | no_improvement | $0.04 | 2s | 4/4 |
| 8 | systematic-debugging | no_improvement | $0.04 | 2s | 4/4 |
| 9 | plan (25 tasks) | no_improvement | $0.06 | 2s | 4/4 |
| 10 | hermes-review-gate | no_improvement | $0.04 | 2s | 4/4 |
| 11 | trade_audit | no_improvement | $0.03 | 2s | 4/4 |
| 12 | technical_forecast | no_improvement | $0.03 | 2s | 4/4 |
| | **合计** | | **$2.83** | **~9min** | |

## 实验阶段

### Phase 1: Rule judges（原始 bootstrap 生成，弱 checks）

12 skill 全部 no_improvement。`baseline_sel_score=0`, `edits_attempted=0`。根因：自动生成的 checks 太弱。

### Phase 2: Rule judges 加强（补充 tool_called/min_citations/max_chars/not_contains）

- ➕ 添加 `not_contains` → gbrain 报 `benchmark_rule_check_unknown_op`（`not_contains` 不是有效 op）
- 🔴 清除 860 个无效 check
- ➕ 保留 tool_called/min_citations/max_chars
- ❌ 仍 score=0——tool_called 永远 fail（rollout 中无工具调用）

### Phase 3: LLM judges（转换全部 190 task 为 LLM 评分模式）

- 使用 `judge: llm` 模式，deepseek-reasoner 评分
- ❌ 仍 score=0——judge model 给的评分低

### Phase 4: LLM judges 简化 rubrics（仅检查"理解任务 + 不拒绝"）

- 终极简单 rubric：评分1.0=理解任务且有思路；0.5=部分；0=拒绝
- ❌ 仍 score=0——`sel_score_runs: []`（rollout 轨迹为空）

## 关键发现

### 1. `not_contains` 不是有效 op

Subagent 添加了 `not_contains`（"I cannot", "I'm not able to" 等反模式），gbrain 报 `benchmark_rule_check_unknown_op`。修正后清除 860 个无效 check。**有效 ops**：`contains`, `regex`, `section_present`, `max_chars`, `min_citations`, `tool_called`, `tool_not_called`。

### 2. `tool_called` 在 text-only rollout 中永远 fail

target model (deepseek-chat) 在 rollout 中没有工具访问权限，`trajectory.tool_calls` 始终为空。所以 `tool_called` 永远 fail，`tool_not_called` 永远 pass。对于纯工具型 skill，rule judge 的 `tool_called` 检查不适用。

### 3. deepseek toolLoop 返回空轨迹

最根本的问题。即使换成 LLM judge 模式，deepseek-chat 作为 target model 时 `sel_score_runs: []`。gbrain 的 toolLoop 深度绑定 Anthropic 消息格式，deepseek（OpenAI 兼容）无法正常驱动 toolLoop。这意味着当前环境（无 Anthropic API）下，SkillOpt 的 rollout 环节对工具型 skill 不适用。

### 4. 加强 judges + LLM judges 后仍然 score=0

三个方向均无效。即使 rubric 简化到只要求"不拒绝回答"，rollout 轨迹仍然为空。根源是 toolLoop 兼容性，不是 judge 质量。

### 5. 全部 skill 未被突变

`mutated_skill_file: false` for all 12 skills。optimizer 未对任何 SKILL.md 提出修改提案。
