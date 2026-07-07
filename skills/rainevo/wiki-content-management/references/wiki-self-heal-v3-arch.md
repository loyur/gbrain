# macwiki 自愈架构 v3（课堂笔记）

> 2026-07-07 自愈体系演进日志。从"检测报告"到"检测+修复+验证"闭环的完整落地记录。

## 问题

两套旧巡检（wiki-health-patrol 06:30 → 结构规则 / macwiki-patrol 09:00/21:00 → 玄武 agent dispatch）都只检测告警不修复 → 目录污染/分类错位/体积超标长期积累。

## v1 → v2 → v3 演进

| 版本 | 架构 | 问题 |
|---|---|---|
| v1 | 检测流水线 → 3 个 repair 模块 | 每类问题修一次 → 同一文件被多次覆盖（违铁律③） |
| v2 | issue_grouper → file_reader → proposal_generator → file_merger → wiki_writer（6 组件） | 太复杂，主公否决 |
| v3 | **1 个脚本 + 4 步顺序执行 + no_agent 直跑** | ✅ 落地 |

## v3 关键决策

1. **no_agent 直跑** — 不是 agent dispatch（hermes --profile xuanwu chat）。修复是确定性批处理，不需要 LLM。快 10x，< 60 秒。

2. **1 个脚本挂 2 条 cron** — `wiki_self_heal.py --mode=full` 09:00 / `--mode=incremental` 21:00

3. **4 步顺序扫**（非线程/并行）— 目录合规 → 分类对齐 → 文件名合规 → 每日信息汇总污染修复

4. **只告警不改名** — 除每日信息汇总外所有目录只检查不 rename，引用断裂风险可控

## 落地清单

- `~/.hermes/scripts/cron/wiki_self_heal.py` — 核心脚本（4 步 + 配置表）
- `~/.hermes/scripts/cron/no_agent/wiki-self-heal-morning.sh` — 09:00 wrapper
- `~/.hermes/scripts/cron/no_agent/wiki-self-heal-evening.sh` — 21:00 wrapper
- `~/.hermes/skills/rainevo/wiki-content-management/references/wiki-conventions-index.md` — 约定中心（唯一权威源）
- `~/.hermes/skills/rainevo/wiki-content-management/references/wiki-filename-conventions-v3.md` — 命名规则详情

## 铁律嵌入式设计

3 条铁律在脚本中没有用单独的"校验函数"实现——它们内嵌在每步的代码流程中：

- **铁律①**（macraw 不动）：脚本在 step_directory 将 macraw 路径注入 `KNOWN_LEGACY_DIRS`；step_classification 只走 `MACWIKI` 路径
- **铁律②**（先读再编译）：step_classification 必先 `read_text()` 再改；step_daily_info 先 call `_filter_forbidden_sections`（内有章节解析）
- **铁律③**（编译融合）：每文件只改一次（step_classification 的 read→modify→write 是一次性）；step_daily_info 的 split 是融合后拆分

## 坑与教训

- **第一次跑创建 108 个垃圾目录**：`extract_categories_from_index` 用宽松 regex 把 index.md 的 frontmatter/正文行都解析成"板块名"。修复：改为只匹配 wikilink 格式 `[[目录名/|`。
- **`_check_page_volume` 不存在**：青龙提交的 daily_info_compile.py 用的是 `split_large_page`（非 `_check_page_volume`）。导入前先 `grep -n "^def "` 确认实际函数名。
- **no_agent 导入问题**：`from skills.rainevo.wiki_manager.daily_info_compile import _filter_forbidden_sections` 需要 `sys.path.insert(0, str(HERMES_HOME))`，否则 no-agent-runtime 找不到。
