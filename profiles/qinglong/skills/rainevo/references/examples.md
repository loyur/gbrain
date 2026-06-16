# rainevo 使用示例

> 更新时间：2026-05-06

## Wiki 编译

```bash
# 编译 AI wiki，注入规范 seed
python3 skills/rainevo/scripts/wiki.py compile --domain ai --context-seed templates/dispatch-seed-rainevo.md

# 增量编译 finance wiki
python3 skills/rainevo/scripts/wiki.py compile --domain finance --since 2026-05-01
```

## 全链路门禁

```bash
python3 skills/rainevo/scripts/quality.py gate \
  --domain ai --threshold 5 \
  --context-seed templates/dispatch-seed-rainevo.md \
  --post-check --auto-heal --json
```

## 分步质量检查

```bash
python3 skills/rainevo/scripts/quality.py check --domain ai --json
python3 skills/rainevo/scripts/quality.py heal --domain ai --dry-run
python3 skills/rainevo/scripts/quality.py heal --domain finance
```

## Cron 自愈

```bash
python3 skills/rainevo/scripts/cron_heal_watcher.py --dry-run
python3 skills/rainevo/scripts/cron_heal_watcher.py --job <job-id>
```

## 进化审计

```bash
python3 skills/rainevo/scripts/rainevo_evolution_audit.py --domain all --write-report
```

## gbrain 入库

```bash
python3 skills/rainevo/scripts/index_memory.py --all
```
