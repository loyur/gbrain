# macwiki 每日自动巡检 Brief 模板

> 供 玄武 (xuanwu) 执行的 patrol brief，适配 `hermes-cron-ops` §Profile-Specific Cron Dispatch 模式。
> cron dispatch wrapper → `hermes --profile xuanwu chat -q "$(cat /tmp/macwiki_patrol_brief_for_xuanwu.md)" --yolo`

## Brief 内容

```markdown
# macwiki 每日自动巡检 — 玄武执行

你扮演玄武（Wiki 维护角色）。今天的时间由 cron 传递。

## 任务

对 macwiki 知识库做一次全面只读巡检，输出结构化报告。

**macwiki 路径**：`/Users/loyuruan/.hermes/skills/rainevo/memory/macwiki/`

## 巡检项（按优先级）

> **判定阈值**：各检查项的 ⚠️/❌ 阈值以 `skills/rainevo/wiki_manager/references/daily-patrol-scheme.md` 的"告警阈值详解"表为准。

### P0 — 索引一致性
- 读取 `ai/index.md`、`finance/index.md` 的 `## 编译板块（compiled）` 章节
- 对每个声明板块，用 `find` 统计实际 `.md` 文件数，对比声明数
- `finance/个股分析` 含子目录（北交所141、港股24、美股12），必须递归全量统计

### P1 — 时间戳异常
- 各板块最新和最久的文件修改时间
- `find` 配合 `stat -f "%m"`（macOS 格式）取 mtime
- 重点关注：个股分析、每日信息汇总是否最近有更新

### P2 — raw 积压
- 比较 macraw 与对应的 compiled 目录文件情况
- macraw 路径：`/Users/loyuruan/.hermes/skills/rainevo/memory/macraw/`

### P3 — log 异常
- 检查 `ai/log.md`、`finance/log.md` 中是否有 fail/error/blocked 记录

### P4 — 空板块检查
- 声明 0 篇的板块（AI产品与应用、治理安全与评测、AI热点与信息）是否有新文件

### P5 — 文件名规范化（写操作，P0-P4 唯一例外）
- 检查 `ai/` 下是否有不可读的机器命名文件（双时间戳/cron uuid/crystallization-日期序号/Turn 时间戳/超长 conclusion slug）
- **执行清理**：运行 `python3 ~/.hermes/scripts/wiki_filename_normalize.py --apply`
  - 脚本自带白名单，严格排除时序目录（白名单以 `wiki_filename_normalize.py` 实际定义为准：finance/每日信息汇总、finance/每日简报、finance/散户情绪、ai/自动进化、ai/AI技术与模型、每日学习日志 YYYY-MM-DD.md）
  - 脚本会自动 tar 备份到 `state/wiki-archive/`，无需手工备份
- **报告**：脚本输出的「旧名 → 新名」清单 + 备份路径写入报告；无目标则记 "文件名合规 ✅"
- **幂等**：已规范化的文件再跑无变化，可放心每日执行

## 报告格式与落盘

**落盘要求（必做）**：无论正常或异常，巡查后把报告写入 `~/.hermes/logs/wiki_health/xuanwu_patrol_YYYY-MM-DD_HH.md`（HH 用巡查启动时的整点，如 09/21）。与旧 `wiki-health-patrol` 报告同目录，便于历史对照。

成功静默（一切正常则只输出轻量证明行，格式如 `一切正常 ✅ AI {N} / Finance {N} / Reading {N} 篇，P5 文件名合规`），仅发现问题时输出完整报告：

```markdown
# 🔍 macwiki 每日巡检 YYYY-MM-DD HH:00

**状态**：⚠️ N 项需关注 / ❌ M 项异常

| 域 | 索引 | 时间戳 | raw积压 | log | 空板块 | 文件名 | 总体 |
|---|:----:|:------:|:-------:|:---:|:------:|:------:|:----:|
| AI | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ |
| Finance | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ |

### 异常详情

#### {#}. {项名} — ⚠️/❌
- {发现}
- {影响}
- {建议}

---

**巡检耗时**：Xs
```

## 边界
- **只读**：不修改任何文件（**P5 文件名规范化除外**——该项专门授权调用 `wiki_filename_normalize.py --apply` 清理不可读命名，脚本自带白名单+备份）
- **严格按 index.md 结构操作**，不新增未登记的子目录
- **不涉及 gbrain/Rainevo**（macwiki 不在 gbrain 管理范围）
- **macOS 注意**：`stat` 用 `-f` 参数（非 Linux `--format`）

完成后：报告写入 stdout（cron 自动投递）**并**落盘到 `logs/wiki_health/xuanwu_patrol_YYYY-MM-DD_HH.md`。
```

## 设计要点

| 要素 | 说明 |
|------|------|
| **执行角色** | 玄武 (xuanwu) — agent-driven，非 no_agent 脚本 |
| **Token 立场** | "不要怕消耗玄武 token" — 角色本职工作是合理开销 |
| **报告策略** | 成功静默（轻量证明行含各域计数）+ 异常时详细报告 + 落盘到 logs/wiki_health/ |
| **巡检深度** | P0-P5 六个优先级，侧重索引一致性和时间戳异常；P5 为文件名规范化（写操作） |
| **只读原则** | P0-P4 仅检查不修改；P5 专门授权调用脚本清理不可读文件名（白名单+自动备份） |
| **macOS 兼容** | `stat -f` 而非 `--format` |
