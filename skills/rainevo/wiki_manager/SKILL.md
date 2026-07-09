---
name: wiki_manager
description: Wiki Manager module — compilation, indexing, health, path management for Finance Wiki (macwiki vault).
tags: [wiki, compilation, finance, rainevo]
---

# Wiki Manager Module Note

`skills/rainevo/wiki_manager` is the Wiki compilation and health module for Rainevo.
Wiki maintenance and compilation are also documented in the project `README.md`.

## 双 Vault 定位（2026-06-23 主公明确）＋ 同步保护（2026-07-05 实战）

### ⚠️ Pitfall — macraw 迁移 ≠ macwiki 自动同步

**现象**：macraw 全部迁移为英文 slug（Phase 1-5+F, 35,856 文件）后，macwiki 检查发现：34 个中文目录名 + 3,705 个中文文件名 + 9,852 个中文 wikilink + 955 个断裂 wikilink。macwiki 完全未同步。

**根因**：macraw 和 macwiki 是并行但独立的双 vault：
- macraw = 原始素材目录（文件来自爬虫/采集）
- macwiki = LLM 编译产物（从 macraw 经编译流水线生成）

macraw 的文件名/目录名变更**不自动传播**到 macwiki。macwiki 是编译流水线写入的独立文件系统。

**正确做法**（macraw 迁移后）：
1. 对 macwiki 执行独立检查（7 项：中文文件名/目录名/wikilink/旧路径引用/总文件数/index完整性/断裂链接）
2. 选择方案：(a) **重新编译** macwiki（从已迁移的 macraw 重新生成）或 (b) **手动迁移** macwiki 目录名+文件名+wikilink替换
3. reading/ 模块不经过编译流水线，需单独处理

**详见** `skill://devops/file-structure-migration/references/dual-vault-migration-sync-2026-07-05.md`。 

### ⚠️ Pitfall — 编译/巡检前检查双 vault 目录结构是否一致

编译脚本扫描 macraw 路径（`raw_dir.rglob("*.md")`）并写入 macwiki。如果 macraw 目录名已改但 macwiki 未同步，编译脚本可能找不到预期目标路径而失败。

**preflight check**（编译/巡检前必跑）：

```bash
echo "=== macraw ai/ 目录 ==="
find ~/.hermes/skills/rainevo/memory/macraw/ai -type d -maxdepth 1 | sort
echo "=== macwiki ai/ 目录 ==="
find ~/.hermes/skills/rainevo/memory/macwiki/ai -type d -maxdepth 1 | sort
# 如果 macraw 已英文名但 macwiki 仍中文 = 不同步
```

### ⚠️ Pitfall — 分类规则改动必须通过 index 一致性门禁（2026-06-24）

**现象**：修改 `config/wiki_classification.yaml` 或 `normalizers.py` 的分类逻辑后，白虎审查因"分类测试失败"回滚了 7 个 wiki_manager 文件（compiler.py、normalizers.py、_shared.py、ingest_news.py、cleanup_expired.py、collect_finance_wiki_sources.py、wiki_classification.yaml）。

**根因**：`wiki_classification.yaml` 的 `domain_categories` 与 `macwiki/<domain>/index.md` 编译板块列表不一致。**index.md 是 compiled 板块的唯一权威源**，yaml 必须与之完全匹配。

**正确做法**：
1. 任何分类改动前，先读取 index.md 确认当前分类
2. yaml 的 `domain_categories`、`category_rules`、`aliases` 必须与 index 完全一致
3. 非法分类（如 `系统运维`）用 alias 映射到 index 内分类，不创建新目录
4. 通过分类一致性验证后再走 review_gate

详见 `skill://rainevo/wiki-content-management/references/classification-alignment-gate.md`。 

## 双 Vault 定位（2026-06-23 主公明确）＋ 同步保护

知识库采用双 vault 模型，物理位置均在 `skills/rainevo/memory/`：

- **`macraw/` = 原始文档库**：未经编译的原始素材（采集稿、session 日志、研报原文等）。无 git，纯本地素材。
- **`macwiki/` = LLM 编译后的知识库**：由 raw 经 LLM 编译产出，**人机共读**的 Obsidian vault。有 git 版本跟踪。

铁律：
1. **macraw 是原料，macwiki 是成品**。raw 不得写入 macwiki，compiled 不得写入 macraw。
2. **目录冻结**：未经主公授权，不得在任一 vault 新增/删除/改名域或板块目录。板块权威清单见各域 `index.md`。
3. **LLM 归类**：后续新增内容由 LLM 判断归入现有板块，不得自行新建目录。

## Obsidian Vault 文件体积与内容约束（2026-06-08）

以下约束适用于所有写入 macwiki vault 目录（Obsidian 知识库）的操作：

1. **角色 session 日志/transcript/trajectory 不直接入知识库**：必须经脚本（`archive_main_session_logs.py`）或玄武提取、清洗、摘要化后才可写入 AI Wiki。
2. **入 vault 的 compiled 文件体积上限 50KB**：编译产物超过 50KB 时必须拆分为多个子文件，或存到 vault 外目录（如 `~/.hermes/state/wiki-archive/`）。
3. **编译流水线体积门禁**：`compile` 和 `pipeline` 命令在写入 compiled 文件前检查体积，超限自动拆分或拒绝写入并告警。
4. **原因**：大文件导致 Obsidian 白屏（2026-06-08 已发生 quarantine 隔离事件，涉及 2.2MB 的 `半导体行业分析.md`）。
5. **已有超大文件处理**：存量超过 50KB 的 compiled 文件需按优先级逐步拆分或迁移出 vault。

## 编译精准摘取铁律（2026-06-10）

所有 Wiki 编译（个股、板块、专题等）必须遵守以下规则：

1. **精准摘取**：只摘取与编译主题直接相关的段落/数据/观点，不要整篇 raw 照搬。综合性 raw（一篇覆盖多只股票、一篇板块周观点提到多只股票）只提取与目标主题直接关联的部分，无关内容必须过滤掉。
2. **去冗余**：同一数据点不要在投资摘要、财务、增长驱动力等多处反复出现；口径标注（「会议纪要口径」「研报预测口径」等）统一收拢到数据冲突章节。
3. **Frontmatter 精简**：compiled 页面的 provenance/raw_sources 只保留统计信息和关键溯源元数据，不列完整文件路径清单。

违反以上规则的 compiled 页面视为不合格，需重新编译。

## 编译写入铁律（2026-07-06 新增）

### 先读已有 compiled，融入追加而非覆盖

1. **编译前必须读取目标 compiled 文件**：检查已有内容的结构（AUTO 区域、章节划分、manual notes）
2. **新编译内容以 AUTO 标记替换**：只替换 `<!-- AUTO-GENERATED:WIKI-MANAGER START -->` 到 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 之间的内容
3. **保留人工内容**：`## Manual Notes`、`## 当日编译记录` 等章节必须完全保留
4. **逐章节去重追加**（个股分析）：使用 `section_merge.py` 的 SectionTree + MergePlan 机制，对新 raw 逐章节去重后追加到对应章节
5. **禁止**：任何脚本不得对 compiled 文件执行 `write_text()` 或 `open(path, 'w')` 且未先读已有内容
6. **例外**：首次编译（目标文件不存在时）直接写入新建文件

## 文件自动入库规则（2026-06-12 主公明确）

**所有收到的文件默认自动入库，不再询问主公。**

判断规则：
- **每日信息汇总** → `macwiki/finance/每日信息汇总/YYYY-MM-DD.md`，作为 finance compiled 当日总览页，集中承载当天全部编译信息
- **小作文/段子群总结** → `macwiki/finance/每日信息汇总/YYYY-MM-DD.md`（同日多来源 append 到 `## 小作文/段子群总结`）
- **新闻/研报/资讯分析** → 按内容主题编译到对应分类下
- 其他类型按需判断，无需中途征询分类，直接入库

## 外部文章入库工作流（wechat / web URL / docx）

主公要求"爬取并入库"时，先读 `references/external-article-ingest.md`；其中记录可用工具、主题分流、docx 解析、wiki/git 边界和已知坑。不要假设 `wechat_article_to_wiki_raw.py` 存在，也不要直接调用 `WechatArticleCrawler.run()`。

## 小作文/段子入库命名规则（2026-06-13 主公纠正）

**按日建文件，不按周聚合。**

- 文件名：`YYYY-MM-DD.md`（如 `2026-06-13.md`）
- 路径：`macwiki/finance/每日信息汇总/YYYY-MM-DD.md`
- 同日多来源（段子群、公众号、微信文章等）**append 追加**到同一文件，用 `---` 分隔
- 看到"段子""小作文"字眼直接编译入库，不问主公归类
- **旧规则（2026-W{n}.md 按周）已废弃**

## ⚠️ Pitfall — 收到文件先查自动入库规则，不再问主公

**现象**：大象收到用户发送的文件（docx/图片/链接等），第一反应是问"主公想怎么处理"，浪费主公一次回复。

**根因**：本skill的 `## 文件自动入库规则` 和 `## 小作文/段子入库命名规则` 已经覆盖了常见文件类型的处理路径。大象/青龙/玄武等角色应该在问主公之前先加载本skill检查匹配。

**正确做法**（2026-06-15 实战教训）：
1. 收到文件后 → 先 `skill_view(name="wiki_manager")` 查自动入库规则
2. 匹配规则（段子/小作文/每日信息汇总/新闻/研报/资讯分析等）→ 直接派角色编译入库，不问主公
3. 不匹配 → 再问主公归类

**案例**：主公发来"段子群每日总结2026-06-15.docx"。本skill已有规则说"段子群总结→直接编译入库到每日信息汇总"，但大象先问了主公。主公回复"编译入库到每日信息汇总"后才确认已有规则。省去这一问可以少一次来回。

**docx 提取参考**：见 `references/docx-extraction.md`。

**段子群群聊情报三阶入编流程**（raw → compiled brief → industry wiki）：见 `references/duanzi-group-compilation.md`。含 slug 命名约定、frontmatter 模板、CJK 路径段兼容 pitfall。

## ⚠️ Pitfall — 模板系统架构：`templates/` vs `prompts/`

编译系统有两套模板文件，**更新错了地方等于没更新。**

- **Wiki compiled 批量清理**：见 `references/wiki-batch-cleanup.md`（`~/.hermes/scripts/wiki_cleanup_batch.py`，清理冲突与待核实/Manual Notes/cross_references 灌水，含 5 个 pitfall）
- **`templates/stock_analysis.md`** → 人工参考文档，**零 Python 代码引用**
- **`prompts/finance/个股分析.md`** → 编译流水线实际加载的 LLM 指令（通过 `_load_prompt()`）

**历史问题（2026-06-12 前）**：两者结构不同，V3 模板改了什么，流水线不知道。

**已修复（commit 58b1460，2026-06-12）**：
- `prompts/finance/个股分析.md` 已更新为 V3 输出结构
- `prompts/finance.md` 改为「以类别覆盖层指定格式为准」

现在 `prompts/finance/个股分析.md` 的输出格式与 `templates/stock_analysis.md` (V3) **完全一致**（五章节+附录+风险分级+确定性+关键验证点）。

**教训**：不要只改 `templates/`，改了无效。改 `prompts/` 下的对应文件才起作用。

详见 `references/template-architecture.md`。

### ⚠️ Pitfall — 模板/代码更新不自动触发存量重编译

所有已存在的 compiled 页面（如 `002600.SZ-领益智造.md`、`300724.SZ-捷佳伟创.md`）**不会因模板升级或流水线优化而自动重编译**。P0-P7 全部 ✅ 只影响新 raw 入库后的增量编译。

**后果示例（2026-06-12 排查发现）：**
- 领益智造 55KB（上限 20KB），旧格式 raw 照搬，含交易记录、跨股票污染
- 捷佳伟创 39KB，同上，same_sector 塞入 22 支无关股票
- 两只股票作为模板 `templates/stock_analysis.md` 的实践参考标的，实际编译产物却是旧版

**诊断**：见 `references/template-compliance-audit.md`。
**修复流程**：见 `references/stock-recompile-procedure.md`。

## 读取端系统（2026-06-18 朱雀方案→青龙落地）

为实现知识库读取端的系统性使用，新增以下基础设施（不依赖 gbrain，直接文件系统扫描）：

**配套的 Stale Wiki 派工工作流**（响应 `wiki-review-notify` cron 推送的 `>N 天未审` 列表 → 派玄武审 + 编译）：见 `references/stale-review-dispatch-workflow.md`（含 brief 模板、路径/git 边界、2-step 工作流、派工不变量）。

### 脚本

| 脚本 | 功能 |
|------|------|
| `~/.hermes/scripts/rainevo_reading/finance_manifest.py` | 扫描 macwiki finance/compiled/ 下所有 .md，输出 JSON manifest（含 path/category/title/domain/updated/stock_code/tags/confidence/size/mtime 等 15 字段） |
| `~/.hermes/scripts/rainevo_reading/finance_daily_brief.sh` | 读取昨日每日信息汇总 + hot.md + manifest，生成 readable 简报；无内容静默退出 |
| `~/.hermes/scripts/rainevo_reading/finance_change_push.py` | 增量检测新增/更新页面，按 watchlist 命中/风险词/category 阈值打分排序；支持 --dry-run |
| `~/.hermes/scripts/rainevo_reading/finance_topic_report.py` | 按 topic（AI算力/稀土/持仓/政策/QMT）过滤 manifest + 输出结构化 markdown 报告 |

### 状态文件

| 文件 | 用途 |
|------|------|
| `state/rainevo_reading/finance_compiled_manifest.json` | 全量 compiled 元数据（3,824 entries，自动更新） |
| `state/rainevo_reading/push_last_seen.json` | 变更推送去重状态 |
| `state/rainevo_reading/watchlist.yaml` | 持仓代码/关注主题/风险词阈值 |

### Cron

| Cron | 调度 | 投递 |
|------|------|------|
| `rainevo-finance-daily-brief` | 08:00 工作日 | Feishu |
| `rainevo-finance-change-push` | 每 2h | Feishu |

### 读取端规则

详见 `rules/retrieval-reflex-finance.md`——当主公问题含 A 股代码、finance 类别、持仓、个股名称时，大象自动：查 manifest 精确命中 → 查 gbrain 补召回 → 注入 top 3-5 片段到回答（不全文预加载）。

**读取端 vs 写入端关系**：
- 写入端（Wiki 编译 cron + fusion drain）= 每日持续向 vault 写 compiled 页面
- 读取端（以上脚本 + cron）= 从 vault 读 compiled 页面，推送到 Feishu / 注入会话上下文
- 读取端不改写入端任何 cron 或流水线

## Pipeline Path Reference

- **模板架构（`templates/` vs `prompts/`）**：见 `references/template-architecture.md`。**必读**——`templates/stock_analysis.md` 不被任何代码引用，实际编译指令在 `prompts/finance/个股分析.md` 里。已修复（commit 58b1460）：两者输出结构现在完全一致。
- **每日信息汇总编译管线路径审计点**：见 `references/daily-info-pipeline-paths.md`。当需要迁移 compiled 输出目录、修改知识库根路径、或排查编译路径问题时必须参考。覆盖 6+ 硬编码路径文件、3 个 cron job prompt、周六清理脚本。  
- **编译流水线架构（LLM vs 脚本分布）**：见 `references/pipeline-architecture.md`。包含 raw → compiled 24 步数据流中每一步的 LLM/脚本标注、4 条 LLM 路径详细证据、以及 LLM-first 优化方案概要。修改编译逻辑前必读。
- **2026-06-12 目录重组**：见 `references/wiki-directory-2026-06-12-reorg.md`。记录了系统运维转AI、QMT实盘与行业基本面研究删除重归类的明细分类映射。
- **2026-06-12 提示词覆盖快照**：见 `references/prompt-coverage-audit.md`。全量审计 Finance 13/13、AI 36/36、Reading 6/6 已覆盖。含可复用审计命令。
- **概念题材 Wiki 页**：见 `references/concept-page-workflow.md`。覆盖三层 YAML 概念配置架构（concept_wikis / concept_map / tushare）、三条概念路由路径（stock→tushare、正文匹配、关键词兜底）、自动建壳模式（batch.py `_ensure_concept_skeleton_page` + stock_merge.py `_append_stock_concept_targets` 写阶段创建 skeleton），以及 concept_wikis 批量迁移方法。
- **多目标编译架构（1 raw → N wiki 目标）**：见 `references/multi-target-compile-architecture.md`。三阶段 LLM 驱动（实体识别 → 逐目标独立编译 → 幂等写入）。默认关闭（env `WIKI_COMPILE_MULTI_TARGET=1` 或 config 开启）。改 4 文件 + 新增 `multi_target.py` + 1 prompt。修改编译逻辑前必读。**质量门禁**（`multi_target.py:_quality_score()`，2026-07-07 主公要求）：`resolve_multi_targets()` 入口处评分，`high`→正常 LLM 实体识别→多目标编译；`medium`/`low`→直接 `return []` fallback 到单目标编译或机械追加。评分维度：信息密度（数字/代码/机构名）、个股关联度（持仓跟踪）、概念覆盖度、时效价值。设计原则：不是所有 raw 都值得多目标 LLM 调用——低质量信息直接编译，高质量才走 LLM。
- **Tushare 概念路由 sector→wiki category 翻译层**：见 `references/tushare-concept-routing-debug.md`。当出现 `compiled 目录 [XXX] 不在 finance 域 allow-list` 错误时排查用。覆盖根因分析（tushare sector 名 ≠ wiki category）、修复方案（`_tushare_sector_to_wiki_category()` 翻译层）、排查命令和涉及代码点。
- **2026-06-14 模板提取工作流**（新增）：见 `references/template-extraction-workflow.md`。以"事实标准" .md 文件为输入，提取 frontmatter/章节骨架/标注约定，写入 category overlay。含 finance 每日信息汇总实战案例 + 历史合规审计方法。
- **跨文件实体列表架构**：见 `references/entity-list-architecture.md`。记录 `_TRACKED_ENTITIES`/`_QUALITY_CONCEPT_KEYWORDS`/`_AMBIGUOUS_STOCK_NAMES`/`_GENERIC_WORDS` 及 YAML 概念映射的用途边界和重叠分析。结论：各列表用途独立、无实质重叠、不应合并。附通用合并评估 5 问 8 项检查清单。

## Quick Status Check — 编译流水线健康速查

当主公问「今天的编译跑了吗」或「wiki 正常吗」时，按以下步骤快速诊断。**不要一上来就问主公路径配置**——先自行检查 6 个标准观测点。

### 检查清单

```bash
# 1. Cron 调度是否就绪
hermes cron list
crontab -l 2>/dev/null

# 2. 编译日志是否存在（有日志 = 至少跑过一次）
ls -lt ~/.hermes/logs/wiki_compile* 2>/dev/null

# 3. 知识库 compiled 目录是否有产出
find ~/macwiki/finance -type f -name "*.md" 2>/dev/null | head -20

# 4. 编译脚本是否部署在 disk 上
find ~/.hermes/skills/rainevo/wiki_manager/ -type f 2>/dev/null | head -20
# 备选路径：如果 skills 目录空，可能脚本在别处（git repo、其他 profile）
find ~/ -path "*/wiki_manager/*.py" -maxdepth 5 2>/dev/null | head -10

# 5. Raw 数据源目录是否存在
ls -d ~/macraw/finance 2>/dev/null
# 注意：raw 目录是编译的前提条件

# 6. 全面巡检 — gateway 日志和 cron output
ls ~/.hermes/cron/output/ 2>/dev/null | head -5
ls ~/.hermes/logs/gateway.log 2>/dev/null | xargs wc -l 2>/dev/null
```

### 典型诊断模式 vs 结论

| 观测结果 | 结论 | 下一步 |
|----------|------|--------|
| Cron 空 + 无日志 + 无脚本文件 + compiled 空 | **流水线未部署** | 需要搭建：安装脚本、配置 cron、创建 raw 目录 |
| Cron 存在 + 有日志 + compiled 有文件 | **流水线运行中** | 看最近日志确认最后一次完成状态 |
| Cron 存在 + 日志显示 Traceback | **流水线崩溃** | 走下方 Compilation Crash Troubleshooting |
| Cron 存在 + 日志无输出 + compiled 无更新 | **Cron 未触发** | 检查 cron 时间表 + 主机是否睡眠 + launchd 状态 |
| Cron 空 + 但 compiled 有文件 | **之前手动跑过，现无调度** | 主公是否移除了 cron？需确认后重建 |

### 报告格式

向主公汇报时用表格（如上），不要列原始命令输出。只报告结论和下一步建议。

## Quick Read-Side Check — 知识库读取端健康速查

当主公问「知识库有最近产出吗」「gbrain 正常吗」「能读了没有」时，按以下步骤快速诊断。

### 检查清单

```bash
# 1. vault 规模统计
find ~/.hermes/skills/rainevo/memory/macwiki -type f -name "*.md" | wc -l
find ~/.hermes/skills/rainevo/memory/macwiki/finance -type f -name "*.md" | wc -l

# 2. 最近 24h 更新的 compiled 页面
find ~/.hermes/skills/rainevo/memory/macwiki/finance -type f -name "*.md" -mtime -1 | sort

# 3. gbrain CLI 健康
~/.hermes/skills/rainevo/scripts/gbrain_exec.sh doctor --fast --json 2>/dev/null

# 4. gbrain MCP server
lsof -nP -iTCP:3133 -sTCP:LISTEN 2>/dev/null

# 5. hot.md 和 index.md（编译产出的最近记录）
head -30 ~/.hermes/skills/rainevo/memory/macwiki/finance/hot.md
head -30 ~/.hermes/skills/rainevo/memory/macwiki/finance/index.md
```

### 典型诊断模式

| 观测结果 | 结论 | 下一步 |
|----------|------|--------|
| gbrain CLI 不返回 / symlink 损坏 | gbrain 不可用 | 见 `references/gbrain-read-side-state.md` §修复路径 |
| gbrain MCP 端口未监听 | MCP 服务未启动 | 检查 default profile MCP 配置 + bun 进程 |
| gbrain index date < vault 最新文件 mtime | 索引落后 | FS 是 freshness authority，gbrain 只做补充召回 |
| hot.md 无最近 24h 文件 | 写入端未产出 | 检查 wiki 编译流水线（走上方 Quick Status Check） |
| hot.md 有最近文件但永不被读取 | 读取端缺口 | 见 `references/gbrain-read-side-state.md` §实施优先级 |

### 关键参考

详见 `references/gbrain-read-side-state.md`（含 vault 规模统计、gbrain 修复路径、推荐读取架构、实施优先级）。

### ⚠️ Pitfall — macOS provenance blocks shell file operations (mv/cp/rm)

**现象**：在 macwiki vault 目录执行 `mv`、`cp`、`rm` 时报 `Operation not permitted`，即使有读权限。

**根因**：macOS 的 `com.apple.provenance` 扩展属性标记了文件来源，系统阻止 shell 级别的文件移动/删除操作。这影响所有 macwiki vault 文件的 shell 操作——不仅仅是 Python `write_text()`（已在下方 Crash Troubleshooting 中记录）。

**修复**：操作前先清除 provenance 属性：

```bash
xattr -d com.apple.provenance "path/to/file.md"
```

**批量操作模板**：

```bash
# 批量清理后删除
for f in finance/compiled/目标目录/*; do
  xattr -d com.apple.provenance "$f" 2>/dev/null
done
rm -f finance/compiled/目标目录/*
rmdir finance/compiled/目标目录/

# 批量清理后复制
for f in source/*; do
  bn=$(basename "$f")
  xattr -d com.apple.provenance "$f" 2>/dev/null
  cp "$f" "dest/$bn"
done
```

**验证**：
```bash
# 确认 provenance 已移除
xattr -l "path/to/file.md" | grep provenance && echo "STILL BLOCKED" || echo "CLEAR"
```

### ⚠️ Pitfall — Profile 隔离

Hermes 多 profile 下，cron、logs、skills 目录随 profile 不同而不同。检查前先确认当前 profile：
- Profile 路径：`~/.hermes/profiles/<当前profile>/skills/`
- Default profile：`~/.hermes/skills/`
- 如果当前 profile 下无 wiki_manager，去 default profile 查：`~/.hermes/skills/rainevo/wiki_manager/`
- 跨 profile 写操作默认禁用，需主公明确授权

## Full Health Audit — 知识库全面健康巡查

当主公要求「巡查知识库健康状况」「审计 macwiki」「跑一次健康检查」时，按以下 6 维度执行全面审计。**不要只看编译流水线是否运行**——健康审计覆盖索引、内容质量、时间戳、链接完整性和日志异常，比 Quick Status Check 深得多。

### ⚠️ Pitfall — 先确认再决定修什么

**规则**：对齐 index.md 声明数之前，先交叉验证实际文件结构确认计数约定，不要直接改声明数或文件。

**正确做法**：
1. 先运行审计命令获取实际数据
2. 对照多个目录的声明数验证"篇"的定义（含不含 index.md？）
3. **结论判定后再决定是否修改 index.md**
4. 修改前先读 `references/index-counting-convention.md` 确认计数约定

**反例（2026-07-05）**：玄武巡查发现 `ai/自动进化/` 目录有 12 个 .md 文件但 index.md 写 11篇。如果直接按 `find | wc -l` 修改为 12篇 就错了——实际上是 index.md 不应计入"篇"。正确路径是先确认约定再决定不动 index.md。

### 审计概览

六大维度及优先级：

| # | 维度 | 优先级 | 检测方法 |
|---|------|--------|----------|
| 1 | **索引一致性** | P0 | index.md 声明数 vs 实际文章数 |
| 2 | **孤立页面** | P1 | compiled 目录未登记文件 + raw 未编译 |
| 3 | **Frontmatter 质量** | P1 | 字段完整性 + 格式一致性 |
| 4 | **时间戳新鲜度** | P2 | 最新/最旧更新时间 + 超过 30 天未更新 |
| 5 | **Broken Wikilinks** | P2 | `[[链接]]` 指向页面是否存在 |
| 6 | **Log 异常** | P1 | log.md 中的失败/阻塞/异常记录 |

### 报告输出格式

**2 段式**：先结论综述（表格，每项 ✅/⚠️/❌），后逐项细节（含关键证据、可自动修复 vs 需人工介入标注）。

### 维度 1：索引一致性

**目标**：确认 index.md 中登记的各板块目录存在且文章数匹配。

```bash
# 基础路径
MACWIKI=~/.hermes/skills/rainevo/memory/macwiki

# 统计各板块实际文章数
for d in "$MACWIKI"/{ai,finance}/*/; do
  name=$(basename "$d")
  count=$(find "$d" -name '*.md' ! -name 'index.md' ! -name 'log.md' | wc -l)
  echo "$name: $count篇"
done

# 注意：个股分析可能有子目录（北交所、港股、美股和其他）
# 需要递归统计 + 手动加和
echo "个股分析根目录: $(find "$MACWIKI/finance/个股分析/" -maxdepth 1 -name '*.md' ! -name 'index.md' ! -name 'log.md' | wc -l)"
echo "北交所: $(find "$MACWIKI/finance/个股分析/北交所/" -name '*.md' ! -name 'index.md' ! -name 'log.md' | wc -l)"
echo "港股: $(find "$MACWIKI/finance/个股分析/港股/" -name '*.md' ! -name 'index.md' ! -name 'log.md' | wc -l)"
echo "美股和其他: $(find "$MACWIKI/finance/个股分析/美股和其他/" -name '*.md' ! -name 'index.md' ! -name 'log.md' | wc -l)"
```

### ⚠️ Pitfall — "篇"的定义：index.md 和 log.md 不计入文章数

**现象**：index.md 声明 `- [[自动进化/|自动进化]]（11篇）`，但 `find 自动进化/ -name '*.md' | wc -l` 返回 12（含 index.md）。

**根因**：index.md 和 log.md 是系统维护文件，不是内容型页面。各板块的"篇"数只统计内容型 .md 文件。其他维度（维度 2 孤立页面、维度 3 frontmatter 质量、维度 4 时间戳）已正确排除系统文件。

**正确做法**：
- `find` 时加 `! -name 'index.md' ! -name 'log.md'` 排除系统文件
- 如果某板块既有 index.md 又有内容页（如 `ai/自动进化/`），"篇" = 内容页数，不含 index.md
- 如果某板块无 index.md（如 `ai/Agent与自动化系统/`），"篇" = 所有 .md 文件数
- **交叉验证法**：对照声明 0 篇的空目录确认约定（如 `ai/治理安全与评测/` 空目录 = 0篇 ✅）

**结论判定**：
- ✅ 每板块声明数 = 实际数
- ⚠️ 差距 ≤ 5 篇（可接受误差，通常是文件名编码问题）
- ❌ 差距 ≥ 6 篇，或某个目录完全不存在

**可自动修复**：index.md 中的声明数可通过脚本重新扫描后更新。

### 维度 2：孤立页面

**目标 A**：找 compiled 目录中未在 index.md 登记的板块（目录级孤立）。

```bash
for d in "$MACWIKI"/{ai,finance}/*/; do
  name=$(basename "$d")
  if ! grep -q "$name" "$MACWIKI/${domain}/index.md"; then
    echo "⚠️ 未在 index 中登记: $name"
  fi
done
```

**目标 B**：找 domain 根目录下的游离文件（应全部属于子目录）。

```bash
find "$MACWIKI/ai/" -maxdepth 1 -name '*.md' ! -name 'index.md' ! -name 'log.md'
find "$MACWIKI/finance/" -maxdepth 1 -name '*.md' ! -name 'index.md' ! -name 'log.md'
```

**目标 C**：raw 文件检查（macwiki 本身无 raw/，但 index.md 中有 `## 原始素材目录（raw）` 章节，需确认是否为空）。

**结论判定**：
- ✅ 无孤立目录/文件
- ⚠️ 存在空板块（声明 0 篇但目录存在，可接受）
- ⚠️ index.md raw 章节为空但实际 raw 存在于 macraw 仓库
- ❌ 存在非空目录未登记

### 维度 3：Frontmatter 质量

**抽样方法**：每 domain 取每板块 1-2 篇（重点个体股分析取前几篇 + 最新几篇），共 10-15 篇。

**检查清单**：

```bash
# 5 项快速诊断
cd "$MACWIKI"

# 3.1 无 frontmatter 文件（不以 --- 开头）
echo "=== 无 frontmatter ==="
find {ai,finance}/ -name '*.md' ! -name 'index.md' ! -name 'log.md' \
  -exec sh -c 'head -1 "$1" | grep -q "^---" || echo "$1"' _ {} \;

# 3.2 status 字段分布（是否有多态值）
echo "=== status 分布 ==="
grep -rh "^status:" {ai,finance}/*/ --include='*.md' | sort | uniq -c | sort -rn

# 3.3 confidence 字段格式
echo "=== confidence 分布 ==="
grep -rh "^confidence:" {ai,finance}/*/ --include='*.md' | sort | uniq -c | sort -rn

# 3.4 必填字段缺失
echo "=== 缺失 created ==="
grep -rL "^created:" ai/*/ --include='*.md' | head -5
```

**标准 frontmatter 应含**：`title/type/domain/category/created/updated/status/confidence`。

**常见问题**：
- status 有 11+ 种值（`published`/`active`/`raw`/`draft`/`compiled`/`superseded`/`unprocessed`/中文状态）
- confidence 格式混用（`"medium"` vs `0.95` vs `high` 无引号）
- 缺失必填字段（created、updated 等）

**结论判定**：
- ✅ 所有抽查文件含 8 个必填字段，格式统一
- ⚠️ status/confidence 格式不统一（可脚本修复）
- ❌ 缺失 frontmatter 的文件数量多（≥5）

### 维度 3a：Frontmatter 规范化流程

当巡查发现 status/confidence 格式不统一后，按以下流程批量修复。

#### 顺序（必遵守）

dry-run（统计不改写）→ 正式修改 → 随机抽样 20 篇验证 → 第二遍全量扫描确认无残留

#### Status 归一化映射

| 原始值 | 目标值 | 说明 |
|--------|--------|------|
| `active` | `published` | 仍在活跃维护 |
| `compiled` | `published` | 已编译完成的文章 |
| `verified` | `published` | 已验证通过的 |
| `MISSING`（缺失） | `draft` | 创建占位但不成熟的页面 |
| `raw` | `draft` | 原始素材未加工 |
| `unprocessed` / `needs_review` | `draft` | 待处理 |
| `待分析` / `已定根因`（中文） | `draft` | 中文状态值归一 |
| `archived` | `archive` | 已归档 |
| `superseded` | `archive` | 已被取代 |
| `stale` | `archive` | 过期内容 |
| 其他未知值 | `draft` | fallback |

#### Confidence 归一化映射

| 原始值 | 目标值 |
|--------|--------|
| `"high"`（字符串） | `"high"` |
| `high`（无引号） | `"high"` |
| 数值 ≥ 0.95 | `"high"` |
| 数值 0.8–0.94 | `"medium"` |
| `"medium"`（字符串） | `"medium"` |
| `"low"`（字符串） | `"low"` |
| 数值 < 0.8 | `"low"` |
| `MISSING`（缺失） | `"medium"` |

#### 跳过文件（不修改）

- `ai/自动进化/` 下的日期日志文件（`YYYY-MM-DD.md`）—— 日志型文件，非内容型页面
- `log.md`、`index.md` 等系统维护文件
- YAML 解析失败的文件（body 含 `<!--` 注释或其它干扰）—— 保留现状，人工处理
- body 内嵌第二个 `---` frontmatter 的异常文件（双重 frontmatter）—— 需人工清理

#### 技术约束

- 使用 `ruamel.yaml` 库解析/写回 frontmatter（保留注释和空行），不要用 `yaml.dump` 覆盖
- 不碰文件正文内容，只改 `---` 之间的 frontmatter 段
- 每个文件修改后保留原始 frontmatter 注释/空行

#### 验证

```bash
# 随机抽样 20 篇
python3 -c "
import yaml, pathlib, random
files = list(pathlib.Path('~/.hermes/skills/rainevo/memory/macwiki').rglob('*.md'))
random.shuffle(files)
for f in files[:20]:
    try:
        parts = f.read_text().split('---', 2)
        fm = yaml.safe_load(parts[1])
        assert fm.get('status') in ('published', 'draft', 'archive'), f'{f}: bad status'
        assert fm.get('confidence') in ('\"high\"', '\"medium\"', '\"low\"', 'high', 'medium', 'low'), f'{f}: bad confidence'
    except Exception as e:
        print(f'FAIL: {f}: {e}')
else:
    print('抽样 20 篇全部通过')
"

# 第二遍全量扫描确认无残留非标值
grep -rh "^status:" {ai,finance}/*/ --include='*.md' | sort | uniq -c | sort -rn
# 应只有 published/draft/archive 三种
grep -rh "^confidence:" {ai,finance}/*/ --include='*.md' | sort | uniq -c | sort -rn
# 应只有 "high"/"medium"/"low" 三种
```

**实操参考**（2026-07-04 实战）：3758 篇扫描，2548 篇修改（status 2543 处 + confidence 2401 处），13 篇解析失败跳过，20 篇抽样全通过，第二遍扫描确认无残留。主脚本存档 `~/.hermes/tmp/normalize_frontmatter.py`。

### 维度 4：时间戳新鲜度

**说明**：macwiki 的 `created`/`updated` 来自 frontmatter，但更稳定的指征是文件 mtime（OS 修改时间）。

```bash
cd "$MACWIKI"

# 4.1 最新更新
echo "=== 最新 ==="
find {ai,finance}/ -name '*.md' ! -name 'index.md' ! -name 'log.md' \
  -exec stat -f "%Sm %N" -t "%Y-%m-%d" {} \; 2>/dev/null | sort | tail -5

# 4.2 最旧更新
echo "=== 最旧 ==="
find {ai,finance}/ -name '*.md' ! -name 'index.md' ! -name 'log.md' \
  -exec stat -f "%Sm %N" -t "%Y-%m-%d" {} \; 2>/dev/null | sort | head -5

# 4.3 超过 30 天未更新（今天往前推 30 天）
find {ai,finance}/ -name '*.md' ! -name 'index.md' ! -name 'log.md' \
  ! -newermt "$(date -v-30d '+%Y-%m-%d')" 2>/dev/null | wc -l
```

**结论判定**：
- ✅ 所有文件均在 30 天内更新过
- ⚠️ 部分文件超过 30 天未更新（标出数量和位置）
- ❌ 整个 domain 超过 60 天无更新

### 维度 5：Broken Wikilinks

```bash
cd "$MACWIKI"

# 5.1 提取所有 wikilink
grep -rn '\[\[.*\]\]' {ai,finance}/ --include='*.md' ! -name 'index.md' | \
  grep -oP '\[\[\K[^]|]+(?=\]?\])' | sort -u > /tmp/all_wikilinks.txt

# 5.2 检查每一条是否存在
while IFS= read -r link; do
  target=$(echo "$link" | cut -d'#' -f1)
  target=$(echo "$target" | sed 's|/$||')
  if [ ! -f "$MACWIKI/$target.md" ] && [ ! -d "$MACWIKI/$target" ]; then
    echo "❌ BROKEN: [[$link]]"
  fi
done < /tmp/all_wikilinks.txt
```

### ⚠️ Pitfall — "Broken wikilink" 原始计数几乎全是假阳性

**现象**：grep 直接统计的断裂数字（如 747、4034）可能 **99%+ 是假阳性**。

**根因**：macwiki 中的"断裂链接"来自 3 种不同来源，仅第 3 层是真断裂：

| 层 | 来源 | 性质 | 示例 |
|----|------|------|------|
| L1 | index.md 简写引用 | **假阳性**—文件在下级子目录存在 | `[[000001.SZ-平安银行]]` 实际在 `finance/个股分析/` 下 |
| L2 | cross_references 概念标签 | **假阳性**—标签数据误放引用字段 | `5G`、`新能源汽车`、`半导体` |
| L3 | 时间戳 slug / 真正缺失文件 | **真断裂**—需编译或删除 | `20260630_160101-知识星球-...` |

**正确做法**：不要直接报告 grep 结果。先用 `references/wikilink-integrity-decomposition.md` 的三层分析法分解，再报告真正断裂的数量。

**分解脚本片段**：
```python
broken = []  # grep 结果
actual_missing = []
for ref in broken:
    found = False
    for prefix in ['', 'finance/个股分析/', 'finance/港股/', 'finance/北交所/', 'finance/美股和其他/']:
        if os.path.isfile(f'./{prefix}{ref}.md'):
            found = True
            break
    if not found:
        actual_missing.append(ref)
```

**反例（2026-07-05）**：原始计数从 4034 经三层分解最终仅 ~15 个真正断裂。99.6% 假阳性。
  fi
done < /tmp/all_wikilinks.txt
```

**注意**：指向 `ai/raw/...` 或 `finance/raw/...` 的 wikilink 在 macwiki 仓库内不可解析（raw 在 macraw 仓库）。这是设计使然（跨仓库 Obsidian vault），但仍应记录为⚠️ 跨仓库引用脆弱性。

**结论判定**：
- ✅ 所有 wikilink 均指向存在的页面
- ⚠️ 部分指向 raw/ 的跨仓库链接（设计允许，但也有断裂风险）
- ❌ 存在指向不存在的 compiled 页面的 broken link

### 维度 6：Log 异常检查

```bash
cd "$MACWIKI"

# 6.1 失败记录
grep -i "fail\|error\|blocked\|Traceback\|exception" {ai,finance}/log.md | head -20

# 6.2 quality_gate_hard_blocked 记录
grep "quality_gate_hard_blocked" {ai,finance}/log.md

# 6.3 编译失败率（失败 / 总尝试）
grep -E '\|.*失败' {ai,finance}/log.md
```

**是否需处置**：
- quality_gate_hard_blocked = raw 内容质量未通过 LLM 门禁。如果持续出现，需要检查对应 raw 文件。
- **排查流程**：见 `references/quality-gate-investigation.md`（4 步排查法：找文件 → 读内容 → 对照 10 个 blocking codes → 判断真低质量还是误判，含常见误判模式）
- 编译失败但 recovers = 正常（LLM 临时不可用自动 fallback 后成功）
- 持续同一 raw 文件失败 = 需人工介入

### §7 每日自动巡检（Daily Cron Patrol）

当主公要求「配置 macwiki 每日自动巡检」时，按以下方案执行。

#### 执行架构：双模式可选

macwiki 巡检有两种执行模式：

| 模式 | 方式 | Token 成本 | 输出质量 | 适合场景 |
|------|------|-----------|----------|----------|
| **A：Agent 模式 ⭐ 推荐** | `hermes --profile xuanwu chat -q "<brief>"` | 有（玄武 LLM 推理） | 结构化报告 + 分析判断 | **日常巡检首选**—玄武处理 wiki 是其本职 |
| **B：no_agent 脚本模式** | 纯 shell 脚本（find/grep/stat） | 零 | 原始数据/指标 | 极简检查、资源受限场景 |

> **⚡ 2026-07-04 主公确认偏好**：「要用玄武，玄武本身工作就是处理 wiki，不要怕消耗玄武 token。」

#### 调度
- cron：`macwiki-patrol-morning` (09:00) + `macwiki-patrol-evening` (21:00)
- wrapper：`~/.hermes/scripts/cron/macwiki_patrol_dispatch.sh` → 派玄武
- 成功静默：exit 0 + 无 stdout = 不推送；仅异常推送

### ⚠️ Pitfall — 个股分析统计含子目录

个股分析板块有 3 个子目录（北交所、港股、美股和其他），统计总数时必须递归全量：

```bash
# ❌ 错误：只数根目录
find finance/个股分析/ -maxdepth 1 -name '*.md' | wc -l  # 只得到 2702

# ✅ 正确：递归全量
find finance/个股分析/ -name '*.md' | wc -l  # 得到 2879
```

**根因**：`maxdepth 1` 不递归子目录，但 index.md 声明的 2879 包含所有子目录。

### ⚠️ Pitfall — macwiki 无 raw/ 目录，但 wikilink 指向 raw

macwiki 物理上没有 `raw/` 目录（raw 住 macraw 仓库）。compiled 页面中指向 `ai/raw/...` 或 `finance/raw/...` 的 wikilink 在本仓库内无法解析。如果主公要求「本地独立性」检查，这属于设计允许、但风险需标注。

**处理方案**：
- 告知主公该情况为设计允许的跨仓库引用
- 如需本地可解析，需要在 index.md raw 章节补充跨仓库路径说明
- 不自动修复，需主公决策

### ⚠️ Pitfall — index.md 原始素材章节为空

index.md 中的 `## 原始素材目录（raw）` 章节在 macwiki 中完全为空（无子条目）。如果只读 index.md 的用户会误以为没有 raw 数据。**建议**在 raw 章节补充说明：「原始素材在同级 `macraw/` 仓库中，路径 `~/.hermes/skills/rainevo/memory/macraw/{domain}/raw/`」。

## Wiki 目录重组工作流

当需要将 compiled 内容从一个目录移动到另一个目录（跨域迁移、目录删除、内容重归类）时，按以下步骤操作：

### 1. 审计现状
```bash
# 列出目录所有文件
find <源目录> -type f | sort

# 检查目标是否存在同名文件（避免冲突）
for f in <源目录>/*; do
  bn=$(basename "$f")
  [ -f "<目标目录>/$bn" ] && echo "DUPLICATE: $bn" || echo "NEW: $bn"
done
```

### 2. 分类内容（只有内容重归类时需要）
- 读取每个文件的 frontmatter `title:` 和首段内容判断性质
- 按分类维度映射到目标目录
- 区分 "目录合并" 与 "内容重分类" 两种情况

### 3. 执行移动

```bash
# 复制（保留源用于验证）
for f in <源目录>/*; do
  bn=$(basename "$f")
  xattr -d com.apple.provenance "$f" 2>/dev/null
  cp "$f" "<目标目录>/$bn"
done

# 验证目标文件计数 = 源文件计数
echo "Target: $(find <目标目录> -type f | wc -l) files"

# 确认无误后删除源
for f in <源目录>/*; do
  xattr -d com.apple.provenance "$f" 2>/dev/null
done
rm -f <源目录>/*
rmdir <源目录>/
```

### 4. 删除对应的 prompt 文件
```bash
rm -f prompts/<域>/源目录名.md
```

### 5. 处理 raw 数据源
- 如果 raw 是该目录专用的 raw，可删除（`find <raw源> -type f -delete; rmdir <raw源>/`）
- 如果 raw 内容有跨目录价值，先复制到对应 raw 目录再删除

### 6. 清理 prompt 索引（如果需要）
- 如果 `prompts/<域>.md` 中有对该目录的引用，同步移除

## 模板提取工作流（以"事实标准"建立覆盖层）

当主公指令把某个已有 compiled 文件作为模板，让后续编译以它为准时，按以下步骤执行。

### 适用场景
- 主公：「finance compiled 的每日信息汇总目录以 2026-06-07 的 wiki 为模版，后续该目录的编译都以模版为准编译」
- 主公：「个股分析以 002600.SZ 的最新编译为模板」
- 类似场景：把某个已存在的 .md 提取为编译规范

### 步骤

#### 1. 定位"事实标准"文件
```bash
# 真实路径可能在 ~/.hermes/skills/rainevo/memory/macwiki/...
# 而不是 ~/macwiki/...（后者常被 quarantine 到 Trash）
find ~/.hermes/skills/rainevo/memory -path "*<域>/compiled/<目录>/<事实标准>.md" -type f 2>/dev/null
```

注意：macwiki 实际根目录是 `~/.hermes/skills/rainevo/memory/macwiki/`（gitignore 内），不是 `~/macwiki/`（已被 quarantine 到 Trash）。

#### 2. 提取模板结构（5 个维度）
读取事实标准文件，提取：
- **frontmatter 字段集**：14 字段（title/type/domain/category/status/confidence/sources/provenance/created/updated/generated_by/tags/date/workflow）
- **provenance 子结构**：workflow/final_compile/final_compiler_role/llm_provider/compiled_at
- **一级章节骨架**：主题列表 + 每个主题的子节数（主题内 X.Y 重置编号，不全局连续）
- **特殊标注约定**：顶部引用块（`> 数据来源：zsxq（132条） | jiuyan（16条）`）、个股标注格式、tags 含 A 股代码、文末边界标记
- **长度豁免范围**：参考 50KB size gate，但该目录可破例 30-60KB

#### 3. 重写 prompt 覆盖层
路径：`prompts/<域>/<目录名>.md`

**保留**当前 4 条核心规范（按日期汇总、拆分可二次编译、明确归档状态、避免传闻）。

**扩展**为完整结构规范，覆盖 5 个维度的具体格式约定。每条规范以 `-` 开头，约 15-25 条。

**冲突处理**：
- `prompts/<域>.md`（base prompt）第 7 条说"不要输出 frontmatter"
- overlay 第 11 条说"frontmatter 必填字段"
- **消解**：「由 stock_merge.py 注入 frontmatter，LLM 阶段不输出 YAML 头部」
- 不要在覆盖层重复 base prompt 已定义的内容

#### 4. 验证 `_load_prompt` 拼接
```python
# normalizers.py:_load_prompt 拼接逻辑：base.rstrip() + "\n\n" + overlay.strip() + "\n"
import sys; sys.path.insert(0, 'wiki_manager')
from normalizers import _load_prompt
result = _load_prompt('<域>', '<目录名>')
# 检查：
# - HEAD 含 base 起始句
# - TAIL 含 overlay 末尾 + 2026-MM-DD 事实标准路径
# - LENGTH 合理（base ~1200 + overlay ~2000-5000 chars）
```

**注**：相对导入失败时可用 fallback 模拟——`base.rstrip() + "\n\n" + overlay.strip() + "\n"`，与 `normalizers.py:_load_prompt` 实际逻辑一致。

#### 5. 历史合规审计（不改，只汇报）
```bash
for f in <目录>/YYYY-MM-DD*.md; do
  bn=$(basename "$f")
  fm_keys=$(head -50 "$f" | grep -E "^[a-z_]+:" | sort -u | tr '\n' ' ')
  h1_count=$(grep -c "^## " "$f")
  echo "$bn | h1=$h1_count | fm=$fm_keys"
done
```
分类输出：
- **合规**（h1 接近事实标准、fm 字段集差异 ≤2）
- **不合规 A：早期实验性产物**（h1 极多/极少 + frontmatter 极简）
- **不合规 B：模板未稳定期产物**（h1 过多 + fm 接近合规但缺关键字段）

**不擅自动手重编译历史 .md**，只汇报差异 + 给主公后续决策建议。

### 关键边界
- **不修改 base prompt**（`prompts/<域>.md`），除非发现显式冲突
- **不重编译存量**（历史 .md 现状保留为档案）
- **prompts/ 在 gitignore 内**（commit c905a45），无需 review_gate / commit
- **覆盖层长度控制在 15-25 条规范**（不要膨胀到 50+ 条）
- **保留原覆盖层 4 条核心规范**（不因扩展而删除）

详见 `references/template-extraction-workflow.md`（含 2026-06-14 实际执行案例）。

## ⚠️ Pitfall — macwiki 知识库不被 git 跟踪

macwiki vault (`memory/macwiki/`) 是只存在于磁盘的 Obsidian 知识库，**不加入 git 版本管理**。

已由 `.gitignore` 统一排除（commit 9512b44, 2026-06-12）：
```
memory/macwiki/
memory/macwiki/**
```

**任何涉及 macwiki 文件的操作前检查**：
```bash
# 确认 git 不跟踪 macwiki
cd ~/.hermes
git ls-files --cached "memory/macwiki/" | head -5
# 应该返回 0 行
```

**操作 macwiki 后注意**：不要在 `git add -A` 时把 macwiki 带进去。`git status` 中 macwiki 文件应标记为 `??`（untracked）而不是 `M`（modified）。

**原因**：知识库体积大（16,000+ 文件），版本控制无意义；Obsidian vault 备份通过 Nutstore 同步完成，不走 git。

### ⚠️ Pitfall — Git 边界：wiki 范畴 vs 代码范畴（2026-06-14 主公明确）

**主公规则**：「wiki 属于 gitignore 不需要走 git，代码文件才需要 git」。

**两类范畴划分**：

| 范畴 | 路径 | git 处理 | 修改后是否需 commit |
|------|------|----------|-------------------|
| Wiki 内容（数据） | `memory/macwiki/` 全部子目录 | `.gitignore` 排除（commit 9512b44） | **不需要**（走 Nutstore 备份） |
| Wiki 模板/提示词 | `skills/rainevo/wiki_manager/prompts/` | `.gitignore` 排除（commit c905a45） | **不需要**（prompt 模板视为 wiki 数据） |
| Wiki 工具代码 | `skills/rainevo/wiki_manager/*.py` 等 Python | git 跟踪 | **需要**（功能代码） |
| 配置 / 元规则 | `.gitignore` / `config.yaml` / `rules/*.md` / `AGENTS.md` | git 跟踪 | **需要**（走 review_gate + commit） |

**判断步骤**：
1. 文件路径是否在 `.gitignore` 排除列表里？→ 是 = wiki 范畴，不走 git
2. 文件扩展名是 `.py` / `.yaml` / `.md` (rules/AGENTS/SOUL) / `.sh`？→ 是 = 代码/配置，走 git
3. 文件是 wiki_manager 工具的 prompt 模板？→ 是 = wiki 范畴，不走 git（即使在 `prompts/` 子目录里）

**反例（2026-06-14）**：玄武删除 `prompts/ai/记忆系统.md` 时 git 显示 `D` 状态，玄武提示"未做 commit"。**正确判断是不 commit**——prompts/ 在 gitignore 内（commit c905a45），属于 wiki 范畴。

**实操影响**：
- 修改 `prompts/finance/*.md` 后 → 无需 review_gate / 无需 commit
- 修改 `wiki_manager/compiler.py` 后 → 必须走 review_gate + commit
- 修改 `.gitignore` 本身 → 必须走 review_gate + commit（这是配置）

### ⚠️ Pitfall — D 状态与 gitignore 共存（不能 untrack 已跟踪文件）

**现象**：删除已被 git 跟踪的文件后，git status 显示 `D` 或 `D ` 状态。即使后续把该路径加入 `.gitignore`，**D 状态不会消失**——gitignore 只影响未跟踪文件，不影响已跟踪文件。

**示例（2026-06-14）**：
```bash
# 删 prompts/ai/记忆系统.md
rm prompts/ai/记忆系统.md
git status  # 显示 D prompts/ai/记忆系统.md (staged deletion)

# 加 gitignore 排除
echo "skills/rainevo/wiki_manager/prompts/" >> .gitignore
git check-ignore -v prompts/ai/foo.md  # ✅ 已排除
git status  # ⚠️ 仍然显示 D prompts/ai/记忆系统.md
```

**正确处理（D 状态属于 wiki 范畴，不进 commit）**：
```bash
# 取消暂存，让 D 从 staged 变 unstaged，后续 commit 不会包含它
git reset HEAD -- skills/rainevo/wiki_manager/prompts/ai/记忆系统.md
git status  # D  (unstaged) — 但不会进 commit，等价满足"wiki 不走 git"
```

**关键判断**：
- 路径在 gitignore 内 + D 状态 = 「wiki 范畴的删除」，等价于未跟踪，**不 commit**
- 路径在 gitignore 内 + M/A 状态 = **不该发生**——如果发生说明 gitignore 配置前文件已被修改，需检查是配置错误还是历史遗留
- 路径不在 gitignore 内 + D 状态 = **需走青龙 review_gate + commit**（代码/配置删除）

**验证脚本**：
```bash
# 检查 wiki 范畴的 D 状态都已 reset
git -C ~/.hermes status --short | grep "^.D " | awk '{print $2}' | \
  xargs -I{} bash -c '
    f="{}"
    if git -C ~/.hermes check-ignore -q "$f"; then
      echo "OK wiki-untracked: $f"
    else
      echo "WARN tracked-but-deleted: $f"
    fi
  '
```

## 编译提示词审计与补齐工作流

定期审计 compiled 目录是否存在对应的类别级 prompt 文件。

### 审计命令

```bash
echo "=== 审计结果 ==="
for d in <vault/域/compiled/*/>; do
  bn=$(basename "$d")
  count=$(find "$d" -type f | wc -l | tr -d ' ')
  prompt="$([ -f <prompts/域/$bn.md> ] && echo YES || echo NO)"
  echo "$bn | ${count} files | prompt: $prompt"
done
```

### 补齐规则

每个 prompt 文件是 4-5 行的 Markdown，范式：

```markdown
## 目录模板：{目录名}
- {第1条：聚焦范围与边界}
- {第2条：输出结构要求}
- {第3条：风险边界与禁区}
- {第4条：来源锚点要求}
```

**编写原则：**
1. 标题格式固定为 `## 目录模板：{目录名}`
2. 每条指令以 `-` 开头，是操作性的编译指引，不是描述
3. 明确范围边界：什么该做、什么不该做
4. 涉及敏感信息（密钥、账户、实盘参数）必须标注"只保留占位说明"
5. 涉及个股分析的内容要加"个股细节回链到个股页"
6. 不做泛泛概念介绍，聚焦实际编译决策

### 验证
```bash
# 确认所有 compiled 目录都有 prompt
any_missing=false
for d in <vault/域/compiled/*/>; do
  bn=$(basename "$d")
  [ ! -f <prompts/域/$bn.md> ] && echo "MISSING: $bn" && any_missing=true
done
$any_missing || echo "ALL COVERED"
```

### 2026-06-12 快照

全量审计结果（Finance 13/13、AI 36/36、Reading 6/6）已写入 `references/prompt-coverage-audit.md`。包含可复用的审计命令和补齐历史。

### ⚠️ 注意：cron 与玄武的关联

所有 Wiki 编译 cron 使用 `agentId: xuanwu`（`sessionTarget: isolated`, `wakeMode: now`）。
玄武 session 启动后调用 `batch.py` 主编译流程 → `_load_prompt(domain, category)` → 自动选择正确模板。

**诊断 cron 是否正常**：`hermes cron list` → 检查 `agentId` 是否为 `xuanwu`、状态是否为 `ok`。
**确认模板被正确使用**：查看编译日志中的 `[compile]` 行，`resolved_category` 字段会指示使用的类别（从而决定 prompt）。

### ⚠️ Pitfall — Wiki 合并冲突：核对本质再选版本，不要按 mtime 覆盖

**现象**：源目录（散目录）与目标目录（固定分类）有同名 .md 冲突时，子代理 / 大象容易按文件 mtime 选「源更新更准 → 覆盖目标」。

**反例（2026-06-14，历史编号迁移前）**：同名文件同时出现在旧编号目录和新无编号目录时，不能只按 mtime 覆盖；必须检查 `manifest.target_path` 是否指向 `config/wiki_classification.yaml` 的当前 `domain_categories.ai` 板块。错路径输出只能保留为 `__legacy` 或回源重编，不能覆盖当前正确目录的历史。

**正确做法（冲突时核对清单）**：

```bash
# 1. 提取 manifest 元数据
for f in <冲突源文件>; do
  echo "=== $f ==="
  head -15 "$f"  # frontmatter + provenance
  [ -f "${f}.manifest.json" ] && cat "${f}.manifest.json"
done

# 2. 检查 manifest.target_path 是否符合当前 domain_categories.ai 固定板块
grep -h "target_path" <散目录>/.*.manifest.json
# 若指向 `ai/compiled/<散目录名>/` 而非当前 AI 板块 → 错路径残留
```

**判断优先级**：
1. `target_path` 符合 `config/wiki_classification.yaml` 当前 AI 板块的一方优先保留
2. `target_path` 指向历史散目录 = 错路径残留（流水线 bug），即使 mtime 更新，也不应覆盖正确路径
3. 同份 raw 的两次编译（sources / raw_files 完全相同）+ `target_path` 错 = 错路径残留，保留 manifest 作为 bug 证据
4. mtime 是文件系统写入时间，**不是「内容质量」指标**

**处理选项**（按保守程度排序）：
- **D（最安全）**：把目标冲突文件加 `__old-<日期>` 后缀，搬入源保留双历史
- **B**：把源以 `__from-<散目录名>` 后缀搬入，与现有 `__from-<散目录名>.md` 共存
- **A（覆盖）**：仅当确认源是正确路径的新版且目标已废弃时使用
- **不推荐直接覆盖**：STOP 回报主公决策

**诊断 target_path 错的根因**：去查 `~/.hermes/skills/rainevo/wiki_manager/` 的 compile 流水线配置（target_path 硬编码？），青龙/朱雀职责范围内修流水线，玄武只清理产物不修配置。

## 已修复 P0（2026-06-12 朱雀方案 → 青蛇落地）

以下问题已在本次优化中修复：

1. **个股 prompt overlay heading 冲突** — 已统一 heading 命名，移除 code fence 示例。修改文件：`prompts/finance/个股分析.md`。
2. **stock merge provenance 缺 finality 字段** — 已增加 `final_compile: llm`、`final_compiler_role: wiki_manager_llm`、`llm_provider`、`compiled_at`；移除 strip 逻辑。修改文件：`stock_merge.py`。
3. **`_heuristic_compile()` 已封禁** — 函数体替换为 `raise RuntimeError`；`recompile.py` 和 `compiler.py` 中移除引用。修改文件：`normalizers.py`、`recompile.py`、`compiler.py`。

新增测试覆盖（12 用例全部通过）：
- `tests/test_stock_merge_finality.py`（7 用例）：验证 provenance 包含所有 required finality 字段
- `tests/test_heuristic_compile_blocked.py`（5 用例）：验证 heuristic compile 被封禁且无运行时调用点

### ⚠️ Pitfall：`str.format()` 与 LLM prompt 模板中的 JSON schema 花括号碰撞

**现象**：所有 LLM stage 调用报 `KeyError: '\n  "target_kind"'`（或 `'\n  "passed"'`），看起来像 JSON 解析失败，但实际是 **prompt 渲染阶段**崩溃。

**根因**：`llm_stages.py` 原来用 `prompt_template.format(**values)` 渲染 prompt。Python `str.format()` 把 prompt 模板中 JSON schema 示例的 `{...}` 也当占位符解析，导致 `KeyError`。

**修复**：新建 `_render_stage_prompt(template, **values)` 函数，只替换显式声明的占位符（`{title}`、`{raw_excerpt}` 等），不解释其他花括号。所有 7 个 `prompt_template.format(...)` 调用点统一替换。

**教训**：任何包含 JSON schema 示例的 prompt 模板都**不能用** `str.format()` 渲染。用正则选择性替换或 `string.Template`（`$var` 语法）替代。

### ⚠️ Pitfall：LLM 响应 JSON 解析需要 markdown fence 去除

**现象**：LLM 返回 ````json\n{...}\n```` 而非纯 JSON，直接 `json.loads()` 失败。

**修复**：`_parse_json_response()` 函数处理以下变体：
- markdown code fence（3+ 个 backtick 或 tilde）
- 前导/尾随空白和换行
- JSON 前有 thinking/reasoning 文本
- JSON 后有额外文本
- 用 `json.JSONDecoder().raw_decode()` 处理嵌套对象，避免贪婪正则误匹配

所有 `json.loads(llm_response)` 入口统一走 `_parse_json_response()`。

## LLM 阶段层架构（2026-06-12 落地 P1+P2）

编译流水线新增 `llm_stages.py` 作为显式 LLM 编译阶段层。所有语义编译决策走 LLM，脚本只做基础设施。

### llm_stages.py — 阶段 API（384 行）

新建文件：`wiki_manager/llm_stages.py`

已实现 3 个完整 stage：

1. **`llm_route_raw()`** — LLM 语义路由。替代脚本关键词匹配的分类推断。接收 raw 内容 + allow-list → 返回 JSON {target_kind, category, subcategory, stock_targets, confidence, evidence_quotes, reason, needs_human_review, model, provider, tokens}。prompt：`prompts/stages/route.md`。

2. **`llm_quality_gate()`** — 语义质量门禁。接收 raw bundle + compiled body + route decision → 返回 JSON {passed, score, blocking_findings: [{code, severity, evidence, repair_instruction}], category_correct, source_coverage, hallucination_risk, stock_pollution, repair_prompt}。10 个 blocking codes（unsupported_fact、wrong_category、wrong_stock_target、cross_stock_pollution、private_trade_record_leak、missing_source_anchor、stale_or_conflicting_unmarked、section_schema_failed、too_much_raw_copy、manual_notes_overwritten）。prompt：`prompts/stages/quality_gate.md`。

3. **`llm_repair_normalize()`** — LLM 修复/规范化。替代脚本正则清洗和 Manual Notes fallback。prompt：`prompts/stages/repair_normalize.md`。

接口骨架（P4/P5 实现）：`llm_compile_page`、`llm_incremental_merge`、`llm_enrich_links`、`llm_thesis_check`。

### prompt 模板目录

新建 `prompts/stages/` 目录：
- `route.md` — Route stage prompt（46 行，含 JSON schema）
- `quality_gate.md` — Quality gate prompt（73 行，含 10 个 blocking codes + 评分维度）
- `repair_normalize.md` — Repair/normalize prompt（58 行，含保留/删除规则）
- `quality_rubric.md` — 质量门禁评分 Rubric（6 维度加权评分 30/20/15/15/10/10）
- `repair_rubric.md` — 修复规范 Rubric（5 步修复流程 + 输出格式）

### Route Shadow Mode

`WIKI_COMPILE_LLM_ROUTE_SHADOW=1` 环境变量启用。不改变当前编译行为，只在 `batch.py` 和 `stock_merge.py` 中记录 LLM route 结果与脚本 route 的差异，写入 run_report。失败不阻断编译。

### CompileConfig 新增字段

`compile_config.py` 中 CompileConfig 新增：
- 6 个 per-stage model 字段：`route_model`、`compile_model`、`merge_model`、`repair_model`、`quality_model`、`decompose_model`（Optional[str]）
- `allow_fallback_for_final_compile: bool = True`
- `llm_route_shadow: bool = False`（对应环境变量）

### 回归测试样本

12 个测试样本：`tests/fixtures/wiki_compile_cases/`（6 类型 × 2 个）
- 错分行业、多股票污染、私人交易泄露、长文拆解、增量更新、来源锚点缺失
- 每个样本含 script_route、expected_route、quality_checks（must_keep/must_not_include/expected_sections）

## LLM-first 优化方案（2026-06-12 朱雀产出，分批落地）

完整方案：`.planning/solutions/wiki-compile-optimization.md`

核心方向：编译语义决策（分类路由、增量合并、质量门禁、enrich、cleaner、thesis）全部 LLM 化；脚本只保留文件收集/状态管理/schema 校验/写入/size gate 等基础设施。

### 落地状态

| 阶段 | 内容 | 角色 | 状态 | 交付物 |
|------|------|------|------|--------|
| P0 | 修 finality + prompt 冲突 + 封禁 heuristic + JSON 解析 hotfix | 青蛇/朱雀 | ✅ | stock_merge.py、normalizers.py、llm_stages.py 等，commit 8d7d955 + de9a761 |
| P1 | 建 llm_stages.py + route shadow mode | delegate_task | ✅ | llm_stages.py(384行)、prompts/stages/ ×3 |
| P2 | LLM semantic quality gate + one-shot repair + 写入前集成 | delegate_task | ✅ | batch.py/stock_merge.py quality gate 三档(shadow/soft/hard) |
| P3 | 分类推断正式切 LLM route（confidence 分级 + pending review） | delegate_task | ✅ | batch.py/stock_merge.py route enabled 路径 |
| P4 | 增量编译 LLM 化（manifest + incremental merge prompt） | delegate_task | ✅ | llm_incremental_merge + prompts/stages/incremental_merge.md |
| P5 | enrich/cleaner/thesis 三个环节 LLM 化 | delegate_task | ✅ | llm_enrich_links/llm_thesis_check + prompts + normalizers.py/cleaner 接入 |
| P6 | 按 stage 配置模型 | delegate_task | ✅ | compile_config.py 7 字段 |
| P7 | 建立回归样本集 + quality/repair rubric | delegate_task | ✅ | 12 JSON 样本 + 2 rubric |

详见 `references/pipeline-architecture.md`（含完整流水线示意和各组件定位）。

### ⚠️ Pitfall — Stale prefix strip in `source_graph.py` produces false orphan positives

**Phenomenon**: `source_graph.py`'s orphan-compiled detection reports many false positives — paths like `finance/compiled/daily/2026-01-15.md` are flagged as orphans even though they exist in the compile target map.

**Root cause** (fixed 2026-07-07): `source_graph.py:430-432` had an obsolete `normalized.startswith("finance/compiled/")` prefix strip. When the compile pipeline changed its directory structure so that `target_paths` no longer carried the `finance/compiled/` prefix, stripping it from `normalized` made every path fail the `normalized not in target_paths` check.

**Prevention**: When restructuring compiled directories or the compilation dependency graph, check `source_graph.py` for any hardcoded path-prefix strip logic:
```bash
grep -n 'normalized\|startswith.*compiled' source_graph.py
```
The normalization in the orphan-detection loop should be a simple alias (`normalized = rel`) unless there's an explicit, documented reason for prefix manipulation. If the `target_map` keys have changed format (e.g. dropped a prefix), the strip must be deleted, not updated to a new prefix.

## Compilation Crash Troubleshooting

### Symptom: "索引更新崩溃" / hot.md 写入失败

当 wiki-review-notify 报告「索引更新崩溃」时，**错误描述可能不准**——需要在实际日志中确认真实根因。

**诊断步骤：**
1. 查 `~/.hermes/logs/wiki_compile_router_cron.log` 的 stderr 段 — `grep -A 10 "stderr_tail"` 或直接看 stderr 中的 Traceback
2. 区分三个可能的不同错误（常被混淆）：
   - **PermissionError [Errno 1]** — `update_hot_index.py` 写入 `index.md` 时被 macOS 安全属性阻止。解决方案见下。
   - **UnicodeDecodeError** — `[thesis_check] WARN` 级别的，来自 `thesis_tracker.py` 读取 `thesis_contradictions.log` 时的非 UTF-8 字节。2026-06-12 已修复：`thesis_tracker.py:L122` 和 `_shared.py:L115` 均改用 `errors="replace"`，6 份已损坏日志已重写。**不阻断编译**，是警告级。
   - **llm_empty_output** — 编译作业因 provider 不可用返回空结果（通常伴随 `xunfei baseUrl not set`）。见 rainevo-core skill 的 provider 配置部分。
   - **finance_category_unresolved** — compile 日志显示 SKIP。根因：`~/.hermes/config/wiki_classification.yaml` 不存在导致分类系统空。2026-06-12 已创建该文件，含 17 个 finance 标准分类和别名映射。

### PermissionError: macOS provenance 属性阻止写入

**根因：** macOS Sequoia 的 `com.apple.provenance` 扩展属性阻止 Python 的 `write_text()` 写入某些文件。`update_hot_index.py` 虽有 `_strip_provenance()` 调用 `xattr -d` 移除，但对特定文件（如 `index.md`）仍可能失败。

**修复策略（三级 fallback）：**
1. 重试 `xattr -d com.apple.provenance` 最多 3 次（间隔 0.3s）
2. `xattr` 移除后 lstat 确认 `com.apple.provenance` 已不在 xattr 列表
3. 终极 fallback：先写入 `.tmp` 文件，再用 `os.rename()` 覆盖目标文件（`tmp.write_text()` → `tmp.rename(path)`）

```
写入失败流程图：
  write_text() → PermissionError
    → _strip_provenance(path) [重试3轮]
    → write_text() → 仍 PermissionError?
      → tmp = path.with_suffix(".tmp")
      → tmp.write_text(content)
      → tmp.rename(path)  # 绕过安全属性
```

### Provider 不可用导致编译跳过

如果编译日志显示 `"error": "llm_empty_output"` 且 `"llm_attempts"` 中 provider 返回 `"error": "xunfei baseUrl not set"`：
- 根因不在 wiki_manager 内，而在 config.yaml provider 配置（见 rainevo-core skill）
- 表现：compile plan 中所有 parallel 作业 `failed: 1`，且 `by_provider[xunfei].success_rate: 0.0`
- 积压的 finance-raw 会增加，但编译不会完全挂掉（deepseek 路径仍可用）

### 日志检查要点

- 不要只看 stdout 的 `[WRITE]` / `[SKIP]` — stderr 中的 Traceback 才是真实错误
- `grep -B5 -A15 "Traceback\|Error\|ERROR" ~/.hermes/logs/wiki_compile_router_cron.log`
- 常见假阳性：`[WRITE] hot.md` 成功输出 ≠ `index.md` 也写入成功（可能静默崩溃在后面）

> 详细排查参考：`references/wiki-compile-troubleshooting.md`（含已知错误模式、诊断命令、2026-06-11 复盘）

### Cron 投递失败诊断（2026-06-11）

wiki-review-notify 执行成功但微信未收到通知时：

1. 查 cron job 的 `last_delivery_error` 字段 — `cronjob action=list` 可见
2. 查 gateway 日志：`grep "rate\|send failed\|delivery error" ~/.hermes/logs/gateway.log | tail -20`
3. 常见原因：**iLink 限流**（`iLink sendmessage rate limited; cooldown active for 30.0s`）— 多个 cron 在短时间内密集完成时触发
4. cron output 文件在 `~/.hermes/cron/output/<job_id>/` 下，可手动读取未投递的内容
5. wiki-review-notify 报告内容尤其重要（包含编译产出和阻塞问题汇总），投递失败时需手动转发

## ⚠️ Pitfall — `prompts/` 在 .gitignore 之外（主公 2026-06-14 规则）

Wiki 编译产物的 git 归属容易混淆：

- **走 git**（tracked）：`wiki_manager/*.py`（normalizers / compiler / batch / recompile / llm_stages 等）
- **不走 git**（gitignore）：
  - `skills/rainevo/memory/macwiki/`（macwiki vault 内容，2026-06-12 commit 9512b44 加 gitignore）
  - `skills/rainevo/wiki_manager/prompts/`（编译 prompt 模板，2026-06-14 commit c905a45 加 gitignore）

**主公 2026-06-14 明确规则**：**"wiki 范畴全不走 git"**——macwiki 数据 + wiki_manager/prompts 都属 wiki 范畴，不进 commit。

**派工 brief 收口区分**（主公硬约束）：
- **(i) 源码/cron 脚本修复** → 必须 `~/.hermes/scripts/review_gate.sh` + auto commit
- **(ii) wiki 产物修复**（compiled/raw/prompts/compiled/manifest.json）→ 只跑编译/质量验证，**不**强求 commit，回报"未 commit，nothing to commit 为预期"是正常 DONE
- 子 agent 报告"DONE 但 nothing to commit" → **不**算 BLOCKED，**不**自动重跑门禁

**踩坑案例**：玄武删除 prompts/ai/记忆系统.md 和 memory-system.md 时，git status 显示 `D`（staged deletion 但未 commit）。处理流程：
1. 加 `skills/rainevo/wiki_manager/prompts/` 进 .gitignore
2. `git reset HEAD -- <deleted prompts files>` 取消 D 暂存（避免进 commit）
3. `git add .gitignore && git commit -m "chore(gitignore): exclude wiki_manager prompts" .gitignore`（只 commit gitignore，不 commit prompts 删除）
4. D 状态保留为 `D `（unstaged），等价满足"wiki 不走 git"

## 个股 Wiki 编译质量保障（2026-06-22 根因分析 + 6 项修复）

### 背景
2921 个 AUTO-GENERATED 个股 wiki 含大量无关灌水（跨股票招股书、产业链长文、冲突章节、错误板块链接）。朱雀研究定位 3 个核心根因，已全部修复（commit `8eb42f63`）+ pending category bug fix（commit `371159d0`）。

### 修复提交历史

| Commit | 内容 |
|--------|------|
| `8eb42f63` | P0-P2 六项修复（quality gate hard + raw 校验 + 链接验证 + 占位合并 + prompt 注入） |
| `371159d0` | `__pending__` category check 用常量替代硬编码字符串 |
| `eb57f71` | `_shared.py` gate fallback `"shadow"` → `"hard"` + `stock_merge.py` empty `loaded_files` IndexError 防护 |

### 三大核心根因

| # | 根因 | 定位 | 修复 |
|---|------|------|------|
| 🔴A | Quality Gate 默认 **shadow** 模式（只记日志不阻断） | `compile_config.py:123` | `quality_gate_mode: str = "hard"` |
| 🔴B | Raw 归组只看文件名代码，不验正文一致性 | `stock_merge.py:1212-1241` | body token + frontmatter `related_stocks` 双保险校验 |
| 🔴C | `_related_sector_pages()` 反向链接无 provenance 验证 | `stock_merge.py:443-462` | 只信任 wiki_manager 编译写入的 sector_page |

### 6 项修复清单（commit 8eb42f63, +48/-6）

| 修复 | 优先级 | 文件 | 效果 |
|------|--------|------|------|
| ① Quality Gate hard | P0 | `compile_config.py` | 10 个 blocking codes 真正阻断写入 |
| ②+④ Raw 内容校验 | P0+P1 | `stock_merge.py` | body 含 stock_code/name 或 frontmatter `related_stocks` 含目标代码才归入；`source-summary` 豁免 |
| ③ 反向板块链接验证 | P0 | `stock_merge.py` | 只信任 `provenance.workflow` 含 `compile_stock_merge` 或 `generated_by` 含 `wiki_manager` 或 `final_compile == "llm"` |
| ⑤ 占位合并 | P1 | `normalizers.py` | 逐条"素材不足以得出结论"→ 单个"## 待补充章节" |
| ⑥ Prompt 注入目标股票信息 | P2 | `normalizers.py` | 编译约束段注入目标 stock code/name，约束 LLM 忽略跨股票资讯 |

### 3-Tier 模型路由（主公 2026-06-22 明确）

重编译个股 wiki 时按难度分 3 批，使用不同模型：

| Tier | 难度判断 | 模型 | 环境变量 |
|------|----------|------|----------|
| 1 | 小文件（raw 少、编译简单） | `zai/glm-5-turbo` | `WIKI_COMPILE_MODEL_CHAIN=zai/glm-5-turbo` |
| 2 | 中等文件 | `zai/glm-5-turbo` | `WIKI_COMPILE_MODEL_CHAIN=zai/glm-5-turbo` |
| 3 | 大文件（raw 多、编译复杂） | `deepseek/deepseek-v4-flash` | `WIKI_COMPILE_MODEL_CHAIN=deepseek/deepseek-v4-flash` |

**默认 fallback chain**（不设环境变量时）：`zai/glm-5-turbo → deepseek/deepseek-v4-flash`（顺序尝试，按 `llm_config.py:540-543` 的 `_FALLBACK_CHAIN`）。

**路由实现**：`llm_adapter.py` 的 `call_with_fallback()` 通过 `get_llm_route_chain(route)` 获取模型链，`WIKI_COMPILE_MODEL_CHAIN` 环境变量覆盖默认 chain。

### ⚠️ Pitfall — 不要用机械清理脚本代替重新编译

**现象**：大象/青龙面对灌水 wiki 时，第一反应是写 `wiki_cleanup_batch.py` 用正则/规则机械删除"冲突与待核实""Manual Notes"等段落。

**主公纠正（2026-06-22）**："怎么变成直接清理清除了？不是让重新编译吗？"

**根因**：机械清理只治标不治本——编译逻辑没修，下次 cron 编译又会灌水回来。正确的路径是：
1. **先修编译逻辑**（排查根因 → 修复代码 → review_gate + commit）
2. **再全量重新编译**（删除 compiled → 重新跑 compile pipeline）

**判断标准**：如果问题出在**编译产物格式/内容**（灌水、幻觉、错误板块），修编译逻辑再重编。如果只是**元数据问题**（tags 清理、provenance 字段），`batch_recompile_stock_pages.py` 足够。

### ⚠️ Pitfall — compile 命令无法定向重编译特定个股

**现象**：`python3 -m skills.rainevo.wiki_manager compile --domain finance --category 个股分析 --limit 50` 不会只编译指定的 50 个 stock。

**根因**（2026-06-22 排查）：
1. `compile` 子命令先**全量扫描所有 raw 文件**（finance 域 16503 个 raw，仅个股分析 5411 个），通过 `_source_needs_compile()` 逐个判断是否需要重编译。扫描本身需 ~7 分钟。
2. `--limit N` 是扫描完成后的**截断**，不是跳过扫描。且截断按 raw 扫描顺序，不是按目标 stock 列表。
3. Raw→Compiled 映射不是 1:1：`raw/个股分析/sz000001-平安银行.md` → `compiled/个股分析/000001.SZ-平安银行.md`，但 `raw/stock/000001/112495_000001.md` 也指向同一 compiled，文件名模式多样。
4. `_process_stock_raw_group()` 需要 14 个 required params（含 `config`, `compile_state`, `state_lock`, 4 个 callable），直接 Python API 调用极其复杂。
5. `compiled_state` 覆盖率 < 20%（946 条 source 记录 / 2921 个 compiled），大部分 stock 靠 mtime fallback 判断。

**重编译策略**：
- **全量重编译**：删除 compiled 目录下全部 AUTO-GENERATED 文件（保留手写 379 个）→ 跑 `compile --domain finance`。接受 ~7 分钟扫描。
- **分 tier 路由**：先 tier-1（删小文件 + 设讯飞模型 + compile）→ 再 tier-2（中文件 + glm-5-turbo）→ 再 tier-3（大文件 + deepseek）。但每次 compile 都要全量扫描。
- **绕过全量扫描**（理想但未实现）：需要写 wrapper 脚本直接调用 `_process_stock_raw_group()`，或给 compile 子命令加 `--target-stock` 选项。

### ⚠️ Pitfall — Quality Gate mode 有双层默认值，只改一处不生效（commit eb57f71）

**现象**：`compile_config.py:123` 已改为 `"hard"`，但实际编译日志仍显示 `SHADOW FAIL`，gate 没有真正阻断。

**根因（2026-06-22 pilot 发现）**：quality gate mode 有**两个**默认值源：

| 位置 | 字段 | 优先级 |
|------|------|--------|
| `compile_config.py:123` | `quality_gate_mode: str = "hard"` | 2（config 对象属性） |
| `_shared.py:363` | `get_quality_gate_mode()` 终极 fallback | 3（config 未传递或值非法时） |

`get_quality_gate_mode()` 的优先级链：`WIKI_COMPILE_QUALITY_GATE` env → `config.quality_gate_mode` → **`"shadow"`（硬编码）**。当 config 对象未正确传递到 `batch.py` 时，回退到 shadow。

**修复**：`_shared.py:363` 的 fallback 从 `"shadow"` → `"hard"`。

**教训**：任何有 env override + config + fallback 三层的配置参数，改 dataclass 默认值不够——必须同时改 fallback 函数的最终兜底值。搜索 pattern：`grep -n 'return.*"shadow"\|return.*"soft"\|return.*"hard"' _shared.py`。

### ⚠️ Pitfall — `loaded_files[0]` IndexError 当所有 raw 被 content mismatch 过滤后（commit eb57f71）

**现象**：编译日志显示 `[compile] SKIP raw_content_mismatch` 跳过了某个 stock 的**所有** raw 文件，紧接着 `IndexError: list index out of range at stock_merge.py:1383`。

**根因**：Fix ②+④ 的 raw 内容校验生效后，某些 stock 的所有 raw 文件都不匹配（全部被跳过），`loaded_files` 变为空列表。但后续代码无防护地访问 `loaded_files[0]`：

```python
) or loaded_files[0]  # ← IndexError when loaded_files == []
```

**修复**：`stock_merge.py:1383` 改为 `(loaded_files[0] if loaded_files else None)`，并在 `preferred is None` 时提前 return `{"status": "skipped", "reason": "all_raws_filtered"}`。

**教训**：任何新增的过滤/跳过逻辑都可能把列表清空——下游消费端必须有 empty list 防护。修编译管线时 grep 所有 `[0]` 索引访问，确认上游有 skip 可能的都要加 guard。

### ⚠️ Pitfall — `__pending__` category check 写死字符串（commit 371159d0）

**现象**：`normalizers.py:1379` 用 `actual_category == "pending"` 判断，但实际分类系统用常量 `FINANCE_PENDING_CATEGORY("__pending__")`。当 raw 文件被分类为 `__pending__` 时，检查不通过，编译器崩溃。

**修复**：`if actual_category == "pending"` → `if actual_category in ("pending", FINANCE_PENDING_CATEGORY)`。

---

## ⚠️ Pitfall — 玄武重编译任务 600s 子代理 timeout 风险（旧慢端点）

**现象**：`delegate_task` 派玄武跑 `recompile.py` 经常命中 600s 父超时（实际是 `child_timeout_seconds: 1200` for xuanwu profile，但 delegate_task 默认 600s 兜底），45+ API calls 后未完成。

**根因**（2026-06-14 实战）：
- 当前状态（2026-06-15）：玄武/xuanwu 主模型已切到 `glm-5-turbo / zai`，fallback 为 `deepseek-v4-flash / deepseek`
- 旧大上下文端点不稳/慢，单次 LLM 调用可达 30-60s 或更久
- 多次连续 LLM 调用 + file/terminal 操作累计 → 45 API calls 平均 13.3s/call，命中 600s

**修法（派工 brief 模板）**：
```markdown
### ⚠️ Timeout 风险预案
- 旧玄武默认大上下文端点慢，600s timeout 风险高；当前默认使用 `zai/glm-5-turbo`
- **备份先于**任何 destructive action（重编译前 `cp <file> <file>.bak-<时间戳>`）
- LLM 调用：单页 30-60s，2 页 ≈ 60-120s，加上 file/terminal 开销 ~ 200s
- 超时后：保留 .bak 不删，让主公决定（不覆盖、不擅自合并）
- **不**自动 commit 重编译产物（prompts/ 在 gitignore，产物仅验证合规即可）
```

**重编译产物合规审计清单**（重编译后必须做）：
```bash
# size 接近原 size（重编译产物不应突变 2x+）
echo "size: $(wc -c < "$f") bytes"

# fm 字段数应 ≥ 13（14 个标准字段 - 可选）
echo "fm: $(head -50 "$f" | grep -cE '^[a-z_]+:')"

# h1 章节数符合模板（10 大主题骨架 + 当日特定子节）
echo "h1: $(grep -c '^## ' "$f")"

# 必填字段检查
echo "tags: $(grep -A 0 '^tags:' "$f" | head -1)"  # 必须有
echo "date: $(grep -E '^date:' "$f")"               # 必须有
echo "owner: $(grep -E '^owner:' "$f")"              # 应为空（应删除）
echo "顶部引用块: $(head -10 "$f" | grep -E '数据来源|生成时间')"  # 必须有
```

**典型不合规**：重编译产物 tags 写成 `**消费/玩具**`/`**化工/化纤**` 等分类标签而不是 A 股代码（如 `002361.SZ`）—— LLM 自由发挥，没严格按 prompt overlay 的"tags 包含 A 股代码"约定。

## ⚠️ Pitfall — daily_info_compile SYSTEM_PROMPT vs prompt overlay 双层漂移（2026-06-15）

每日信息汇总编译有**两个独立的 prompt 源**——大象/玄武必须明确区分，混用会导致模板漂移：

| 源 | 路径 | 影响 |
|---|---|---|
| **SYSTEM_PROMPT**（硬编码 Python 字符串） | `skills/rainevo/wiki_manager/daily_info_compile.py:989-1053` | 直接拼到 final reduce 的 LLM 调用里——**`prompts/finance/每日信息汇总.md` 覆盖层对它无效** |
| **Prompt 覆盖层**（`prompts/finance/每日信息汇总.md`） | gitignore 内（commit c905a45） | 通过 `_load_prompt('finance', '每日信息汇总')` 加载，**只**在批量/路由此类入口使用 |

**主公 2026-06-15 反馈"06-15 仍没按 06-07 模板"根因**：SYSTEM_PROMPT 的示例模板里**有 ``` 代码围栏包裹 + 要求输出 `## 板块归类`/`## 摘要`/`## 关键信息`/`## 来源锚点`/`> 免责声明`**。LLM 把示例里的 ``` 当字面量输出到 .md 文件，并把 06-07 没有的章节都生成出来。

**漂移时间线**：
- **06-07（干净）**：295 行 / 10 章节 / 无 code fence / 无板块归类/免责声明
- **06-10 起**：`daily_info_compile.py` 的 SYSTEM_PROMPT 引入了 ``` code fence 包裹 + 多余章节
- **06-13 起**：`preserve_append_sections` 把"小作文/段子群总结"和"当日编译记录"两个 section 追加到文件末尾（即使本次 LLM 未生成）
- **06-15**：06-15 末尾"## 小作文/段子群总结"含 26690 字符 pytest 污染（已被 `_contains_pollution` 检测但**没**被清空，被 `preserve_append_sections` 整段保留）

**改 SYSTEM_PROMPT 时必须做的同步**：
1. 改 `daily_info_compile.py:989-1053` 的 `SYSTEM_PROMPT` 字符串
2. 改完后跑一次小规模补跑验证：`/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python ~/.hermes/scripts/rainevo.py compile daily --window midday 2>&1 | head -50`（不动 cron；脚本位置在 `skills/rainevo/scripts/daily_info_daily_cron.py`，统一走 `rainevo compile` CLI 入口）
3. 检查输出 `.md` 文件（1）无 ``` code fence 包裹（2）无 板块归类/免责声明/摘要/关键信息/来源锚点 这五个 06-07 没有的章节
4. **不**改 `prompts/finance/每日信息汇总.md`——SYSTEM_PROMPT 改这个 overlay 无效（**反之**亦然：改 overlay 不影响 SYSTEM_PROMPT 路径）

**改 prompt overlay 时注意事项**（如改为走 `_load_prompt` 路径）：
- base prompt (`prompts/finance.md`) 第 7 条说"不要输出 frontmatter"
- overlay 11 条说"frontmatter 必填"
- 消解："由 stock_merge.py / append_raw.py 注入 frontmatter，LLM 阶段不输出 YAML 头部"

**06-07 vs 当前关键差异**（主公关心的 7 元素）：
| 元素 | 06-07（干净） | 06-15（当前） |
|---|---|---|
| ``` code fence 包裹 | 无 | 有（line 95→403） |
| `## 板块归类` | 无 | 有 |
| `> 免责声明` | 无 | 有 |
| `## 摘要/关键信息/来源锚点` | 无 | 有 |
| `## 小作文/段子群总结`（END 外） | 无 | 有（含 26690 字符污染） |
| `## 当日编译记录`（END 外） | 无 | 有 |
| `owner: xuanwu` 字段 | 无 | 有 |

**恢复 06-07 模板的修复方案**（玄武执行，按主公拍板）：
1. **改 SYSTEM_PROMPT**：删除 ``` code fence 包裹、删除 `## 板块归类`/`## 摘要`/`## 关键信息`/`## 来源锚点`/`> 免责声明` 五个示例章节。保留：AUTO-GENERATED markers、主题编号 `## 一、` 到 `## 十、`、`## N、行业概念标签汇总`（编号按前文递增）。
2. **改 `PRESERVED_APPEND_HEADINGS`**（line 174）：将 `("小作文/段子群总结", "当日编译记录")` 改为 `()`（不保留任何 section），或收紧到只在污染检测 `_contains_pollution` 之外才保留。
3. **删 06-15 文件污染段**：手工删 line 95 开头 ``` 和 line 403 结尾 ```，以及 line 405+ 的 `## 当日编译记录` / `## 小作文/段子群总结` 段。
4. **补跑验证**：6/15 三个窗口各跑一次，检查输出符合 06-07 模板。

**不修历史存量 .md**——按 wiki_manager 既有规则，只修未来编译产物；存量差异留作档案。

## ⚠️ Pitfall — daily_info_compile prompt overlay 范式（2026-06-14 落地）

建立/更新 wiki 类别 overlay（`prompts/<domain>/<category>.md`）的标准模式：

**Overlay 结构**（玄武 24 条规范落地版）：
1. 4-5 条核心规范（保留原简版）+ 扩展 15-20 条具体规范
2. 每条规范以 `-` 开头，是操作性指令（**不**是描述）
3. 明确边界：什么该做、什么不该做
4. frontmatter 必填字段 + 字段值约定（`type/domain/category/status/workflow/...`）
5. provenance 子结构必填项
6. 一级章节骨架（按主题分类，二级 `### X.Y` 主题内重置，不全局连续）
7. 顶部引用块格式（`> 数据来源：<src1>（<n>条） | <src2>（<n>条）`）
8. 个股标注约定（首次 `公司名（代码）`、重复省略代码、推荐 `**公司名（代码）**`）
9. tags 包含 A 股代码（`XXXXXX.SH`/`XXXXXX.SZ`/`XXXX.HK`）
10. 内容长度上限豁免（wiki 30-60KB 可破例）
11. 增量编译 append 模式（同日多 raw append 到同文件）
12. 与 base prompt 边界（base = 通用结构，overlay = 具体字段集）
13. **模板事实标准段**："以 <具体文件路径> 为事实标准，后续 <workflow> 须严格符合本规范"

**加载机制**：`_load_prompt(domain, category)` → base + overlay 拼接（base 在前，overlay 在后）。修改 overlay 时**保留** base 已定义的通用结构，**不**与 base 冲突。

**验证**（改完 overlay 必跑）：
```bash
python3 -c "
from skills.rainevo.wiki_manager.normalizers import _load_prompt
result = _load_prompt('finance', '每日信息汇总')
print('LENGTH:', len(result))
print('HEAD:', result[:200])
print('TAIL:', result[-200:])
print('CONTAINS overlay key:', '<key>' in result)
"
```

### 增量编译核心规则：先读再编译（commit 4a52e242）

`normalizers.py:_build_unified_prompt` 新增 `existing_body` 参数（默认 `""`），当非空时注入「先读再编译」核心规则到 LLM prompt：

1. **完整保留已有 section**，不可丢弃任何已有章节或内容
2. 新 raw 素材追加到对应 section，矛盾信息标注冲突
3. 已有页面无新素材涉及的内容原样保留
4. 禁止覆盖式重写——输出必须是「已有内容 + 新增量」的合并结果

**注入位置**：`_safe_substitute` 之后、个股约束注入之前。仅当 `existing_body` 非空时生效，全量编译不受影响。

**调用点**：`batch.py` 的 `_process_raw_file` 传入 `existing_body=existing_body`（第 829 行初始化，第 831 行有条件填充）。

**不改模板文件**——规则直接注入到 prompt 末尾，`prompts/finance.md` / `prompts/ai.md` / `prompts/reading.md` 保持简洁。

### ⚠️ Pitfall — Compile pipeline only scans `.md` raw files

The compile pipeline (`compiler.py:233`) uses `raw_dir.rglob("*.md")` — it **silently ignores JSON, CSV, and other formats**. If a crawler writes `.json` raw data (e.g. `retail_sentiment_a_share.py` outputs JSON), those files are invisible to the compile system.

**Fix**: Convert JSON raw data to `.md` format in the raw directory, or add a pre-processing step that reads JSON and creates `.md` stubs for the compile pipeline to pick up.

**Example (散户情绪)**: `retail_sentiment_a_share.py` writes JSON raw files. The compile pipeline never picks them up. The script has its own built-in `compile_with_llm()` but writes compiled output to an old path (`macwiki/finance/compiled/散户情绪/`) that doesn't exist in the current layout.

## Batch Recompile Daemon

When >100 old-format stock pages need recompilation, use the background daemon approach (see `references/batch-recompile-daemon.md`) instead of sequential `delegate_task` batches.

## Module Entry Points

```bash
python3 -m skills.rainevo.wiki_manager --help
python3 skills/rainevo/scripts/wiki.py --help
python3 -m skills.rainevo.cli wiki --help
```

## `notify-review` JSON contract

`notify-review` is the only `wiki_manager` subcommand consumed by an external cron script (`~/.hermes/scripts/wiki_review_notify.sh`). It emits a **stable JSON shape** — when writing or fixing any consumer, **read the actual JSON output first**, not the consumer's expectations.

### Canonical output (verified 2026-06-19)

```bash
python -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20
```

```json
{
  "date": "YYYYMMDD",
  "days_threshold": <int>,
  "total_stale": <int>,
  "top_stale": [ {"domain": "...", "path": "...md", "updated": "...", "stale_days": <int>} ],
  "domains": {
    "<domain_name>": {
      "domain": "<domain_name>",
      "date": "YYYYMMDD",
      "days_threshold": <int>,
      "total_stale": <int>,
      "top_stale": [ {"path": "...md", "updated": "...", "stale_days": <int>} ]
    }
  }
}
```

**Item fields that exist**: `path` (relative vault path, includes `.md`), `stale_days` (int), `updated` (string). At the root `top_stale` items, `domain` is also present; inside `domains.<name>.top_stale` it's omitted.

**Item fields that DO NOT exist** (consumer trap): `title`, `days_since_review`, `name`, `filename`. A consumer reading these will silently fall back to its `?` default — no error, no warning, just garbage output.

**Derive title from `path`**: `Path(item["path"]).stem` or `os.path.splitext(os.path.basename(item["path"]))[0]`.

For the full schema, edge-case handling, robust consumer template, and 2026-06-16→18 bug write-up, see **`references/notify-review-contract.md`**.

### ⚠️ Pitfall — Producer/consumer contract drift on `notify-review`

**Symptom**: `~/.hermes/scripts/wiki_review_notify.sh` cron output for 3 consecutive days (2026-06-16, 17, 18) was:
```
📋 Wiki 待审提醒（>14天未审）共 5 篇
【finance】
  • ?（? 天未审）
  • ?（? 天未审）
  ...
```

**Root cause**: The script read `item.get('title', '?')` and `item.get('days_since_review', '?')` — neither field is emitted by `notify-review`. Both `.get()` calls returned the default `'?'`. Cron fired normally (exit 0), so no alert — garbage just delivered to Feishu for 3 days.

**Why the trap is silent**:
- Producer doesn't warn on missing fields — just emits canonical shape
- Consumer's `.get(key, default)` swallows the missing-field case
- Output looks syntactically correct (right emoji, right count, right domain header)
- Cron exit code is 0 — no failure signal

**Prevention** (when writing or fixing ANY consumer of a `wiki_manager` subcommand):
1. **Verify the contract first**: `python -m skills.rainevo.wiki_manager <subcommand>` and inspect actual JSON before touching the consumer
2. **Read `references/notify-review-contract.md`** if writing a `notify-review` consumer
3. **Add defensive checks**: validate field types (`isinstance(sd, (int, float))`), handle `None`/missing path
4. **Add a fresh verification step** that checks output contains real values, not just `?` — `grep -E '\?（\? 天未审）' <output>` should return zero matches
5. **If changing the producer**, grep all consumers first: `grep -rl 'item.get\|json.load\|json.loads' ~/.hermes/scripts/ ~/.hermes/skills/*/scripts/ | xargs grep -l 'wiki_manager'` to find every script reading this contract — update them in the same commit

**Cross-reference**: The reference copy at `skills/software-development/hermes-config-mgmt/~/.hermes/scripts/wiki_review_notify.sh` (3-line raw-JSON echo) is **not** the cron entry — the cron entry is the formatted 49-line version at `~/.hermes/scripts/wiki_review_notify.sh`. If you change the contract, update the reference copy too (or remove it to prevent confusion).

## Compile Marker Dedup — 跨文件统一去重模式

**`batch.py`** 和 **`stock_merge.py`** 的 `_append_finance_daily_compile_record` 过去各自生成不同格式的 HTML comment marker，导致 `每日信息汇总/{day}.md` 中同 raw 源的记录重复追加。

**修复**：抽取 `_make_compile_marker(target_rel, raw_sources)` 到 `_shared.py`，用 `sorted()` 归一化 raw 源列表，保证同一 raw 集合始终产生相同 marker。

详见 `references/compile-marker-dedup.md`（含问题描述、修复方案、验证代码、适用场景）。

### ⚠️ Pitfall — Wrapper 函数的 monkey-patch 是死代码（2026-07-07 审查修复）

**现象**：`compiler.py` 有 3 个包装器函数（`_process_raw_file`、`_process_raw_batch`、`_process_stock_raw_group`），每个函数体只有 1 行 monkey-patch + 1 行委托调用。看似无害，实际上 monkey-patch 完全不生效。

**根因**：
```python
def _process_raw_file(...):
    _batch_module.call_with_fallback = _call_with_configured_llm  # ← 死代码！
    return _batch_process_raw_file(...)
```
`batch` 模块内部用的是 `from .llm_adapter import call_with_fallback`（直接 import 绑定）。`_batch_module.call_with_fallback = X` 赋值的是 `batch` 模块的属性，但 `_batch_process_raw_file` 引用的是 `llm_adapter` 模块的原始绑定，两者是不同的命名空间。所以这行赋值**静默不生效**。

**修复（2026-07-07）**：删除 3 个包装器（-87 行），调用点直接调 `_batch_process_raw_file` / `_batch_process_raw_batch` / `_stock_process_stock_raw_group`，补上原本由包装器提供的 keyword-only 参数。

**教训**：Python 模块属性赋值（`module.attr = value`）不会影响该模块内部已经 `from x import attr` 绑定的本地名。如果代码看似在 monkey-patch 模块属性但不生效，检查目标函数是否用了 `from import` 形式。

**排查命令**：
```bash
# 查找模块属性赋值 + 同模块内 from import 的冲突
grep -n '_batch_module\.\|_stock_merge_module\.' compiler.py
grep -n 'from \.batch import\|from \.stock_merge import' compiler.py batch.py
```
