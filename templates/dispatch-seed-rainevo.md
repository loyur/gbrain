# Rainevo 派工上下文种子

## Canonical 入口

| 能力 | 命令 |
|---|---|
| 召回 | `python3 -m skills.rainevo.cli recall "<query>"` |
| 记忆写入 | `python3 -m skills.rainevo.cli write "<text>" --source-memory-id <id>` |
| 收口结晶 | `python3 -m skills.rainevo.cli crystallize --task <task> --verdict pass --conclusions "<a;b>" --domain infra` |
| Wiki 编译 | `python3 -m skills.rainevo.cli wiki compile --domain <domain> --context-seed templates/dispatch-seed-rainevo.md` |
| Wiki 门禁 | `python3 -m skills.rainevo.cli quality gate --domain <domain> --threshold 5 --post-check --auto-heal --json` |
| Wiki 检查 | `python3 -m skills.rainevo.cli quality check --domain <domain> --json` |
| Wiki 修复 | `python3 -m skills.rainevo.cli heal wiki --domain <domain> --dry-run` |
| 知识索引 | `python3 -m skills.rainevo.cli index --domain <domain> --incremental` |
| 进化审计 | `python3 -m skills.rainevo.cli evolve audit --domain all --json` |
| 实体关系清单 | `python3 -m skills.rainevo.cli evolve manifest --domain all --scope all` |
| 生命周期治理 | `python3 -m skills.rainevo.cli evolve lifecycle --domain all --write-report --json` |
| 健康诊断 | `python3 -m skills.rainevo.cli doctor` |

## 工作流

1. 外部素材或零散输入先写入 Wiki raw。
2. 用 Rainevo Wiki 编译 raw → compiled。
3. 用 Rainevo quality 做门禁、检查和保守修复。
4. 用 Rainevo index 将 compiled 索引到长期记忆层。
5. 派工前用 Rainevo recall / evolve seed 补足历史经验和审计行动项。
6. 定期用 manifest / lifecycle 生成治理候选项，作为派工前上下文，不自动清理。
7. 每个派工/执行任务收口时都必须用 Rainevo crystallize 写入任务闭环结论；成功 verdict=pass，失败/阻塞 verdict=fail。

## 进化闭环

- 主动发现知识缺口、过期内容、低置信条目和弱分类。
- P0/P1 缺口应转为 raw 或明确派工项，不只停留在报告。
- 每次任务无论成败都必须进入 Rainevo crystallize；长素材或证据先入 raw，再 crystallize 指向 raw。高频 no-op cron 成功心跳可按周期聚合，但失败/异常/修复/策略变化必须逐次结晶。

## Wiki 输出要求

- compiled 正文必须使用中文 Markdown，并包含 `## 摘要`、`## 关键信息`、`## 来源锚点`、`## 板块归类`。
- 不输出 frontmatter，不用代码块包裹全文，不重复输出 H1 标题。
- 严格只基于输入 raw 素材、已有人工备注和编译前结构化分析；素材不足时明确写“素材不足”。

## 场景快速入口

常见 wiki 操作先看 `rules/wiki/scenario_map.md`，按“场景 → 先召回/先读 → 目标路径 → 推荐命令 → 验收标准”执行。

- 处理收件箱：先判断素材类型。微信文章/公众号链接走 `scripts/wechat_article_to_wiki_raw.py`；“段子”“小作文”直接进入 finance wiki 的 `小作文/2026-W<n>.md` 规则；读书和阅读资料走 reading raw→compiled；普通 note 保留在 `skills/rainevo/memory/MacClaw/note/`，只有稳定结论再手工提取到对应 domain raw。
- wiki raw 是证据层，除明确清理任务外不改历史 raw；新增素材先写 raw，再 compile 到 compiled，再 index。
- compiled 的 AUTO-GENERATED 区可由编译器重写；Manual Notes / 人工备注必须保留，不得覆盖或移入自动区。
- `state/rainevo/` 的 manifest、lifecycle report、compiled state 是派生治理材料，默认只作为候选上下文，不当作 canonical 知识页提交。
- Finance 个股页保持“一只股票一篇” canonical 页面；新增内容合并进既有个股页，不创建年份或事件副本。

## 风格约束

当前风格治理以 `rules/wiki/compile_prompts.md`、`rules/wiki/page_structure.md`、`rules/wiki/quality_gates.md` 和本节为准；如后续新增 `rules/wiki/style.md`，以该文件为集中入口。

- 禁用无证据的确定性表达：避免“必然”“一定”“确定会”“已经证明”等；除非 raw 中有直接证据，否则改写为“素材显示”“当前可见证据支持”“仍需验证”。
- 禁用夸张和投顾式措辞：避免“稳赚”“无风险”“闭眼买”“强烈建议买入/卖出”等；投资相关内容必须呈现驱动、风险、验证条件和素材边界。
- 非投顾声明按场景保持克制：小作文/群聊摘录沿用既有“群聊摘录·非投顾建议”口径；普通研究页不堆叠免责声明，但不得写成交易指令。
- 素材不足时直接写“素材不足”，不要用过度推断填补空白；冲突信息写入“冲突与待核实”或对应风险段落。
