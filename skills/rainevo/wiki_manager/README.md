# Rainevo WikiOps Module

`skills.rainevo.wiki_manager` is the Rainevo module for wiki collection,
compilation, quality gates, maintenance, cross-references, indexing, cleanup,
pipeline orchestration, and reports.

This directory is a module, not a standalone agent skill.  `SKILL.md` is kept
only as a compatibility pointer; do not add trigger rules or dispatch rules
there.

## Dual Vault Model

The knowledge base uses two vaults, both under `skills/rainevo/memory/`:

- **`macraw/` — raw document store.** Uncompiled source material (collected
  articles, session logs, report originals). Not version-controlled.
- **`macwiki/` — LLM-compiled knowledge base.** Human-machine co-readable
  Obsidian vault produced by compiling `macraw/` raw via the LLM pipeline.
  Version-controlled via git.

Invariants: raw never enters `macwiki/`; compiled never enters `macraw/`.
Section directories are frozen without explicit authorization; new content is
classified into existing sections by the LLM (see each domain `index.md` for
the authoritative section list).

## Entry Points

Use the module entry point for new automation:

```bash
python3 -m skills.rainevo.wiki_manager --help
python3 -m skills.rainevo.wiki_manager compile --domain finance
python3 -m skills.rainevo.wiki_manager gate --domain finance --count-only --json
python3 -m skills.rainevo.wiki_manager pipeline --domain finance --dry-run
python3 -m skills.rainevo.wiki_manager finance-quality-gate --dry-run --json
python3 -m skills.rainevo.wiki_manager vault-index --domain all --hot-only
```

The legacy script path remains supported for cron and manual commands:

```bash
python3 skills/rainevo/scripts/wiki.py compile --domain finance
python3 skills/rainevo/scripts/wiki.py quality check --domain all --json
python3 skills/rainevo/scripts/wiki.py index --domain all --incremental
```

The Rainevo top-level CLI still delegates to the same module surface:

```bash
python3 -m skills.rainevo.cli wiki compile --domain ai
python3 -m skills.rainevo.cli quality gate --domain ai --threshold 5 --post-check --auto-heal --json
python3 -m skills.rainevo.cli index --domain all --incremental
```

## Command Surface

| Command | Current behavior |
|---|---|
| `collect` | Thin wrapper over the existing domain collectors. Collectors write raw only. |
| `compile` | Existing raw to compiled compiler with plan/resume support. |
| `maintain` | Existing maintenance entry for migration/index upkeep. |
| `quality` | Thin wrapper over `quality.py check/heal/templates/compiled-audit/patrol/query`. |
| `finance-quality-gate` | Module-owned finance raw quality gate (`finance_quality_gate.py`). |
| `crossref` | Existing full or incremental cross-reference refresh. |
| `semantic-crossref` / `crossref-suggest` | Legacy-backed LLM association engine that writes `## 关联知识`; not equivalent to deterministic `crossref`. |
| `build-index` | Rebuilds compiled wiki category/root indexes. |
| `index` | Thin wrapper over `scripts/index_memory.py` for Rainevo memory indexing. |
| `vault-index` / `hot-index` | Module-owned `_index.md` and `hot.md` generator. |
| `health-check` | Module-owned all-domain wiki health report. |
| `finance-quality-gate` | Module-owned finance raw quality gate; use `--dry-run` for read-only mode, `--archive` for moving archive candidates. |
| `add-internal-links` / `linking` | Module-owned compiled wiki internal link writer; `--dry-run` previews. |
| `finance-link-builder` | Module-owned finance raw sector/stock frontmatter linker; `--dry-run` previews and `--apply` writes. |
| `cleanup` / `cleanup-orphans` | Existing raw/state/gbrain orphan cleanup. Default is dry-run. |
| `pipeline` | Thin wrapper over `cron/wiki_pipeline.sh`, which keeps lock/log/status handling. |
| `report` | Reads the latest run report. |

Roadmap aliases and docs use `build-index` for wiki page indexes and `index` for
Rainevo memory indexing to keep the two operations distinct.

## Legacy Script Status

Prefer the module entry point for new calls.  These old script paths remain for
cron and manual compatibility:

| Legacy script | Status | Canonical direction |
|---|---|---|
| `../scripts/wiki.py` | Compatibility shim for the whole WikiOps surface. | `python3 -m skills.rainevo.wiki_manager ...` |
| `../scripts/wiki_compile.py` | Deprecated wrapper. | `python3 -m skills.rainevo.wiki_manager compile ...` |
| `../scripts/wiki_maintenance.py` | Deprecated wrapper; no-domain mode preserves old ai+finance behavior. | `python3 -m skills.rainevo.wiki_manager maintain ...` |
| `../scripts/wiki_notify_review.py` | Deprecated wrapper. | `python3 -m skills.rainevo.wiki_manager notify-review ...` |
| `../scripts/wiki_finance_health_report.py` | Legacy implementation retained; now calls the correct finance quality gate path. | Pending module report parity. |
| `../scripts/wiki_health_check.py` | Deprecated wrapper. | `python3 -m skills.rainevo.wiki_manager health-check ...` |
| `../scripts/wiki_finance_quality_gate.py` | Deprecated wrapper. | `python3 -m skills.rainevo.wiki_manager finance-quality-gate ...` |
| `../scripts/wiki_cross_references.py` | Legacy LLM association engine retained; not equivalent to `crossref`. | `python3 -m skills.rainevo.wiki_manager semantic-crossref ...` |
| `../scripts/index_wiki.py` | Deprecated wrapper; module implementation remains distinct from `build-index`. | `python3 -m skills.rainevo.wiki_manager vault-index ...` |
| `../scripts/wiki_add_internal_links.py` | Deprecated wrapper. | `python3 -m skills.rainevo.wiki_manager add-internal-links ...` |
| `../scripts/wiki_finance_link_builder.py` | Deprecated wrapper. | `python3 -m skills.rainevo.wiki_manager finance-link-builder ...` |

## Module Boundaries

- Collectors write only to `raw/`; they do not write compiled pages.
- The compiler is the only normal path that writes `compiled/` pages.
- Quality checks, audits, patrols, and gates are read-only by default.
- Heal/fix/maintenance modes must be explicit before rewriting files.
- `cleanup` and `cleanup-orphans` default to dry-run; destructive cleanup requires `--apply`.
- Model selection and fallback policy are not hard-coded here.  They stay in
  `llm_adapter`, environment variables, and the Hermes runtime config.
- Domain-specific policy, especially finance naming and category rules, must
  stay isolated from generic AI/reading behavior.
- Cron may keep shell wrappers for locking, log rotation, and status files, but
  operationally belongs to this WikiOps module.

## Current Pipeline

`skills/rainevo/cron/wiki_pipeline.sh` remains the stable cron wrapper:

```bash
bash skills/rainevo/cron/wiki_pipeline.sh finance
bash skills/rainevo/cron/wiki_pipeline.sh ai --dry-run
python3 -m skills.rainevo.wiki_manager pipeline --domain reading --dry-run
```

The shell wrapper performs:

1. Domain source collection.
2. Compile gate and bounded compile.
3. Finance naming guard when `domain=finance`.
4. Compile marker gate.
5. Incremental Rainevo memory indexing.
6. Status file and log rotation.

Keep the shell wrapper compatible with current cron usage.  New Python
orchestration can be added behind the `pipeline` command after parity checks,
but should not remove the shell path until cron has migrated.

## Implementation Map

| Area | Files |
|---|---|
| CLI facade | `__main__.py`, `core.py`, `../scripts/wiki.py` |
| Compile | `compiler.py`, `batch.py`, `planner.py`, `compile_config.py`, `stock_merge.py` |
| State/index | `state_index.py`, `run_report.py`, `indexer.py` |
| Collection | `base_collector.py`, `collect_*_sources.py`, `collect_finance_wiki_*.py` |
| Quality/gates | `quality.py`, `wiki_consistency_check.py`, `wiki_patrol.py`, `wiki_full_patrol.py` |
| Maintenance | `maintenance.py`, `cleanup_orphans.py`, `query.py`, `thesis_tracker.py` |
| Utility migrations | `health_check.py`, `finance_quality_gate.py`, `vault_index.py`, `internal_links.py`, `finance_link_builder.py` |
| Cross-reference | `crossrefs.py`, compiler incremental refresh hooks; `../scripts/wiki_cross_references.py` stays legacy-backed because it is an LLM write engine. |

## Low-Risk Migration Policy

- Keep old scripts as wrappers or compatibility paths until all cron jobs and
  references have moved.
- Prefer adding aliases and thin adapters before moving files.
- Do not delete old wiki scripts in the same change that introduces a new module
  command.
- For cron changes, preserve `bash skills/rainevo/cron/wiki_pipeline.sh <domain>`
  behavior and keep `scripts/cron/wiki_pipeline.sh` as the external wrapper.
- Validate with `python3 -m skills.rainevo.wiki_manager --help`, targeted syntax
  checks, and the narrow command being changed.

## Roadmap

- Move more scattered `skills/rainevo/scripts/wiki_*.py` implementations behind
  module commands after parity checks.
- Emit a shared JSON schema for pipeline, gate, quality, cleanup, and report
  outputs.
- Add a Python-native pipeline orchestrator only after it can reproduce the
  current shell lock/log/status behavior.
- Retire old script implementations only after callers are confirmed to use the
  module entry points or wrappers.
