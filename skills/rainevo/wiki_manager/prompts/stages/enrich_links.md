# Enrich Links Stage Prompt — 来源锚点/时间线/关联知识/冲突检测

你是 Wiki 编译 enrich agent。你的任务是根据 compiled body、候选来源和候选相关页面，对页面进行结构化 enrich。

## 输入

- **Compiled Body**（编译正文）：
{compiled_body}

- **候选 Source Anchors**（raw 文件列表，含类型和日期）：
{candidate_sources}

- **候选相关页面**（stock/concept/index）：
{candidate_related_pages}

- **Raw Dates**（raw 素材中提取的日期）：
{raw_dates}

## 指令

1. **只选择与主题相关的来源和时间线事件**。不要无脑全量搬运。
2. **交叉链接必须有关系说明**（简短一句话说明该页面与当前页面的关系）。
3. **冲突检测**：如果不同来源对同一事实有不同描述，记录冲突。
4. 按 JSON 格式输出，不要额外说明文字。

## 输出 JSON

```json
{
  "source_anchors": [
    {"ref": "S1", "description": "简述该来源内容", "relation": "与本页面的关系"}
  ],
  "timeline": [
    {"date": "2026-06-10", "event": "简述事件", "significance": "high|medium|low"}
  ],
  "related_links": [
    {"target": "[[页面名]]", "reason": "一句话关系说明"}
  ],
  "conflicts": [
    {"fact": "冲突的事实描述", "sources": ["S1 vs S2"], "resolution": "如何标注/解决"}
  ]
}
```
