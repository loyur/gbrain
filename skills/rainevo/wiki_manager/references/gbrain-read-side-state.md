# 知识库读取端状态（2026-06-18 朱雀审计 → 2026-06-18 全量落地）

## MacClaw Vault 规模

| 指标 | 数量 |
|------|-----:|
| 总 Markdown | 19,840 |
| compiled 总量 | 4,551 |
| finance compiled | 3,840 |
| ai compiled | 585 |
| reading compiled | 126 |

finance compiled 子类别：

| 类别 | 页面数 | 读取价值 |
|------|-------:|----------|
| 个股分析 | 3,356 | 最高：A 股问答、持仓跟踪、事件驱动 |
| AI算力 | 113 | 高：市场主线 |
| 宏观研究 | 104 | 高：流动性、政策、外部变量 |
| 每日信息汇总 | 30 | 最高：每日读取入口 |
| 交易规则 | 42 | 中高：QMT/实盘风控 |
| 高端制造 | 40 | 中高 |
| 周期行业 | 25 | 中高 |
| 新能源 | 22 | 中高 |

## gbrain 当前状态（已修复 ✅）

| 项 | 状态 | 说明 |
|----|------|------|
| CLI | ✅ **已修复** | symlink → `gbrain_exec.sh`，实测 v0.42.42.0 |
| MCP server | ✅ 运行中 | `http://localhost:3133/mcp`，bun 进程监听中 |
| MCP profile 覆盖 | ⚠️ 仅 default | zhuque profile 未配置 MCP |
| 索引新鲜度 | ✅ **已同步** | full sync 完成，last sync 2026-06-18 19:17 CST，35,676 pages |
| keyword search | ✅ 可用 | `gbrain search 中国稀土` 有结果 |
| hybrid query | ⚠️ 不可用 | 本地 embedding server (llama-server:18088) 未运行 → vector 检索不可用 |
| health score | ⚠️ 降级中 | 需要治理 SLUG_MISMATCH failure + 启动 embedding server |

### gbrain 修复路径（推荐 G1）

```bash
# G1：最小修复 symlink → canonical wrapper
ln -sf /Users/loyuruan/.hermes/skills/rainevo/scripts/gbrain_exec.sh ~/.bun/bin/gbrain
gbrain --version  # 验证

# G2：从 source repo 做 bun link
cd /Users/loyuruan/.hermes/skills/rainevo/gbrain
bun install --frozen-lockfile --ignore-scripts
bun link

# 验证 MCP 进程
lsof -nP -iTCP:3133 -sTCP:LISTEN
```

## 读取端缺口（已部分解决 ✅）

| 缺口 | 状态 | 方案 |
|------|------|------|
| 无 daily knowledge briefing | ✅ **已解决** | `rainevo-finance-daily-brief` cron (08:00 M-F, Feishu) |
| 无"新 compiled page → 推送" | ✅ **已解决** | `rainevo-finance-change-push` cron (每 2h, Feishu), watchlist+risk 阈值 |
| gbrain 索引落后 | ✅ **已同步** | full sync, last sync 2026-06-18 19:17 CST |
| 会话中仅靠偶发检索 | ⚠️ 已建规则未自动触发 | `rules/retrieval-reflex-finance.md` 已创建，需大象主动使用 |
| embedding server 未运行 | ❌ **待解决** | llama-server:18088 down → hybrid query 不可用 |

## 读取端关键路径

| 路径 | 用途 |
|------|------|
| `MacClaw/finance/hot.md` | 最近更新页面 + 目录统计 |
| `MacClaw/finance/index.md` | 最近编译 run 记录 |
| `MacClaw/finance/compiled/每日信息汇总/YYYY-MM-DD.md` | 每日总览 |
| `MacClaw/finance/compiled/个股分析/*.md` | 个股分析（stock_code 过滤） |
| `MacClaw/finance/compiled/<赛道>/*.md` | 赛道/概念页面（category 过滤） |

compiled frontmatter 覆盖率：91.95%（finance: 91.17%, ai: 95.38%, reading: 100%）

常用过滤 key：
- `domain` / `category` — 域和类别过滤
- `updated` / `created` — 日期筛选（比 `date` 更通用）
- `stock_code` / `stock_name` — 个股分析中约 2,922 篇有
- `tags` — keyword/watchlist 过滤，需去噪
- `confidence` / `status` — 推送阈值

## 已落地基础设施（2026-06-18 全量完成）

### 脚本 (`scripts/rainevo_reading/`)

| 脚本 | 用途 | 验证 |
|------|------|------|
| `finance_manifest.py` | 扫描 vault → JSON manifest (3,824 entries) | `--json` 输出所有 compiled 页面 |
| `finance_daily_brief.sh` | 每日知识简报 | 输出 readable markdown, 无内容静默 |
| `finance_change_push.py` | 新 page/变更推送 + watchlist/risk 阈值打分 | `--dry-run` 可预览 |
| `finance_topic_report.py` | 按 topic 生成专题报告 | `--topic AI算力 --since 7` 输出结构化报告 |

### 状态文件 (`state/rainevo_reading/`)

| 文件 | 用途 |
|------|------|
| `finance_compiled_manifest.json` | 全量 manifest (3,824 entries) |
| `watchlist.yaml` | 持仓 (000831.SZ, 688347.SH) + themes + risk_terms |
| `push_last_seen.json` | 变更去重状态 |

### Cron

| Job | 调度 | 投递 |
|-----|------|------|
| `rainevo-finance-daily-brief` | 08:00 工作日 (0 8 * * 1-5) | Feishu announce |
| `rainevo-finance-change-push` | 每 2 小时 (0 */2 * * *) | Feishu announce |

### 检索反射规则 (`rules/retrieval-reflex-finance.md`)

A股/finance 类问题自动走 3 步协议：FS manifest → gbrain 补召回 → 注入 top 3-5 片段。不全文预加载。

## 推荐读取架构（已按此实施）

```
MacClaw vault compiled pages
        │
[Layer 0] FS Fresh Reader      ← freshness authority
        │
[Layer 1] Reading Manifest     ← state/last_seen/watchlist
        ├──► Daily Briefing cron → Feishu
        ├──► New Page Push cron → Feishu
        └──► Topic Report cron → Feishu
        │
[Layer 2] gbrain Query Layer   ← semantic supplement
        │
[Layer 3] Session Retrieval    ← on-demand snippet injection
```

## 实施优先级

| 优先级 | 场景 | 方案 |
|-------|------|------|
| P0 | 每日知识简报 | 读 daily-info page + hot.md，复用已有脚本，Hermes cron → Feishu |
| P0/P1 | 关键信息推送 | 新 page/高风险词命中推送，需 watchlist + 降噪 |
| P1 | 专题检索 | AI算力/持仓/赛道周报 |
| P2 | 会话预加载 | 只做 on-demand retrieval-reflex，不做全文预加载 |

## 参考

- Zhuque 完整方案：`profiles/zhuque/reports/rainevo-reading-system-plan-2026-06-18.md`（811 行）
