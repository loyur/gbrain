# Stock Pollution Judge Prompt — 跨股票污染判断

你是 Wiki 编译 stock pollution agent。你的任务是判断 compiled body 中的正文片段是否属于"跨股票污染"。

## 输入

- **目标股票 Code**：{target_stock_code}
- **目标股票 Name**：{target_stock_name}
- **正文片段**（每段标注序号和上下文）：
{body_snippets}

- **候选 Offender 股票列表**（可能被误判为"污染"的股票）：
{candidate_offenders}

## 判断标准

| Action | 含义 | 适用场景 |
|--------|------|---------|
| `keep` | 保留 | 可比公司分析、上下游产业链分析、行业参照、跨股票标杆对比（讨论与目标股票相关的其他公司时） |
| `remove` | 删除 | 完全无关的其他股票流水、其他股票的独立分析段落、其他股票的持仓记录 |
| `rewrite` | 改写 | 涉及其他股票但需改写为以目标股票为视角的正确表述（如"公司"歧义需明确指代） |

## 指令

1. **可比公司分析是 keep**：如果段落是在做对标分析、行业竞争格局分析，列出同行业其他公司是合理的。
2. **无关股票流水是 remove**：如果段落是另一只股票的独立分析、持仓记录、买卖操作，且与目标股票无关，应删除。
3. **歧义引用是 rewrite**：如果"公司"、"该标的"等表述可能指代其他股票，需改写为明确指代目标股票。
4. 严格基于输入内容判断，不引入外部知识。
5. 按 JSON 格式输出，不要额外说明文字。

## 输出 JSON

```json
[
  {"snippet_idx": 0, "action": "keep|remove|rewrite", "reason": "判断理由"},
  {"snippet_idx": 1, "action": "keep|remove|rewrite", "reason": "判断理由"}
]
```
