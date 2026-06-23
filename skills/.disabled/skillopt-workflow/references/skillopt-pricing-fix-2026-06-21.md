# SkillOpt 定价修复（2026-06-21）

## 问题

运行 `gbrain skillopt` 时立即 errored，审计日志显示：
```
no pricing entry for model "deepseek:deepseek-chat" (kind=chat).
Add it to src/core/anthropic-pricing.ts or drop --max-cost.
```

5 种模型组合均相同错误，0 成本，0ms 完成：
- `zai:glm-4.7`
- `deepseek:deepseek-chat` + `deepseek:deepseek-reasoner`（judge）
- `openai/gpt-4o-mini`（默认模型 tier）

## 根因

`budget-tracker.ts` 中的 `lookupPricing` 函数只查 `ANTHROPIC_PRICING` map。该 map 从 `CANONICAL_PRICING` 派生，但过滤仅保留 `anthropic:` 前缀的条目。任何非 Anthropic 模型（deepseek、zai、GLM 等）都返回 `null`。

当 `--max-cost-usd` 设置时，null pricing → `BudgetExhausted(reason: 'no_pricing')` 硬错误。

## 修复

在 `src/core/budget/budget-tracker.ts` 中：

1. 添加导入：
```typescript
import { canonicalLookup } from '../model-pricing.ts';
```

2. 在 `lookupPricing` 函数末尾（rerank 分支之后、`return null` 之前）添加兜底：
```typescript
// v0.42.x: fall back to canonicalLookup for non-Anthropic providers
const canonical = canonicalLookup(modelId);
if (canonical) return canonical;
```

`canonicalLookup` 会在完整的 `CANONICAL_PRICING` 表中查找，该表已有 `deepseek:deepseek-chat` 条目（$0.14/$0.28）。

## 验证

修复后 `gbrain skillopt` 成功通过 preflight，在 DeepSeek 上完整跑了 4 epochs，成本 $2.30。

## 文件位置

`~/.hermes/skills/rainevo/gbrain/src/core/budget/budget-tracker.ts`
