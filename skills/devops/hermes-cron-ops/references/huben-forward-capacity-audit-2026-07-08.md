# 虎贲发帖产能审计 — 2026-07-08 实战

## 背景

主公问"检查每天虎贲发帖 cron 能否把当天爬取的信息发完"。之前认为常规轮 7 轮/天足够消化的假设被证伪。

## 关键发现

### 产能严重不足

| 指标 | 值 |
|------|-----|
| forward 常规轮理论容量 | 7 轮 × 40 条 = **280 条/天** |
| 当日知识星球入库总量 | **433 条** |
| 已转发 | 216 条（**49.8%**） |
| **积压** | **217 条** |
| final 轮（23:30） | **已暂停** |

### 分时段瓶颈明细

| 时段 | crawl 窗口 | 产出 | 已转发 | 积压 | 原因 |
|------|-----------|------|--------|------|------|
| 00:00 | 午夜 | 66 | 0 | 66 | 非当日窗口未被 final 兜到（final 已停）|
| 08:00 | 早间 | 16 | 16 | 0 | ✅ 09:15 轮足够 |
| 10:00 | 上午 | 137 | 137 | 0 | ✅ 多轮消化 |
| **16:00** | **盘后** | **170** | **63** | **107** | ❌ 容量不足 — 单轮 40 条发不完 |
| **20:06** | **晚间** | **44** | **0** | **44** | ❌ 无 forward 轮次（最后一轮 19:15）|

### 跨日丢失风险

forward 脚本查询条件：

```sql
WHERE created_at >= CURRENT_DATE  -- 仅当天数据
  AND COALESCE(extended_fields->>'forwarded_to_huben','false') <> 'true'
```

7/8 积压的 151+ 条（盘后溢出 + 晚间产出），**created_at = 7/8**。7/9 的 forward 轮次查询 `created_at >= '2026-07-09'` 不会包含这些数据。意味着除非手动补发或重启 final 轮，这些数据**永久丢失**。

### final 轮状态

- **huben-forward-final**（23:30, FORWARD_DRAIN_ALL=1 无上限）
- 自 2026-07-08T17:54:39 起 **paused**
- 最后一次运行：2026-07-08T01:38:04（凌晨跑了 125 条，pause 后被阻止）

## 爬虫/提炼/forward 时间编排

| 环节 | 脚本 | 时间 | 职责 |
|------|------|------|------|
| crawl-01 | 午夜爬虫 | 00:00 | 知识星球 + 韭研公社 + 东方财富 |
| refine-01 | 午夜提炼 | 03:50 | LLM 摘要 → 写入 news_data |
| crawl-02 | 早间爬虫 | 08:00 | 同上 |
| refine-02 | 早间提炼 | 08:30 | LLM 摘要 |
| crawl-03 | 上午爬虫 | 10:00 | 同上 |
| refine-03 | 午间提炼 | 13:30 | LLM 摘要 |
| crawl-04 | **盘后爬虫** | **16:00** | 170 条峰值 |
| refine-04 | 收盘提炼 | 18:25 | LLM 摘要 |
| **forward** | **常规轮最后班** | **19:15** | **最后一轮，仅 40 条** |
| crawl-05 | 晚间爬虫 | 20:06 | 44 条晚间内容 |
| refine-05 | 晚间提炼 | 20:45 | LLM 摘要 |
| ~~forward~~ | ~~末轮兜底~~ | ~~23:30~~ | ⛔ **已暂停** |

## 关键 Forward 脚本路径

- `~/.hermes/scripts/cron/no_agent/huben-forward-regular.sh` — 常规轮 wrapper
- `~/.hermes/scripts/cron/no_agent/huben-forward-final.sh` — 末轮兜底 wrapper（需检查状态）
- `~/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh` — 核心 forward 脚本（含 FORWARD_ZSXQ_LIMIT 设置）
- `~/.hermes/state/supremeformless/huben_forward_rate_state.json` — 当日发帖量统计

## Forward 相关关键配置

| 参数 | 常规轮 | final 轮 |
|------|--------|----------|
| FORWARD_ZSXQ_LIMIT | 40 | 无上限（DRAIN_ALL=1）|
| FORWARD_ZSXQ_DELAY_SECONDS | 12 | 45 |
| FORWARD_ZSXQ_JITTER_SECONDS | 5 | 5 |
| SOFT_TIMEOUT | — | 9000 |
| HARD_TIMEOUT | 3000s（50min）| 12600s（3.5h） |
| schedule | 15 7,9,11,13,15,17,19 * * * | 30 23 * * * |

## 优化方案

**完整修复量化方案见 `hermes-cron-ops/SKILL.md` §「修复量化方案（2026-07-08 实战）」**，含优先级排序、具体数值、每轮耗时量化依据、预期效果计算和改动文件路径。

### 概述

| 优先级 | 措施 | 当前 | 目标 |
|--------|------|------|------|
| P0 | 常规轮 LIMIT | 40 | **60** |
| P0 | 新增第 8 轮 21:15 | 最后一轮 19:15 | **追加 `21`** |
| P0 | 恢复末轮 | paused | **unpaused** |
| P1 | 末轮间隔优化 | 45s | **12s** |

优化后：8 轮 × 60 = 480 > 433 条日均，余量 ~11%，末轮无限容错。
