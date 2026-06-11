# Rainevo API Reference

> 更新时间：2026-05-06

## Wiki 编译

```bash
# 统一入口
python3 -m skills.rainevo.wiki_manager compile --domain ai
python3 -m skills.rainevo.wiki_manager lint --domain finance
python3 -m skills.rainevo.wiki_manager maintain --domain all --apply

# 编译（支持 context-seed）
python3 -m skills.rainevo.wiki_manager compile --domain ai --context-seed templates/dispatch-seed-rainevo.md
```

`python3 skills/rainevo/scripts/wiki.py ...` remains a compatibility shim for
old cron and manual commands.

## 质量门禁

```bash
# 统一入口
python3 -m skills.rainevo.wiki_manager quality gate --domain ai --threshold 5 --post-check --auto-heal --json
python3 -m skills.rainevo.wiki_manager quality check --domain ai --json
python3 -m skills.rainevo.wiki_manager quality heal --domain ai --dry-run
```

## 进化审计

```bash
python3 skills/rainevo/scripts/rainevo_evolution_audit.py --domain all --write-report
python3 skills/rainevo/scripts/rainevo_evolution_audit.py --domain ai --json
```

## 派工 seed

```bash
python3 skills/rainevo/scripts/dispatch_seed.py --task "rainevo wiki 编译" --output tmp/rainevo-dispatch-seed.md
```

## gbrain 入库

```bash
python3 -m skills.rainevo.wiki_manager index --domain all
```

## Cron 自愈

```bash
python3 skills/rainevo/scripts/cron_heal_watcher.py --dry-run
python3 skills/rainevo/scripts/cron_heal_watcher.py
```

## 收口结晶

```bash
python3 skills/rainevo/scripts/memory_consolidation/auto_crystallize.py --task "任务名" --verdict "pass" --conclusions "结论" --domain "infra"
```

## LLM 调用

```python
from skills.rainevo.core.llm_config import call_llm, call_llm_str

result = call_llm(prompt, system_prompt="你是编译器", max_tokens=2048)
# → {"ok": True, "content": "...", "retries": 0}
```
