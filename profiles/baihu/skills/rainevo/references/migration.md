# Rainevo Migration

## Phase 1: Canonical Entry

- `skills/rainevo/SKILL.md` is the canonical skill entry.
- `skills/rainevo/cli.py` is the canonical CLI entry.
- Route memory, Wiki, evolution, healing, and quality intents to Rainevo.
- Keep legacy implementation paths working while callers migrate.

## Phase 2: Public Naming

- New docs, prompts, routes, and cron payloads use Rainevo naming.
- Legacy names are implementation details only and should not appear in new task briefs.
- AGENTS Skill Resolver points memory/evolution/Wiki intents to Rainevo.

## Phase 3: Cron And Script Migration

- Prefer editing cron payload commands to `python3 -m skills.rainevo.cli ...` without changing schedule semantics.
- Keep old job names until run history and alerting are stable.
- Add Rainevo-named wrappers before changing low-level paths.

## Phase 4: Namespace Migration

Only after tests and cron are stable:

- Move implementation modules to a Rainevo namespace.
- Leave shim modules under legacy paths only while cron/import/test references remain.
- Remove legacy routing after no references remain.

## Phase 5: Module Consolidation

- Fold cross-Agent ops surfaces into `skills/rainevo/agent_ops/`.
- Register ops entry points through `python3 -m skills.rainevo.cli ops ...`.
- Keep Rainevo subdomains modular; each capability belongs to one focused module and should not be reintroduced as a separate top-level skill.
