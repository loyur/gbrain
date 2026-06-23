# Hermes Home

This repository is the local Hermes home: agent rules, skills, scripts,
Rainevo knowledge workflows, local model helpers, and runtime integration docs.

For the current folder map, see [`rules/hermes_layout_policy.md`](rules/hermes_layout_policy.md).

## Important Paths

| Path | Purpose |
|---|---|
| `AGENTS.md` | Agent routing authority: roles, gates, and red lines. |
| `rules/` | Detailed role, routing, and gate rules referenced by `AGENTS.md`. |
| `skills/rainevo/` | Rainevo skill implementation and documentation. |
| `skills/rainevo/memory/macwiki/` | Canonical Rainevo Wiki raw/compiled store used by compile, quality, and index jobs. |
| `scripts/rainevo.py` | Unified Rainevo CLI entry point. |
| `scripts/model_distillation/` | Distillation data generation and teacher baseline tooling. |
| `skills/localmodel/` | Unified local model skill: `training/` for tuning plans and `runtime/` for trained on-demand model modules. |
| `model_tuning/` | Hermes model-tuning entrypoint for large data, logs, safetensors, checkpoints, adapters, and accepted distillation datasets. |
| `external_archive/` | Hermes archive entrypoint for bulky historical raw data and snapshots. |

## Rainevo

Rainevo is the unified operating layer for long-term memory, Wiki compilation,
knowledge evolution, quality checks, indexing, and conservative healing.

Common commands:

```bash
python3 scripts/rainevo.py doctor
python3 scripts/rainevo.py wiki compile --domain finance
python3 scripts/rainevo.py quality check --domain all --json
python3 scripts/rainevo.py index --domain finance --incremental
python3 scripts/cron_status_reconcile.py --json
python3 scripts/audit_pending_crystallization.py --json
python3 scripts/profile_preflight.py --json
python3 scripts/system_health_dashboard.py --json
```

## Wiki Locations

The Rainevo Wiki is split into two top-level directories under `skills/rainevo/memory/`:

- **`macwiki/`** — compiled wiki pages (Obsidian vault). Domain folders (`finance`, `ai`, `reading`, `note`, `rainevo`) hold category subdirectories directly (no `compiled/` layer).
- **`macraw/`** — original source documents. Mirrors the domain structure (`<domain>/raw/`).

```text
skills/rainevo/memory/macwiki/   # compiled wiki (Obsidian vault)
skills/rainevo/memory/macraw/    # raw source documents
```

There is also a lightweight external Obsidian-style vault at:

```text
~/.hermes/wiki/main/
```

That vault is separate from the canonical Rainevo compile/index store unless a
sync workflow explicitly connects them.

## Runtime Noise

The Hermes home also contains local-only runtime surfaces such as `venvs/`,
`logs/`, `state/`, `run/`, `tmp/`, `memory/`, `reports/`, and `models/`.
These are intentionally ignored or treated as operational state rather than
source code.
