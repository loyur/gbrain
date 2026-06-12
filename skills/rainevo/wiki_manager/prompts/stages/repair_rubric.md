# LLM Repair Normalize Rubric — 编译输出修复规范

> 当 LLM quality gate 判定需要修复时，调用本 rubric 指导 `llm_repair_normalize()` 执行修复。
> 修复必须基于 raw source 事实，不得引入新内容或删除合法事实。

---

## 1. 什么情况下需要 repair

| 触发条件 | 说明 | 来源 |
|---------|------|------|
| Quality gate score < 70 | 评分低于合格线 | semantic gate |
| blocking_findings 非空 | 存在任何 blocking code | semantic gate |
| 结构性检查失败 | 缺少必填 frontmatter 字段/H1/section | structural gate |
| finality provenance 检查失败 | 缺少 final_compile/final_compiler_role | finality gate |
| 大小门禁触发 | compiled 页超过 size_gate 限制 | size_gate |
| 输出无法解析为 Markdown | 包含代码块包裹、frontmatter 结构错误 | structural gate |

### 不需要 repair 的情况

- score ≥ 70 且 blocking_findings 为空且无结构性失败：直接通过
- 仅存在 minor issue（如个别标点、格式不一致）：通过，记录到 run_report 但不修改

---

## 2. Repair 时必须保留什么

### 2.1 必须保留的 raw-supported facts

在修复过程中，以下内容禁止删除或修改（除非 raw source 明确自相矛盾）：

- raw source 中明确陈述的核心事实（数据、日期、事件、名称、数量）
- 关键财务数据（营收、利润、增长率、市场份额等）
- 经过多 raw 交叉验证的所有事实
- raw 中明确标注的"风险提示"内容
- 来源标注 [Sx] 中指向的源文件名称和描述
- frontmatter 中的 created/updated/domain/category/sources

### 2.2 必须保留的内容格式

- H1（`# {title}`）必须保留
- `## 摘要` 必须保留
- `## 来源锚点` 必须保留
- 来源锚点的 [Sx] → raw path 映射必须保留
- Manual Notes section（如果存在）必须保留原文内容，仅做格式对齐

### 2.3 结构性保留检查清单

| 元素 | 必须 | 不可修改 |
|------|------|---------|
| title (from frontmatter or H1) | Y | Y |
| category (from route) | Y | Y（除非 route stage 明确标记为 low confidence） |
| 摘要内容 | Y | 可改写不可丢失事实 |
| 来源锚点 section | Y | 每个 [Sx] 映射不可删除 |
| manual_notes（如有） | N | 如果存在，原文不可修改 |
| 风险提示 | Y | 如果 raw 中有，必须保留 |

---

## 3. Repair 时可以删除什么

### 3.1 可以删除的内容

以下内容在 repair 过程中可以删除：

| 可删除内容 | 示例 | 处理方式 |
|-----------|------|---------|
| LLM 思考文本/preamble | "好的，我来编译这个...", "根据您的需求..." | 直接删除 |
| 元描述/注释 | "（注：此段来自群聊）", "以下为AI生成" | 可删除或移至备注 |
| 外部的代码块包裹 | 整个输出为 ````...```` 包裹 | 去除 fence |
| 重复的 H1 | 正文中出现两次同 title | 保留第一个，删除重复 |
| 重复的段落 | 同一内容出现多次 | 合并且只保留一次 |
| 跨股票污染段落 | 与当前主题无关的股票/行业内容 | 删除整个段落 |
| 私人交易记录 | 个人买卖记录、持仓详情 | 完全删除 |
| 占位符/空段落 | `## `（section 无内容）, `- `（空 bullet） | 删除空 section 或添加 "素材不足" |
| 无来源的推测性结论 | "AI行业将迎来爆发"（raw 中无此结论） | 删除或标注为"推测" |
| 原始 raw 的大段直接复制 | raw 原文 >> 60% 内容块 | 改写为编译语言 |

### 3.2 删除时必须遵循的规则

1. **删除时保留上下文连贯**：删除段落后，确保上下段落仍然逻辑通顺
2. **记录变更**：在 repair 输出的 `changes` 字段中记录每个删除操作的 `reason` 和 `source`
3. **不过度删除**：宁可多保留1个有争议的合法事实，也不删除1个合法事实
4. **不修复后产生新问题**：删除后不产生空 section、空 bullet 或语法断裂
5. **不替换为"无意义内容"**：删除后不得用"..."、"待补充"等占位符替代（"素材不足"是唯一允许的占位）

---

## 4. 修复流程

```
[Input] 原始 compiled 正文 + quality gate findings
   |
   v
Step 1: 结构修复
 - 添加缺失的 H1
 - 添加缺失的 ## 摘要
 - 添加缺失的 ## 来源锚点
 - 修复 frontmatter（如果存在且不全）
   |
   v
Step 2: 内容清理
 - 删除思考文本/元描述
 - 删除代码块包裹
 - 删除跨股票污染段落
 - 删除私人交易记录
 - 删除重复内容
   |
   v
Step 3: 来源修复
 - 添加 [Sx] 标记到关键事实句
 - 填写来源锚点 section
 - 更新 frontmatter sources 列表
   |
   v
Step 4: 格式对齐
 - 确保标题层级正确（H1 → H2 → H3）
 - 统一 section 命名风格
 - 修复 Obsidian 链接格式（如适用）
   |
   v
Step 5: 变更摘要
 - 输出 changes 数组
 - 每个变更记录：type, reason, affected_text, source_verified
   |
   v
[Output] 修复后的完整 Markdown + 变更摘要
```

---

## 5. 输出格式要求

repair 输出应为：

### 格式要求

- 直接输出修复后的完整 Markdown
- 不得输出代码块包裹（除非内容本身需要 code block）
- 不得输出思考文本、元评价（"修复完成"等简单确认可以）

### 同时输出的 metadata（可选，用于 run_report）

```json
{
  "changes": [
    {
      "type": "delete",
      "reason": "unsupported_fact: raw中无对应内容",
      "affected_text": "AI行业将迎来新一轮爆发",
      "source_verified": false
    },
    {
      "type": "rewrite",
      "reason": "too_much_raw_copy: 与raw原文重合度超60%",
      "affected_text": "原长段落（60字）",
      "source_verified": true
    },
    {
      "type": "add_section",
      "reason": "missing_source_anchor: 缺少来源锚点",
      "affected_text": "新添加的来源锚点section",
      "source_verified": true
    }
  ],
  "segment_count_after": 12,
  "total_sections": ["摘要", "关键信息", "来源锚点", "板块归类"]
}
```

---

## 6. 特别注意事项

### 6.1 修复合法的产业链分析

修复跨股票污染时，需要区分：
- **合法产业链分析 → 保留**：可比公司、上下游供应关系、竞争格局
- **非法跨股票污染 → 删除**：无直接关联的其他行业/个股

判断标准：被提及的股票与当前页面主题是否有业务/产业链/竞争关系？

### 6.2 修复前后一致性检查

修复完成后，运行快速检查：
1. 所有数字数据在 repair 前后一致（除非原数据错误）
2. 没有因为修复导致 section 之间逻辑断裂
3. 来源锚点中的每个 [Sx] 在正文中至少出现一次
4. 正文中的每个 [Sx] 在来源锚点中有对应条目

### 6.3 修复失败处理

如果修复后 quality gate score 仍 < 50，或者结构性检查仍失败：
- 不覆盖原有 compiled 文件
- 写 failure report 到 `state/wiki_compile_failures/<run_id>.jsonl`
- failure report 包含：run_id, domain, raw_path, compiled_path, stage_failed, score_before, score_after, blocking_findings
- 原有 compiled 文件标记为 `status: stale_draft` 不公开
