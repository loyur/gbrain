# Rainevo Architecture

Rainevo unifies memory, evolution, knowledge-base, and operations surfaces through independent modules.

| Surface | Purpose | Implementation |
|---|---|---|
| Memory | Recall, durable facts, operational decisions, preferences, rules | Rainevo memory engine + fusion queue |
| Knowledge base | External source material, raw→compiled Wiki pages, human-readable pages | Rainevo wiki engine + memory index |
| Evolution | Gap discovery, freshness checks, quality gates, healing, dispatch feedback | Rainevo audit/heal/doctor |
| Operations | Cross-Agent interface contracts, checklists, cron/system diagnostics | Rainevo `agent_ops` module |

## Modules

| Module | Responsibility |
|---|---|
| `core/` | Shared runtime paths, LLM/config adapters, and context utilities. |
| `memory/` | Durable memory models, recall/index storage, and wiki-backed memory data. |
| `wiki_manager/` | Wiki compilation, quality gates, consistency checks, and compiled-page policy. |
| `heal/` | Conservative cron, system, and Wiki healing commands. |
| `agent_ops/` | Cross-Agent ops orchestration, canonical interface tables, checklists, and ops doctor. |
| `scripts/` | Command implementations for wiki, index, audit, migration, and wrapper flows. |

Each module owns one functional surface. New Rainevo capabilities should be added under the closest existing module, or a new focused module if the responsibility is genuinely new.

## Data Flow

```text
verified conclusion
  -> rainevo crystallize
  -> auto_crystallize.py
  -> Rainevo pending queue
  -> fusion_write.py
  -> Rainevo memory

external source / research material
  -> wiki raw/
  -> rainevo wiki compile
  -> wiki compiled/
  -> rainevo index
  -> Rainevo memory

task planning / dispatch
  -> rainevo evolve seed
  -> Rainevo dispatch seed
  -> bounded recall + audit actions

knowledge governance
  -> rainevo evolve manifest
  -> entity/relation manifest in state/rainevo
  -> rainevo evolve lifecycle
  -> bounded lifecycle action report

cross-Agent ops
  -> rainevo ops interface/checklist/doctor
  -> agent_ops contracts
  -> workspace checks + Rainevo health actions
```

## Hybrid Knowledge Engine

Rainevo deliberately uses a two-layer knowledge-engine shape:

| Layer | Audience | Role | Primary paths |
|---|---|---|---|
| Wiki layer | Humans and reviewers | Compile raw source material into readable, auditable Markdown pages. | `skills/rainevo/memory/macraw/*/raw`, `skills/rainevo/memory/macwiki/<domain>/<category>`, `skills/rainevo/wiki_manager/` |
| Memory layer | Agents and dispatch workflows | Recall, rank, and reuse stable facts, prior decisions, and indexed Wiki pages. | `skills/rainevo/scripts/index_memory.py`, `skills/rainevo/scripts/active_recall.py`, `skills/rainevo/scripts/dispatch_seed.py`, fusion queue |

The Wiki layer is the source-of-truth surface for structured knowledge. The
memory layer is the active context surface for agents. Vector/full-text recall
is still useful, but it must index compiled knowledge and verified memory rather
than replace the Wiki compilation process.

Active recall is bounded and fail-open: task dispatch can request a compact
recall packet, but retrieval latency or missing indexes must not block the task.
Important recalled claims still need source verification before crystallization
or code/config changes.

The entity manifest and lifecycle report are governance indexes, not canonical
knowledge pages. They aggregate existing raw/compiled/frontmatter/cross-reference
signals into `state/rainevo/` so dispatch can see missing, stale, or orphan-like
candidates without automatically deleting, archiving, or rewriting Wiki content.

## Naming Decision

`rainevo` is canonical for humans and agents. Existing legacy paths stay as compatibility implementation details until cron jobs and imports are migrated.

## Storage

| Data | Location |
|---|---|
| Memory pages/chunks/links/facts/jobs | Rainevo memory engine |
| Fusion pending queue | legacy-compatible pending queue |
| Fusion processed queue | legacy-compatible processed queue |
| Wiki raw | Rainevo Wiki raw storage |
| Wiki compiled | Rainevo Wiki compiled storage |
| Entity/relation manifest | `state/rainevo/entity_manifest.json` |
| Lifecycle report | `state/rainevo/lifecycle_report_latest.json` |
| Evolution reports/state | Rainevo reports/state |

## Non-goals

- Do not reintroduce OpenClaw memory-core.
