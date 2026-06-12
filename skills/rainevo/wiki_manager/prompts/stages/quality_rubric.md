# LLM Quality Gate Rubric — Wiki 编译质量评分标准

> 给 LLM quality gate 使用的评分 rubric。当编译流水线产出 compiled Markdown 后，semantic gate 调用此 rubric 对输出进行评分和判断。

---

## 1. 评分维度与权重

| 维度 | 权重 | 说明 | 检查要点 |
|------|------|------|---------|
| 事实忠实度 | 30% | 所有事实可追溯到 raw source，无幻觉、无无来源断言 | 每个关键事实在 raw 中有对应；无 LLM 自行补全的常识/外部事实 |
| 分类正确性 | 20% | category / subcategory / stock_targets 均正确 | 与 llm_route_raw() 结果一致；属该类别该有的内容 |
| 结构完整性 | 15% | 必需 section 都存在且内容充实 | `## 摘要`、`## 来源锚点` 必含；`## 关键信息` 或 `## {section}` 按类型要求 |
| 来源覆盖 | 15% | 重要 raw 信息被编译进正文，有 source anchor 引用 | [Sx] 标记覆盖主要事实；来源锚点列出所有实际使用的源 |
| 去冗余 | 10% | 无大段 raw 照搬、无重复内容、无思考文本 | 正文是对 raw 的编译提炼，不是 raw 的复制粘贴 |
| 无污染 | 10% | 无跨股票污染、无私密信息泄露、无不相关内容 | 不属于本页面的股票/行业/敏感信息未被误写入 |

### 扣分规则

- 每个维度的扣分上限为该维度的权重分（即不可能出现负分）
- 轻微问题：扣除该维度 20% 分数（例：事实忠实度 30% × 20% = 扣 6 分）
- 中等/明显问题：扣除该维度 50% 分数
- 严重/blocking 问题：扣除该维度 100% 分数

---

## 2. Blocking Code 判定标准

以下每个 blocking code 给 LLM quality gate 的具体判定指令。

### unsupported_fact — 不支持的事实

**什么算"不支持的事实"：**

- 正文中的断言在任何一个 raw source 中均找不到对应内容
- LLM 自行补充的常识性事实（如"AI产业整体向好"如果 raw 未提及）
- 精确数据（数字、日期、百分比）无法在 raw 中对应到
- 事实属于 raw 时间之后才发生的事件（时间错位）
- 概念/术语混淆导致的事实错误

**不算"不支持的事实"（应通过）：**

- 对 raw 内容的合理归纳（不要求逐字对应）
- raw 中明确陈述的事实的同义转述
- raw 中隐含的、符合逻辑的推论（但应在正文标注"推测"或明确区分事实 vs 观点）
- 来源于多个 raw 的事实交叉验证后的综合陈述

**处理方式：** 标注每个 unsupported_fact 的具体原文位置，附上 raw 中无反查结果的证据。

### wrong_category — 分类错误

**什么算"分类错误"：**

- category 与 raw 的实际内容描述的行业/领域不符
- stock_targets 中包含不在 raw 中重点讨论的股票（仅群聊随手提及的不算）
- subcategory 在允许列表之外且无法给出合理解释
- 内容应属于某个概念页但被错误路由为个股分析（反之亦然）

**不算"分类错误"：**

- 边界模糊且 LLM route 给出了合理 evidence_quotes
- 页面可同时属于两个类别（如 AI 芯片 vs 半导体）但已有明确的 route 选择

**处理方式：** 标注预期 category 和实际 category，说明为什么内容不适合当前分类。

### cross_stock_pollution — 跨股票污染

**什么算"跨股票污染"：**

- 股票 A 的 compiled 页面出现了关于股票 B 的大量内容，但股票 B 不是 A 的竞争对手、上下游供应商/客户、可比公司
- 行业概念页面包含了具体个股的交易建议（应路由到个股分析）
- 群聊/社区汇总中顺手提到的无关股票出现在概念页面中
- "板块热度/资金流向"出现在行业基本面页面中（属于独立复盘）

**不算"跨股票污染"（应通过）：**

- 可比公司分析：中兴通讯 vs 烽火通信等竞争对比
- 产业链上下游分析：光迅科技作为联讯仪器的客户，提及联讯仪器
- 行业集中度/竞争格局中列举的主要参与者
- 同一概念板块内多个标的的横向对比
- 关联事件中涉及的其他公司

**判断口诀：** 对个股 A 的页面——内容是否有助于理解 A 的投资价值？如是 → 保留；否 → 污染。
对概念页面——内容是否属于该概念的合理外延？如是 → 保留；否 → 污染。

### private_trade_record_leak — 私密交易记录泄露

**什么算"私密交易记录"：**

- 个人买卖操作（"今天买了 X 1000股"、"15.2元清仓"）
- 具体持仓数量和金额
- 个人账户余额/总资产/仓位比例
- 个人交易决策的心理过程（"犹豫没做T"）
- 具体买卖时点（"9:35挂单"）

**不算"私密交易记录"：**

- 行业层面的市场情绪描述
- 对板块/主题的客观分析
- 不再涉及个人的通用市场信息

**处理方式：** 标记为 blocking，要求完全删除所有含个人交易信息的内容。

### too_much_raw_copy — 照搬 raw 原稿过多

**什么算"照搬过多"：**

- 编译正文以 `## 原文内容` 开头，内容与 raw 几乎完全一致
- 超过 30% 的正文内容与 raw 逐字相同
- 对 raw 仅做格式整理（去空行、加粗），无实质编译提炼
- 大段 raw 引用未转化为编译语言

**不算"照搬过多"：**

- 合理引用 raw 中的关键数据/引语（应标注 [Sx]）
- 对 raw 内容的精炼总结（与 raw 不同但保留核心信息）
- 翻译/转述而非逐字复制

### missing_source_anchor — 来源缺失

**什么算"来源缺失"：**

- compiled 页面缺少 `## 来源锚点` 或 `## 信息来源` section
- 正文中的事实句 50% 以上没有 [Sx] 标记
- 来源锚点 section 存在但为空（sources: []）
- 只能找到来源文件列表，但正文事实与来源无对应关系

**不算"来源缺失"：**

- 来源锚点 section 存在且列出实际来源，仅部分辅助性陈述未加 [Sx]
- 标题/副标题/表格等不需要加 [Sx]
- manual_notes 段落的来源可单独注明

---

## 3. 评分等级

| 分数范围 | 等级 | 动作 |
|---------|------|------|
| 90-100 | 优秀 | 直接可通过。仅记录评分，无需修改 |
| 70-89 | 合格 | 有 minor issues。可写入，但记录 issue 清单供后续改进 |
| 50-69 | 需修复 | 调用一次 LLM repair。修复后重新 semantic gate |
| 0-49 | blocking | 不可写入。调用 repair，修复后仍 < 50 则写 failure report，不覆盖 |

### 自动降级规则

即使总分 ≥ 50，以下条件任一项触发则自动降到 blocking：

1. 检测到 `private_trade_record_leak: true`
2. `hallucination_risk: high`（高危幻觉）
3. `category_correct: false`（分类错误）
4. 缺少 `## 摘要` 或 `## 来源锚点`

---

## 4. Repair 指令模板

### unsupported_fact repair

```
在正文中删除以下无法在 raw 中找到对应内容的事实：
{FACT_LIST}
如果该事实涉及删除整段内容，需确认：删除后段落是否仍然通顺？
如果 raw 中有近似但不完全一致的内容，应修正为 raw 支持的事实而非直接删除。
```

### wrong_category repair

```
当前页面分类为 {SCRIPT_CATEGORY}，但实际内容应属于 {EXPECTED_CATEGORY}。
请在 frontmatter 中将 category 改为 {EXPECTED_CATEGORY} 并相应调整板块归类 section。
若内容跨类别，将不相关内容移出或拆分到对应页面。
```

### cross_stock_pollution repair

```
以下内容与当前页面的主题（{PAGE_TITLE}）无合理关联：
{PASSAGE_LIST}
请删除这些段落。如果部分内容是合理产业链分析（可比公司、上下游），应保留并注明关系。
保留原则：内容是否有助于理解该页面主题（股票/概念/行业）？
```

### private_trade_record_leak repair

```
检测到私人交易记录：
{LEAK_LIST}
请立即删除所有个人买卖操作、持仓数量、成本价、账户余额、交易时间信息。
只保留市场观察和行业分析部分。删除的内容不得用占位符替代，直接移除。
```

### missing_source_anchor repair

```
当前页面缺少来源锚点或事实句缺少 [Sx] 标记。
请在 `## 来源锚点` 中列出所有使用的 raw source，格式：
- [S1] {raw_title}（{raw_date}）— {source_description}
- [S2] ...

同时在正文中的关键事实句后添加对应的 [Sx] 标记。
如果同一事实来源于多个源，标注为 [S1][S2]。
```

### too_much_raw_copy repair

```
正文与 raw 原文重合度超过 30%。
请将以下大段照搬的 raw 内容改写为编译语言：
{ORIGINAL_PASSAGE}
改写要求：
- 保留所有重要事实和数据
- 用自己的语言重新组织逻辑
- 添加 [Sx] 标记指向原始来源
- 去除原文的思考过程、元描述、群聊对话模式
```

---

## 5. Output JSON Schema

quality gate 的输出应为严格 JSON，schema 如下：

```json
{
  "passed": true,
  "score": 85,
  "blocking_findings": [
    {
      "code": "missing_source_anchor",
      "severity": "minor",
      "evidence": "正文事实句均无[Sx]标记，缺少来源锚点section",
      "repair_instruction": "请在## 来源锚点中添加来源列表，并在正文事实后标注[Sx]"
    }
  ],
  "dimension_scores": {
    "事实忠实度": 28,
    "分类正确性": 20,
    "结构完整性": 13,
    "来源覆盖": 8,
    "去冗余": 9,
    "无污染": 10
  },
  "category_correct": true,
  "source_coverage": "low",
  "hallucination_risk": "low",
  "stock_pollution": "none",
  "private_trade_record_leak": false,
  "missing_required_sections": ["来源锚点"],
  "repair_prompt": "生成的完整 repair 指令"
}
```
