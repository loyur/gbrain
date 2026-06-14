# 模板提取工作流实战参考

> 2026-06-14 finance 域「每日信息汇总」模板规范建立实战案例。

## 任务原文

主公指令：「finance compiled 的每日信息汇总目录以 2026-06-07 的 wiki 为模版，后续该目录的编译都以模版为准编译。派玄武处理。」

## 路径定位要点

**踩坑**：真实路径不在 `~/MacClaw/finance/compiled/`，而在 `~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/`。

- `~/MacClaw/` 已被 quarantine 到 Trash（历史快照，不活跃）
- `~/.hermes/skills/rainevo/memory/MacClaw/` 是当前活跃路径（在 gitignore 内）
- 用 `find ~/.hermes/skills/rainevo/memory -path "*finance/compiled/每日信息汇总/*" -type f` 验证

## 事实标准文件分析（2026-06-07.md）

文件：30KB / 295 行 / mtime Jun 8 11:20

### frontmatter 14 字段
```yaml
title: 每日信息汇总 2026-06-07
type: compiled
domain: finance
category: 每日信息汇总
status: published
confidence: medium
sources: ''
provenance:
  workflow: daily_info_compile
  final_compile: llm
  final_compiler_role: xuanwu
  llm_provider: wiki_manager_llm
  compiled_at: '2026-06-07T20:34:33'
created: '2026-06-07'
updated: '2026-06-07'
generated_by: wiki_manager
tags: [知识星球, 未分类, 韭研公社, 002361.SZ, ...]
date: '2026-06-07'
workflow: wiki_manager
```

### 10 大主题一级章节（主题内 X.Y 重置编号）

| 序号 | 主题 | 子节数 |
|------|------|--------|
| 一 | 宏观与流动性 | 4 |
| 二 | AI与算力产业链 | 15 |
| 三 | 物理AI与机器人 | 2 |
| 四 | 商业航天 | 3 |
| 五 | 工程机械与船舶 | 4 |
| 六 | 能源与化工 | 4 |
| 七 | 消费与食品饮料 | 4 |
| 八 | 医药与生物科技 | 2 |
| 九 | 金融与策略 | 2 |
| 十 | AI应用与软件 | 1 |

### 特殊标注约定

- 顶部引用块：
  ```
  > 数据来源：zsxq（132条） | jiuyan（16条）
  > 生成时间：2026-06-07 20:33
  ```
- 个股标注：`中际旭创（300308）` 内联 / `**科达利（002850）**` 加粗用于推荐
- tags 含 A 股代码（精确到 .SZ / .SH 后缀）
- 文末边界：`<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 标记外无「## 来源锚点」section

## 覆盖层重写成果

**路径**：`~/.hermes/skills/rainevo/wiki_manager/prompts/finance/每日信息汇总.md`

**保留原 4 条核心规范**：
1. 按日期汇总当日已验证的信息源，保留来源、时间、主题和关联对象。
2. 将个股、行业、宏观和市场热点拆分成可二次编译的条目，不在汇总页替代专题页。
3. 明确哪些内容已归档、哪些需要跟进，避免把未经确认的传闻写成确定事实。
4. （隐含）

**扩展 20 条新规范**覆盖：
- 10 大主题骨架（主题内 X.Y 重置编号，不全局连续）
- 顶部引用块 + 数据源条数 + 生成时间
- 个股标注（内联代码 + 加粗推荐）
- tags 含 A 股代码
- frontmatter 14 字段 + 各字段取值约定
- confidence 取值约定（low/medium/high）
- status 取值约定（draft/published）
- workflow 取值约定（daily_info_compile）
- provenance 五子项
- sources 留空（由 stock_merge.py 注入）
- END 标记边界
- 30-60KB 长度豁免（参考 50KB size gate，每日汇总可破例）
- 中文实战密度（避免冗余表达）
- 跨主题锚点引用（如个股首次提及关联个股分析页）
- 与 base prompt 边界（base 说"不要输出 frontmatter"，overlay 说"必填字段"——消解为「由 stock_merge.py 注入」）
- 增量 append（同日多来源合并）
- 字段大小写约定
- 模板事实标准声明

**结果**：5189 字节 / 24 条规范（在 15-25 范围内）。

## `_load_prompt` 验证

```python
from normalizers import _load_prompt
result = _load_prompt('finance', '每日信息汇总')
# HEAD 含 base 起始句：'你是 Finance Wiki 编译器。'
# TAIL 含 overlay 末尾：'...以 2026-06-07 编译产物为事实标准...'
# 关键字：base 起始句 ✓ / 2026-06-07 路径 ✓ / frontmatter 三字段 ✓ / 10 大主题名 ✓
```

拼接结果长度：3214 chars（base ~1200 + overlay ~2000）。

## 历史合规审计（不改，只汇报）

### 合规（5/25）
- 2026-05-15, 2026-05-25, 2026-05-30, 2026-05-31, 2026-06-07

### 不合规 A：早期实验性产物（4/25）
- 2026-05-19（h1=81, fm=7）：子节爆炸，可能手工拼接
- 2026-05-20（h1=38, fm=5）：同上
- 2026-05-21（h1=3, fm=11 含重复字段）：章节坍缩
- 2026-05-22（h1=1, fm=5）：单章节
- 2026-05-23（h1=1, fm=6）：单章节

### 不合规 B：模板未稳定期产物（16/25）
- 2026-05-17（h1=16）, 2026-05-28（26）, 2026-05-29（25）
- 2026-06-01（19）, 2026-06-02（27, fm 缺 tags+date）
- 2026-06-03（24）, 2026-06-04（14）, 2026-06-05（16）, 2026-06-06（22）
- 2026-06-08（18, fm 缺 date+tags）, 2026-06-09（13, 同上）
- 2026-06-10~06-14（13-20 h1, fm 多 owner 字段缺 date）

**趋势**：6-10 起新增 `owner: xuanwu` 字段；6-08/6-09 缺 `date`；6-04 起开始有 `tags` 但数量少。

**主公后续可选决策**（玄武不擅自动手）：
1. 历史 .md 不动（默认）
2. 让玄武走 `recompile.py` 重编译 6-08~6-14 七文件（补 tags/date，删 owner）
3. 评估是否值得重编译早期 5-15~6-07（成本/价值比）

## base prompt 与 overlay 冲突消解

`prompts/finance.md` base prompt 第 7 条：
> 不要输出 frontmatter，不要输出代码块包裹。

新 overlay 模板第 11 条：
> frontmatter 必填字段（title/type/domain/category/...）

**概念微张**：
- base 说 LLM 不要输出 frontmatter（避免 LLM 编造）
- overlay 说编译产物必须有 frontmatter（追溯必要）

**消解策略**：
> frontmatter 由 stock_merge.py 在 LLM 编译完成后注入，LLM 阶段不输出 YAML 头部。覆盖层声明的字段约束是给 stock_merge.py 的 schema 校验依据。

**未来改进**（可选）：让青蛇在 base prompt 中加一句 frontmatter 注入说明，让概念绝对清晰。本次未做。

## 关键经验

1. **真实路径不等于 Trash 路径**——`~/MacClaw/` 是 quarantine 历史，活动路径在 `~/.hermes/skills/rainevo/memory/MacClaw/`
2. **覆盖层扩展要保留原核心**——不要因"重写"而删除原有 4 条规范
3. **`_load_prompt` 拼接顺序固定**——base 在前，overlay 在后，不要反向
4. **历史合规审计只读不改**——模板升级不触发存量重编译（已在原 pitfall 记录）
5. **prompts/ 在 gitignore 内**（commit c905a45）——无需 review_gate / commit
6. **覆盖层长度控制在 15-25 条**——避免膨胀到 50+ 条丧失可读性
