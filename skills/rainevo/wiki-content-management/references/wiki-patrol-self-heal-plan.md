# 玄武早晚巡查恢复方案优化计划

> 生成日期：2026-07-07
> 研究范围：macwiki_patrol_dispatch.sh（玄武 agent 综合巡检，09:00/21:00）+ wiki-health-patrol（06:30 7 条结构规则）
> 输出目标：闭环自愈（检测→修复→验证）架构方案

---

## 一、现状

### 1.1 当前巡查能力覆盖

当前有**两条独立的巡检线**：

| 巡检线 | 时间 | 执行者 | 巡检项 | 输出 |
|--------|------|--------|--------|------|
| **macwiki 每日巡检**（`macwiki_patrol_dispatch.sh` → 玄武 agent） | 09:00 / 21:00 | 玄武（agent-driven） | P0-P5：索引一致性、时间戳异常、raw 积压、log 异常、空板块、文件名规范化 | `logs/wiki_health/xuanwu_patrol_YYYY-MM-DD_HH.md`（成功静默/异常详细） |
| **wiki 健康度巡检**（`wiki_health_patrol.py`） | 06:30 | cron no_agent | R1-R8：根目录法定域、yaml↔index alignment、category↔目录名一致、raw 源完整性、macraw 野目录、canonical_stock 章节完整性、prompt 覆盖、manifest 新鲜度 | `logs/wiki_health/wiki_health_YYYY-MM-DD.json` + `.md`（只读，high 告警推飞书） |

### 1.2 当前缺陷堆积极因

**核心问题**：两条巡检线各自独立、检测覆盖完善、但**修复能力为零**——巡检报告落盘后无人处理。

积压数据快照（2026-07-07 巡检）：

| 问题类别 | 规则 | 估算数量 | 当前处理方式 |
|---------|------|---------|------------|
| **R3 category↔目录名不一致** | R3 | 2 条实际 mismatch（finance）| 只落盘报告 |
| **R4 raw 源缺失** | R4 | **4537 条缺失引用**，895 个 canonical_stock 全部缺失 | 只落盘报告 |
| **R5 macraw 野目录** | R5 | **8 个野目录**（ai 域 3 个 + finance 域 5 个） | 🔴 高严重度 → 推飞书告警，无人执行清理 |
| **R6 canonical_stock 缺章节** | R6 | 6 个文件缺摘要/来源章节 | 只落盘报告 |
| **每日信息汇总目录污染** | — | 159/172 文件违规（历史沉积） | 无自动处理 |
| **每日信息汇总体积超标** | — | 2026-07-03 = **248KB** / 14 Manual Notes / 13 AUTO-END markers | 无自动处理 |
| **板块归类自传播污染** | — | `preserve_append_sections()` 无 forbidden 过滤，污染自我复制 | 无自动处理 |

**根本原因**：
1. **检测与修复完全解耦**：`wiki_health_patrol.py` 明确声明"只读不修改"，缺乏修复模块
2. **玄武巡检无操作权限**：玄武 agent 的 brief 模板明确"P0-P4 仅检查不修改"
3. **报告无人消化**：high 严重度推飞书后，需人工按处置流程手动修复
4. **积累速度大于清理速度**：每日编译管线新增污染 > 人工清理能力
5. **自传播污染**：`preserve_append_sections()` 缺乏 forbidden-section filter 导致污染跨编译周期自我复制

---

## 二、目标状态

**"每天问题都能及时解决，不堆积"** 的具体标准：

| 问题 | 目标 | 时限 |
|------|------|------|
| R3 category↔目录 mismatch | 当日自动修正 | 巡检后 15min 内 |
| macraw 野目录 | 当日自动归类或告警 | 巡检后 30min 内 |
| 每日信息汇总体积超标 | 自动分片或清理污染 | 编译完成后即时 |
| compiled frontmatter 字段缺失 | 自动补全 | 巡检后 15min 内 |
| 板块归类/Manual Notes 自传播 | 编译时即时拦截 | 编译管线内 |

### 关键健康指标（KHI）

| 指标 | 可接受 | 需关注 | 严重 |
|------|--------|--------|------|
| R3 mismatch 数量 | 0 | 1-10 | >10 |
| 每日信息汇总单页体积 | <50KB | 50-100KB | >100KB |
| Manual Notes 重复标记 | 0 | 1-3 | >3 |
| macraw 野目录数 | 0 | 1-2 | >2 |
| compiled frontmatter 缺失率 | <1% | 1-5% | >5% |

---

## 三、架构设计：检测→修复→验证闭环

### 3.1 顶层流程

```
                    巡检触发（06:30 / 09:00 / 21:00）
                            │
                            ▼
               Phase 1: 检测（复用 wiki_health_patrol.py R1-R8 + 扩展）
                            │
                            ▼
               Phase 2: 修复策略决策
               ┌──────────┐ ┌──────────┐ ┌──────────┐
               │ 自动修复  │ │ 半自动   │ │ 仅告警   │
               │ (低风险)  │→│ (需确认)  │ │ (需人工)  │
               └─────┬────┘ └────┬─────┘ └────┬─────┘
                     │            │              │
                     ▼            ▼              ▼
               执行修复 / 生成patch / 推飞书
                            │
                            ▼
               Phase 3: 验证（重跑相关检测规则）
                            │
                            ▼
               Phase 4: 报告与通知
```

### 3.2 组件关系

```
┌─────────────────────────────────────────────────────────────┐
│                  wiki_self_heal.py（新增编排脚本）            │
│                                                             │
│  1. 调用 wiki_health_patrol.run_patrol() 获取检测结果        │
│  2. 对每规则调用对应 repair_xxx() 函数                       │
│  3. 重跑检测 rules 验证修复                                  │
│  4. 输出综合报告                                             │
└─────────────────────────────────────────────────────────────┘
        │                    │                    │
        ▼                    ▼                    ▼
┌──────────────┐  ┌──────────────────┐  ┌──────────────────┐
│ repair_      │  │ repair_          │  │ repair_           │
│ directory.py │  │ frontmatter.py   │  │ daily_info.py     │
│ (目录合规)   │  │ (模板合规)       │  │ (每日信息汇总)    │
└──────────────┘  └──────────────────┘  └──────────────────┘
```

### 3.3 集成到现有 cron

```
06:30 ─→ wiki_self_heal.py（检测+修复+验证，替代 wiki_health_patrol.py 纯检测）
09:00 ─→ 玄武 agent（P0-P5 只读巡检 + 文件名规范化 + 验证 self_heal 修复生效）
21:00 ─→ 玄武 agent（同 09:00 但侧重当日增量问题）
```

---

## 四、具体修复规则

### 4.1 目录合规自动修复

#### A1: category 与目录名不一致修复

| 项目 | 规则 |
|------|------|
| 检测来源 | R3 `lint_domain().issues` 中 `"category mismatch"` |
| 修复动作 | 1. 读取 frontmatter `category` 字段<br>2. 将文件移动到 `domain/compiled/{category}/`<br>3. 更新索引 manifest |
| 边界条件 | 不移动 `个股分析/<市场>/` 下的合法例外（港股/北交所/美股和其他/台湾股） |
| 安全阈值 | 每次≤50 文件。剩余记入残留计数 |

#### A2: macraw 野目录自动归类

| 项目 | 规则 |
|------|------|
| 检测来源 | R5 `macraw_wild_dirs` 的 wild 列表 |
| 修复动作 | 英文别名→按 yaml 子目录映射表重命名；历史旧目录→加 `.stale` 标记文件，停止新增写入 |
| 边界条件 | 不动活跃采集中的目录 |

---

### 4.2 编译模板合规自动修复

#### B1: compiled frontmatter 字段补全

| 字段 | 缺失时默认值 |
|------|-------------|
| `type` | `compiled` |
| `domain` | 从目录路径推断（`finance/`、`ai/`、`reading/`）|
| `category` | 从所在目录名推断 |
| `status` | `published` |
| `confidence` | `medium` |
| `provenance` | `{workflow: "auto-heal", compiled_at: today}` |

安全阈值：每次≤200 文件，dry-run 模式先预览。用 `ruamel.yaml` round-trip 保留格式。

#### B2: frontmatter 白名单修正

- `status` 非标值 → 按映射表归一化（`active`→`published`, `archived`→`archive` 等）
- `category` 自造值 → 仅标记 `[!auto_review]`，不自动改值
- `domain` 非三元组 → 不自动修复（可能需跨域移动）

---

### 4.3 分类对齐自动修复

#### C1: category 与目录名不一致修正

文件在 `个股分析/北交所/` 下而 `category=港股` → 修正为 `北交所`。仅当目录名是 yaml 白名单中的合法 category 时执行。

#### C2: yaml↔index 漂移

**半自动**：生成 patch diff 推飞书待确认。不自动执行。

#### C3: 每日信息汇总目录污染

扫描 `finance/每日信息汇总/*.md`（非 `YYYY-MM-DD.md` 格式）→ 按 frontmatter `category` 值移动文件到对应目录。每次≤50 文件。

---

### 4.4 每日信息汇总体积/污染修复

#### D1: forbidden-section filter

在 `preserve_append_sections()` 后、`atomic_write_text()` 前增加过滤：
- `## 板块归类` / `### N.4 板块归类`（任何编号）
- `免责声明` 章节
- 重复 `AUTO-GENERATED:WIKI-MANAGER END`
- 重复 `Manual Notes`

#### D2: 体积分片

编译完成前检查输出 > 50KB → 按一级章节边界分割。分片命名 `{date}_A.md` / `{date}_B.md`。50KB 软限制 / 60KB 硬限制。

---

### 4.5 修复策略分级汇总

| 级别 | 行为 | 适用场景 | 每日上限 |
|------|------|---------|---------|
| 🟢 自动修复 | 直接执行，写变更日志 | frontmatter 补全、category 修正（同目录内）、每日信息汇总 forbidden 过滤、macraw 野目录标记 | 无限制 |
| 🟡 半自动 | 生成 patch 供确认，确认后执行 | yaml↔index 对齐、跨目录移动、目录创建/删除 | ≤30 文件/次 |
| 🔴 仅告警 | 推飞书 + 写入日志 | 根目录野目录/文件、yaml↔index 结构性变化、category 自造值 | — |

---

## 五、分阶段路线图

### 第一期（本周可落地）

| # | 内容 | 文件 |
|---|------|------|
| 1 | `daily_info_compile.py` 增加 forbidden-section filter | `daily_info_compile.py` |
| 2 | `daily_info_compile.py` 增加 `--max-page-bytes 60KB` 自动分片 | `daily_info_compile.py` |
| 3 | 一次性清理脚本：全部每日信息汇总清理 forbidden sections + 分片 | `scripts/clean_daily_info.py` |
| 4 | 玄武 agent brief 增加验证自愈效果 | `macwiki-patrol-brief-template.md` |

### 第二期（下周）

| # | 内容 | 文件 |
|---|------|------|
| 5 | 创建 `wiki_self_heal.py` 编排层 | `wiki_manager/wiki_self_heal.py` |
| 6 | 创建 `repair_frontmatter.py` | `wiki_manager/repair/repair_frontmatter.py` |
| 7 | 创建 `repair_classification.py` | `wiki_manager/repair/repair_classification.py` |
| 8 | 创建 `repair_directory.py` | `wiki_manager/repair/repair_directory.py` |
| 9 | cron wrapper 改为调用 `wiki_self_heal.py` | `wiki-health-patrol.sh` |
| 10 | 运行一次性每日信息汇总清理脚本 | 手跑 |

### 第三期（长远）

| # | 内容 |
|---|------|
| 11 | frontmatter 合规扫描 + 自动补全纳入日常巡检 |
| 12 | 建立 heal_actions.jsonl 回滚机制 |
| 13 | 玄武巡查 → 自动调用 `wiki_self_heal.py` 验证修复 |
| 14 | frontmatter bulk normalization（status/confidence 全量归一化） |
| 15 | 每日信息汇总 split 后自动重建 index 和 wikilink |

---

## 六、07-03 每日信息汇总案例修复路径

### 当前状态
- 文件名：`finance/每日信息汇总/2026-07-03.md`
- 体积：**248KB**（严重超标）
- Manual Notes：**14 个**（重复附加 14 次）
- AUTO-END markers：**13 个**
- 板块归类污染：每个主题下都有 `### N.4 板块归类`

### 修复路径

**Step 1 → 清理 forbidden sections**（第一期 #3 脚本自动）
- 删除所有 `### N.4 板块归类`
- 删除 `## 免责声明` 整个章节
- 删除冗余 `AUTO-GENERATED:WIKI-MANAGER END`（保留最后一个）
- 合并 14 个 Manual Notes 为 1 个
- 预估效果：248KB → ~80KB

**Step 2 → 体积分片**（第一期 #2 自动）
- 检查 ~80KB > 50KB → 在一级章节 `## 六` 之后分割
- 生成 `2026-07-03_A.md`（前 5 章）和 `2026-07-03_B.md`（后 5+ 章）

**Step 3 → 验证**（第二期 #5 self_heal）
- rerun R3 → 无 mismatch
- 体积检查 → 所有分片 < 50KB
- Manual Notes 计数 → 0
- 板块归类计数 → 0

**Step 4 → 阻止复发**（第一期 #1 filter）
- forbidden-section filter 在下一编译周期即生效
- 新文件不再引入板块归类/免责声明

---

## 七、不推荐方案及理由

| 方案 | 理由 |
|------|------|
| 把检测和修复都放进玄武 agent prompt | LLM 推理不精确，确定性修复应走 Python 脚本 |
| 全量修复一次性执行不排期 | R4 假阳性多，先处理确定性问题的渐进式修正更安全 |
| warning 也推飞书 | 3008 条存量 → 噪音淹没 high 告警。正确做法是先修复再降阈值 |
| 迁移到 gbrain 修复管线 | macwiki 不在 gbrain 范围，现有巡检足够轻量 |
| 玄武巡查 P0-P4 开放写入 | 检测项本质是告警非修复问题。修复应由确定性脚本执行 |
