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

## 关键发现

### 1. `not_contains` 不是有效 op

Subagent 添加了 `not_contains`（"I cannot", "I'm not able to" 等反模式），gbrain 报 `benchmark_rule_check_unknown_op`。修正后清除 860 个无效 check。**有效 ops**：`contains`, `regex`, `section_present`, `max_chars`, `min_citations`, `tool_called`, `tool_not_called`。

### 2. `tool_called` 在 text-only rollout 中永远 fail

target model (deepseek-chat) 在 rollout 中没有工具访问权限，`trajectory.tool_calls` 始终为空。所以 `tool_called` 永远 fail，`tool_not_called` 永远 pass。对于纯工具型 skill，rule judge 的 `tool_called` 检查不适用。

### 3. 加强 judges 后仍然 score=0

即使增加了 `tool_called`/`min_citations`/`max_chars` 等硬性检查，所有 skill 的 `baseline_sel_score` 仍为 0，`edits_attempted=0`。说明：
- 优化器的 reflection 阶段未识别出任何改进项
- 需要更强的 judges（建议尝试 `judge: llm` 模式）

### 4. 全部 skill 未被突变

`mutated_skill_file: false` for all 12 skills。optimizer 未对任何 SKILL.md 提出修改提案。
