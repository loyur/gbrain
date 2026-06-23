# 用户投递原始情报 → 大象双写 + 玄武串行编译（2026-06-23）

> 场景：主公投递 docx / pdf（无指定处理方式），内容覆盖 N 个主题。
> 典型实例：段子群每日总结 / 知识星球周报 / 群聊精选合集。
> 作者：大象 | 日期：2026-06-23

## 触发条件

- 主公直接投递 docx / pdf / 文本到会话（**无指定处理方式**）
- 内容是"市场情报 / 群聊总结 / 研报合集"等，**横跨多个主题**
- **没有现成 pipeline 兜底**（无对应 cron / script 自动处理）

→ 走"双写 + 串行派玄武"模式。

## 工作流（7 步）

### Step 1：大象解析 + 摘要

1. 提取文本：`python-docx`（docx）/ `pdftotext`（pdf）/ 直接读（txt）
2. 给主公 **6-行摘要**：每主题 1 行（核心逻辑 + 重点标的）
3. **不要自动入库**——主公没说要落地之前，先给选项 A/B/C/D

### Step 2：主公裁决选项

典型 4 选项（可调）：

- A. 入库 Wiki（单点保存）
- B. 飞书推送
- C. 重点个股深挖（走 `stock_analyze.sh`）
- D. 维基后续 follow-up（拆 N 项派玄武）
- E. 仅存档不动

主公常用组合：

- **A+D**（最常见：入库 + 玄武 N 项深度编译）
- A（单纯入库，简报快读）
- B（单纯推送，通勤路上看）

### Step 3：大象双写（A+D 路径时）

- **raw 写入**：`<MacClaw>/finance/raw/<source>/<title>_<date>.md` + frontmatter
  - 例：`raw/finance/段子群每日总结_2026-06-23.md`
- **compiled 简报写入**：`<MacClaw>/finance/compiled/每日简报/<title>_<date>.md` + 关键信息按主题分节 + 后续 follow-up 计划表
  - 例：`compiled/每日简报/段子群每日总结_2026-06-23.md`
- 双写目的：raw 留给后续 玄武/朱雀 深挖，compiled 简报是日常浏览入口

### Step 4：路径微调原则（关键）

主公原话路径常与 MacClaw 现有规则冲突。常见冲突 + 调整：

| 主公说 | 实际 | 微调后 |
|---|---|---|
| `finance/daily_brief/...` | MacClaw 顶层冻结 + 已有 `compiled/每日简报/` 约定 | `compiled/每日简报/...` |
| `wiki/finance/stock/...` | 已有 `finance/compiled/AI算力/` 7 维度 | `finance/compiled/AI算力/...` |
| 任意新顶层目录 | MacClaw 4 顶层冻结 | 用现有顶层 |

**微调规则**：选**最接近 + 符合现有规则**的路径，在 reply 中**明示偏差**，不静默替换。

### Step 5：设计 N 项 follow-up 任务

- **N = 抓手主题数**（典型 2-5）
- 每项独立：`标的 / 输出路径 / 内容要求 / commit 信息`
- **避免一次性派 N≥5**（主公偏好）
- 抓手选择标准：政策催化 / 产能拐点 / 主线逻辑强度 / 标的集中度

### Step 6：派玄武（单条 brief 串行）

- 用 `templates/multi_task_serial_brief.md` 模板
- 命令：`hermes --profile xuanwu chat -q "$(cat /tmp/xuanwu_brief_<date>.md)"`
- 配合 `terminal(background=true, notify_on_complete=true)` 跑
- 总耗时 60-180min 是合理范围

### Step 7：大象等待 notify

- 后台跑通，**大象不轮询**
- 完成后玄武按"回报格式"回执
- 大象汇总 N 个 commit hash 报主公

## MacClaw 当前结构（2026-06-23 快照）

只有 **2 个顶层**，不是 4：

- `ai/` — `compiled/自动进化/...`（有内容）
- `finance/` — `raw/stock/<code>/...`（有内容），`compiled/` **不存在**（6-22 计划待落地）
- `reading/` / `note/` — **不存在**（冻结 or 待创建）

行业 wiki **7 维度**（6-22 计划批准）：

- AI算力 / 周期行业 / 新能源 / 消费医药 / 行业基本面研究 / 金融地产 / 高端制造
- 直接归入 `compiled/<维度>/`，**不**走隔离区（Q2 红线）
- 文件名：`<维度>__<keyword>__<reportId>__<date>.md`（或自定义主题名）

## 关键 Pitfall

### Pitfall 1：主公投递 ≠ 同意入库

主公说"我发个文档你看看" ≠ "帮我入库"。先给选项 A/B/C/D，等主公拍板。**直接落地是 governance violation**。

### Pitfall 2：大象亲自写简报 vs 派玄武

- **大象亲自写**：适合 raw + 简报"快速落点"（1-2 写入，<5min）
- **派玄武写**：适合深度编译（N 项行业 wiki，每项 30-60min）
- 区分：需要"frontmatter 完整 + 必需章节 + 研报引用"的复杂页面 = 派玄武

### Pitfall 3：路径微调不静默

主公说的路径如果与现有规则冲突，**微调后必须在 reply 中明示**。静默替换会让主公以为落地到了原路径，后续检索发现错位。

### Pitfall 4：fxbaogao 失败不阻塞

玄武做研报 paragraph summary 时，fxbaogao 偶尔失败（API 限流 / 关键词无结果）。Brief 必须明确：

> "fxbaogao 失败 N 次停止，记'研报引用缺失'标记，继续完成 Wiki 结构"

不阻塞 Wiki 落地，标记占位即可。

### Pitfall 5：双写 frontmatter 不一致

raw 和 compiled 简报要 **frontmatter 字段对齐**（title / type / domain / category / sources / provenance / created / updated / status / confidence / generated_by），sources/provenance 互相指向。

## 关联

- `templates/multi_task_serial_brief.md` — N 项串行 brief 模板（玄武派工用）
- `dispatch-task-decomposition-2026-06-22.md` — L4 拆小步（不同场景：L4 复杂任务 vs L1 wiki 串行编译）
- `dispatch-carrier-decision.md` — 派工载体决策（terminal background + notify_on_complete 模式）
- `pitfalls-2026-06-21.md` — `hermes chat` CLI 坑（`-q` 不接受 stdin，多行用 `\n` 或 `$()`）
- `rules/wiki/page_structure.md` — Wiki 页面 frontmatter + 必需章节规范
- `plans/finance-industry-wiki-supplement-2026-06-22.md` — 6-22 计划原文（Q2 裁决：直接归 `compiled/<industry>/`）
