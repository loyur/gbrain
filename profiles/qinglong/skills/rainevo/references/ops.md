# rainevo 运维参考

> 更新时间：2026-05-06

## 定时任务

> 完整 cron 列表以 `references/cron.md` 为准。

| Job | Schedule |
|-----|----------|
| `rainevo-auto-confirm` | 每2小时 |
| `rainevo-retry-pending` | 每日 9:00 / 21:00 |
| `rainevo-forget-prune` | 每周六 00:20 |
| `rainevo-sunday-workflow` | 每周日 22:00 |
| `cron-heal-watcher` | 每2小时 |
| `harness-evolution-weekly` | 每周日 22:00 |

## Wiki 运维命令

```bash
# 编译
python3 -m skills.rainevo.wiki_manager compile --domain ai

# 门禁全链路
python3 -m skills.rainevo.wiki_manager quality gate --domain ai --threshold 5 --post-check --auto-heal --json

# 一致性检查
python3 -m skills.rainevo.wiki_manager quality check --domain all --json

# 自愈
python3 -m skills.rainevo.wiki_manager quality heal --domain ai --dry-run

# Cron 自愈
python3 skills/rainevo/scripts/cron_heal_watcher.py --dry-run
```
