# Rainevo Commands

## Recall

```bash
python3 -m skills.rainevo.cli recall "OpenClaw runtime guardrails" --limit 5
```

## Write Memory

```bash
python3 -m skills.rainevo.cli write "stable operational note" \
  --source-memory-id manual:stable-note \
  --source-file manual \
  --source-type manual \
  --dry-run
```

## Crystallize Verified Conclusions

```bash
python3 -m skills.rainevo.cli crystallize \
  --task "任务名" \
  --verdict pass \
  --conclusions "结论1;结论2" \
  --domain infra
```

## Wiki

```bash
python3 -m skills.rainevo.wiki_manager --help
python3 -m skills.rainevo.wiki_manager collect --domain finance --dry-run
python3 -m skills.rainevo.wiki_manager compile --domain finance --context-seed templates/dispatch-seed-rainevo.md
python3 -m skills.rainevo.wiki_manager gate --domain finance --count-only --json
python3 -m skills.rainevo.wiki_manager maintain --domain all --apply
python3 -m skills.rainevo.wiki_manager notify-review --domain all --days 14 --limit 20
python3 -m skills.rainevo.wiki_manager quality check --domain all --json
python3 -m skills.rainevo.wiki_manager crossref --domain finance --incremental --page finance/compiled/个股分析/000001.SZ-平安银行.md
python3 -m skills.rainevo.wiki_manager semantic-crossref --domain finance --limit 10 --skip-existing
python3 -m skills.rainevo.wiki_manager health-check --check empty,orphan
python3 -m skills.rainevo.wiki_manager finance-quality-gate --dry-run --json
python3 -m skills.rainevo.wiki_manager vault-index --domain all --hot-only
python3 -m skills.rainevo.wiki_manager add-internal-links --domain finance --dry-run
python3 -m skills.rainevo.wiki_manager finance-link-builder --dry-run --json
python3 -m skills.rainevo.wiki_manager index --domain all --incremental
python3 -m skills.rainevo.wiki_manager cleanup --domain finance --dry-run
python3 -m skills.rainevo.wiki_manager pipeline --domain finance --dry-run

python3 -m skills.rainevo.cli wiki compile --domain ai --context-seed templates/dispatch-seed-rainevo.md
python3 -m skills.rainevo.cli quality gate --domain ai --threshold 5 --post-check --auto-heal --json
python3 -m skills.rainevo.cli quality check --domain all --json
python3 -m skills.rainevo.cli index --domain all --incremental
```

`skills/rainevo/scripts/wiki.py` remains the compatibility script path for the
same WikiOps module command surface.

Deprecated one-off wrappers such as `wiki_compile.py`, `wiki_maintenance.py`,
and `wiki_notify_review.py` still run, but new docs and automation should use
`python3 -m skills.rainevo.wiki_manager ...`. Legacy script paths for
`health-check`, `finance-quality-gate`, `vault-index`, `add-internal-links`,
and `finance-link-builder` are deprecated wrappers over module-owned
implementations. `semantic-crossref` remains legacy-backed because it is an LLM
write engine and needs separate parity work before its core can move.

## Evolution

```bash
python3 -m skills.rainevo.cli evolve audit --domain all --write-report --json
python3 -m skills.rainevo.cli evolve seed --task "wiki 编译" --output tmp/rainevo-seed.md
```

## Healing And Doctor

```bash
python3 -m skills.rainevo.cli heal maintain
python3 -m skills.rainevo.cli heal wiki
python3 -m skills.rainevo.cli doctor
```

## Agent Ops

```bash
python3 -m skills.rainevo.cli ops interface
python3 -m skills.rainevo.cli ops checklist
python3 -m skills.rainevo.cli ops doctor --json
```
