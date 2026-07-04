# macwiki 每日自动巡检方案

> 设计日期：2026-07-04
> 执行角色：玄武（xuanwu profile）
> 调度方式：`hermes cron —profile xuanwu —no-agent`
> 核心原则：成功静默，仅异常推送

---

## 总览

macwiki（`~/.hermes/skills/rainevo/memory/macwiki/`）包含 3773 个 .md 文件（AI 215 + Finance 3511 + Reading 43 + 元文件），**不**在 gbrain 管理范围内（`.gitignore`）。

每日 09:00 和 21:00 各巡检一次，纯 shell 脚本执行，无 LLM 调用，~20 秒完成。仅发现异常时输出报告。

---

## 检查项

| # | 检查项 | 检查方式 | 正常阈值 | 告警阈值(⚠️) | 严重阈值(❌) | 预估耗时 |
|---|--------|----------|----------|--------------|--------------|----------|
| 1 | **索引一致性** — ai/finance/reading 三个 index.md 声明数 vs 实际文件数 | `find` 统计 vs `grep` 提取声明数 | 每板块完全匹配 | 1‑5 篇偏差（编码/子目录原因） | ≥6 篇偏差，或板块目录缺失 | ~3s |
| 2 | **孤立目录/文件** — compiled 目录中有未在 index.md 登记的板块 | `find` 遍历各域子目录，与 index.md 登记名对比 | 无未登记的非空目录 | 空板块（声明 0 篇，目录空） | 存在有文件但未登记的目录 | ~2s |
| 3 | **frontmatter 关键字段完整性** — status/confidence/created/updated 抽查 | 每个板块随机 1 篇，检查 8 个必填字段 | 全部字段完整，格式统一 | 个别文件字段缺失但总数 ≤5 | ≥5 个文件缺失关键字段 | ~3s |
| 4 | **时间戳新鲜度** — 各板块最近/最久更新时间 | `find -mtime` 统计每板块最新/最旧 mtime | 90% 文件 30 天内更新过 | 有板块 >30 天无新文件 | 有板块 >60 天无更新 | ~3s |
| 5 | **个股分析活跃度** — 核心板块（2879 篇），每日新增/更新量 | `find -mtime -1` 统计 | 每日有 ≥1 篇新增/更新 | 连续 2 天无新增 | 连续 5 天无新增 | ~2s |
| 6 | **raw 积压** — macraw/reading 中有无未编译内容 | 比较 `macraw/` 与 `macwiki/` 文件 | macraw 文件 ≤ macwiki 对应文件 | macraw 文件数超过 3 个 | macraw 有文件但对应域 compiled 无匹配 | ~2s |
| 7 | **空板块检查** — 声明 0 篇的板块是否有新内容 | `find` 统计声明 0 篇的板块目录 | 仍为 0 篇 | 出现文件（索引未更新） | 出现 ≥5 文件但索引未更新 | ~2s |
| 8 | **总规模趋势** — 总文件数环比变化 | 对比上次巡检的总篇数 | 变化 <5% | 变化 5‑15% | 变化 >15%（可能数据异常） | ~1s |
| 9 | **log.md 异常** — 编译日志中失败/异常记录 | `grep -i "fail\\|error\\|Traceback\\|blocked"` | 无异常记录 | 有 1‑3 条异常记录 | ≥4 条或 quality_gate_hard_blocked | ~2s |
| 10 | **macraw/macwiki 跨仓库一致性** | 对比两目录文件 | 全部有对应 | macwiki 有文件在 macraw 无对应 | macraw 中文件比 macwiki 多很多且无编译 | ~2s |

---

## 告警阈值详解

| 检查项 | ⚠️ 条件 | ❌ 条件 | 备注 |
|--------|---------|---------|------|
| 索引一致性 | 偏差 1‑5 篇 | 偏差 ≥6 篇 | 个股分析 2879 篇含子目录（北交所141+港股24+美股12），必须递归全量 |
| frontmatter | 单域 ≤3 个缺 created/updated | ≥5 个缺失 | 7/3 已批量修复，阈值应更严 |
| 时间戳 | 板块最近 7 天无新文件 | 连续 14 天无更新 | 区分 AI（低频）和 Finance（高频） |
| 个股分析活跃度 | 连续 2 天无新增 | 连续 5 天无新增 | 工作日预期日增 ≥3‑5 篇；周末可接受 0 |
| raw 积压 | macraw 比对应 compiled 多 3+ 文件 | 多 10+ 文件 | 当前 macraw/reading 1 文件已匹配 macwiki/1 文件 |
| 空板块 | 声明 0 篇板块有 1‑4 个文件 | 有 ≥5 文件但 index 未更新 | AI产品与应用/治理安全与评测/AI热点与信息 三个声明 0 篇 |
| 总规模 | 环比增/减 5‑15% | 环比增/减 >15% | 基线 ~3773 |
| log.md 异常 | 1‑3 条异常 | ≥4 条或 quality_gate_hard_blocked | 读 ai/log.md + finance/log.md + reading/log.md |

---

## 执行脚本（设计草案）

```bash
#!/bin/bash
# macwiki_patrol.sh — macwiki 每日巡检脚本
# 由 hermes --profile xuanwu cron --no-agent 调度
# 成功静默，仅异常输出

MACWIKI=~/.hermes/skills/rainevo/memory/macwiki
STATE_DIR=~/.hermes/state/macwiki_patrol
mkdir -p "$STATE_DIR"

ANOMALIES=()
TIMESTAMP=$(date +%Y-%m-%dT%H:%M:%S%z)

# === 1. 索引一致性检查 ===
# 提取 index.md 中每个板块的声明数，对比 find 实际数
# 记录偏差 ≥1 到 ANOMALIES

# === 2. 孤立目录检查 ===
# 遍历各域子目录，与 index.md 登记的板块名对比
# 非空目录未登记 → ❌

# === 3. Frontmatter 抽样检查 ===
# 每板块随机 1 篇，检查 status/confidence/created/updated

# === 4. 时间戳新鲜度 ===
# 按 domain 分级：非个股板块 30d 阈值，个股板块 7d 阈值

# === 5. 个股分析活跃度 ===
# find finance/个股分析 -mtime -1 | wc -l

# === 6. raw 积压 ===
# 对比 macraw/ 与 macwiki/ 文件数差异

# === 7. 空板块检查 ===
# 检查 AI产品与应用/治理安全与评测/AI热点与信息

# === 8. 总规模趋势 ===
# 读 STATE_DIR/baseline.json，对比当前总数
# 首次运行只存基线不告警

# === 9. log.md 异常 ===
# grep -ci "fail\|error\|Traceback\|blocked" 各 log.md

# === 10. 跨仓库一致性 ===
# diff macraw/reading vs macwiki/reading

# === 输出 ===
if [ ${#ANOMALIES[@]} -eq 0 ]; then
  # 更新基线后静默退出
  echo "{\"date\":\"$TIMESTAMP\",\"total\":$TOTAL,\"anomalies\":0}" > "$STATE_DIR/baseline.json"
  exit 0
else
  # 输出报告 markdown 到 stdout（cron 自动投递）
  cat <<REPORT
---
title: "macwiki 每日巡查报告"
date: "$TIMESTAMP"
generated_by: "xuanwu"
---

# 🔍 macwiki 每日巡查报告

> 生成时间：$TIMESTAMP | 异常数：${#ANOMALIES[@]}

## 异常详情

REPORT
  for a in "${ANOMALIES[@]}"; do echo "$a"; done
  exit 0
fi
```

---

## 报告模板（仅在异常时输出）

```markdown
---
title: "macwiki 每日巡查报告"
date: "YYYY-MM-DD HH:00 CST"
generated_by: "xuanwu"
---

# 🔍 macwiki 每日巡查报告

> 生成时间：YYYY-MM-DD HH:00 CST | 状态：⚠️ 需关注 / ❌ 异常

## 巡查结论

| 域 | 索引一致性 | frontmatter | 时间戳 | log 异常 | 整体 |
|---|:---------:|:-----------:|:-----:|:--------:|:----:|
| AI | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ |
| Finance | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ |
| Reading | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ | ✅/⚠️/❌ |

**统计概要**：总计 3773 篇 .md（AI 215 + Finance 3511 + Reading 43 + hot/index 4）

## 异常详情

### {#}. {检查项名} — ❌/⚠️

**发现**：{具体发现内容}

**影响**：{对知识库的影响}

**建议处理**：{修复建议}
```

---

## 状态文件

| 文件 | 用途 | 格式 |
|------|------|------|
| `baseline.json` | 域文件总数缓存（用于环比） | `{"date": "ISO8601", "ai": 215, "finance": 3511, "reading": 43, "total": 3773, "anomalies": 0}` |
| `previous.json` | 上一轮巡检完整结果 | `{"date": "...", "checks": [...]}` |

首次运行只建立基线不告警；第二次开始对比。

---

## Cron 调度

```bash
# 09:00 早间巡检
hermes --profile xuanwu cron add \
  --name macwiki-morning-patrol \
  --schedule "0 9 * * 1-5" \
  --command "bash ~/.hermes/scripts/macwiki_patrol.sh" \
  --no-agent

# 21:00 晚间巡检
hermes --profile xuanwu cron add \
  --name macwiki-evening-patrol \
  --schedule "0 21 * * 1-5" \
  --command "bash ~/.hermes/scripts/macwiki_patrol.sh" \
  --no-agent
```

工作日（1‑5）执行，周末跳过。

---

## 边界与风险

| # | 风险项 | 应对 |
|---|--------|------|
| 1 | **只读约束** — 不允许修改任何文件 | 脚本严格用 find/grep/stat/wc 等只读命令 |
| 2 | **不涉及 gbrain/Rainevo** | 脚本直接操作文件系统，不走 MCP API |
| 3 | **macOS provenance 属性** | 用 `stat -f`（macOS 格式，非 `--format`） |
| 4 | **个股分析含子目录** | `find` 不加 `-maxdepth`，保证递归全量 |
| 5 | **index.md 中文括号匹配** | 用 `grep -oP '（\d+篇）'` 提取 |
| 6 | **首次运行无历史基线** | 首次只建立基线不告警 |
| 7 | **状态文件膨胀** | 只保留上一轮 + 当前轮（2 个文件），不积累历史 |

---

## 关键设计决策

**为什么用 no_agent shell 脚本而非 hermes chat：**

> ⚠️ **本节设计已被超越**：主公 2026-07-04 纠正为用玄武 agent 执行（见 `skills/devops/hermes-routing-brain/references/macwiki-patrol-pattern-2026-07-04.md` "关键纠正"段）。当前实际落地的巡查派玄武 via `scripts/cron/macwiki_patrol_dispatch.sh`，本节"no_agent shell 脚本"方案保留作历史参考与阈值权威源。

- 全部 10 项检查都是文件系统操作（find/grep/stat/wc），无需 LLM 理解或判断
- no_agent 脚本 20s 完成，零 token 成本
- 天然「成功静默」：exit 0 + 无 stdout = cron 不投递
- 如果用 `hermes --profile xuanwu chat -q "..." --yolo`，至少一次 LLM 调用（~2‑5s + 数千 token），多轮更贵
- **唯一需要 LLM 的场景**：主公要求「解释巡查报告」时，由 LLM 读取结构化报告再做解读

**与 Full Health Audit 的关系：**
- Full Health Audit（wiki_manager SKILL.md 主文档）是 6 维度的全面审计，设计用于手动/按需触发
- 每日巡检（本方案）是它的 lighter cron 版本，增加了个股活跃度、空板块、趋势环比 4 项特有的检查
- 两者共享同一套检查命令和阈值判定逻辑
