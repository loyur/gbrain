# Rainevo Cron Jobs（含 Wiki 子任务）

> 更新时间：2026-05-14
> 数据源：`openclaw cron list`
> 优化：26 → 15 jobs（2026-05-07 合并精简）

## 当前 Cron 架构

### Wiki 管道（WikiOps 模块）

| Job Name | Schedule | Script | Agent |
|----------|----------|--------|-------|
| `wiki-pipeline-finance` | `30 17 * * 1-5` | `skills/rainevo/cron/wiki_pipeline.sh finance` | zhangjuzheng |
| `wiki-pipeline-ai` | `10 22 * * *` | `skills/rainevo/cron/wiki_pipeline.sh ai` | zhangjuzheng |
| `wiki-pipeline-reading` | `20 22 * * *` | `skills/rainevo/cron/wiki_pipeline.sh reading` | zhangjuzheng |

每个 pipeline 串联 collect → compile/gate → index，失败即停。
`skills/rainevo/cron/wiki_pipeline.sh` 保留为锁、日志、状态文件和 log
rotation 包装；能力归属 `skills.rainevo.wiki_manager`，也可用模块入口 dry-run：

```bash
python3 -m skills.rainevo.wiki_manager pipeline --domain finance --dry-run
```

### Rainevo 维护（合并后）

| Job Name | Schedule | Script | Agent |
|----------|----------|--------|-------|
| `rainevo-maintain` | `7 */2 * * *` | `skills/rainevo/cron/maintain.sh` | xiangyu |
| `rainevo-sunday` | `0 22 * * 0` | `skills/rainevo/cron/sunday.sh` | xiangyu |
| `rainevo-forget-prune` | `20 0 * * 6` | retired no-op compatibility | xiangyu |

### 辅助 Job（独立保留）

| Job Name | Schedule | Description |
|----------|----------|-------------|
| `daily-news-to-knowledge` | `0 23 * * 1-5` | 新闻→wiki/raw |
| `fusion-memory-l1-reindex` | `55 23 * * *` | L1 索引每日重建 |
| `wiki-lint-weekly` | `0 18 * * 6` | 周 lint |
| `wiki-maintenance-weekly` | `0 21 * * 0` | 周维护 |
| `wiki-review-notify` | `30 22 * * *` | 生成 AI wiki review 提醒清单 |
| `zhangjuzheng-wiki-ai` | `0 7 * * *` | AI wiki 维护（agent） |
| `zhangjuzheng-wiki-finance` | `0 22 * * *` | Finance wiki 维护（agent） |
| `linkage-wiki-sync` | `35 20 * * 1-5` | 联动结果→wiki |
| `wiki-compile-stocks-daily` | `0 1 * * *` | `wiki.py compile --domain finance --category 个股分析 --limit 100 --peak-behavior normal` |
| `wiki-compile-nonstock-daily` | `0 2 * * *` | `wiki.py compile --domain finance --limit 100 --peak-behavior normal` |
| `wiki-quality-daily` | `0 3 * * *` | `python3 -m skills.rainevo.wiki_manager finance-quality-gate --dry-run --json` |
| `wiki-rainevo-index-daily` | `0 4 * * *` | `index_memory.py --incremental --domain all --since-hours 24` |
| `wiki-cleared-position-sync` | `0 15 * * *` | 清仓同步 |
| `cron-heal-watcher` | every 2h | Cron 失败自愈巡检 |

## 2026-05-07 优化记录

- Wiki 管道：9 个独立 agent job → 3 个 shell 脚本串联（取消 crontab/OpenClaw 双轨重复）
- Rainevo 维护：auto-confirm + retry-pending → rainevo-maintain（每2h 一并执行）
- Sunday：sunday-workflow + harness-evolution → rainevo-sunday（顺序执行）
- 净减 8 个 cron job，消除 AI agent 做确定性管道操作的开销

## WikiOps 入口方向

新建或调整 cron 时优先使用模块入口：

```bash
python3 -m skills.rainevo.wiki_manager compile --domain finance --category 个股分析 --limit 100 --peak-behavior normal
python3 -m skills.rainevo.wiki_manager quality gate --domain finance --dry-run --json
python3 -m skills.rainevo.wiki_manager finance-quality-gate --dry-run --json
python3 -m skills.rainevo.wiki_manager vault-index --domain all --hot-only
python3 -m skills.rainevo.wiki_manager index --domain all --incremental --since-hours 24
```

上表保留的是当前线上兼容路径；finance 专项质量、vault `_index.md`/`hot.md`
等本地确定性工具已迁为 WikiOps module-owned 命令，旧脚本路径只作 wrapper。
后续 cron 调整优先使用模块入口。`semantic-crossref` 仍是 legacy-backed LLM
写入引擎，需要单独 parity 后再迁核心。
