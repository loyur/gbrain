---
name: autoskill
version: 0.1.0
description: |
  Orchestrate automatic skill observation, candidate proposal, verification,
  registration, and maintenance for Rainevo, SupremeFormless, and general
  OpenClaw skills.
triggers:
  - "autoskill"
  - "auto generate a skill"
  - "automatically create a skill"
  - "turn this workflow into a skill"
  - "make this an OpenClaw skill"
  - "automatically improve Rainevo skills"
  - "automatically improve SupremeFormless skills"
tools:
  - exec
  - read
  - write
mutating: true
---

# Autoskill

## Contract

- Creates candidate skills under `tmp/autoskill/candidates/<slug>/`, outside the active trigger index.
- Records task, review, and repeated-workflow evidence under `reports/autoskill/observations/`.
- Proposes inactive candidates from observations without calling an external LLM.
- Checks existing `SKILL.md` frontmatter by name, description, and triggers before new skill registration.
- Uses existing gates: `scripts/skill_lint.py`, `scripts/check_hermes_layout.py`, candidate tests, and `scripts/codex_review_gate.sh`.
- Registers only verified candidates as direct `skills/<slug>/SKILL.md` entries, then runs a final review gate over the registered diff.
- Supports Rainevo and SupremeFormless maintenance scans with `maintain --domain`.
- Does not introduce `risk_level`; creation authority comes from passing review gate.

## Phases

1. Run `python3 scripts/autoskill_cli.py observe --domain rainevo|supremeformless --slug <slug> --summary <summary>` to record evidence from a task, failure review, or repeated workflow.
2. Run `python3 scripts/autoskill_cli.py propose --observation <path-or-slug>` to write an inactive candidate outside `skills/`.
3. Use `skillify` to strengthen the candidate body, deterministic scripts, examples, and tests when needed.
4. Run `python3 scripts/autoskill_cli.py run --observation <path-or-slug>` when automatic registration is intended. `run` performs propose, verify, register, and final review gate.
5. Use `python3 scripts/autoskill_cli.py maintain --domain rainevo|supremeformless|all` for scheduled health reports.
6. Use `skill-optimizer` later for validation-gated refinement of existing skill bodies.

Manual compatibility path:

1. Run `python3 scripts/autoskill_cli.py check` to decide whether to extend an existing skill or create a new one.
2. Run `python3 scripts/autoskill_cli.py create` to write a candidate outside `skills/`.
3. Run `python3 scripts/autoskill_cli.py verify --candidate <slug>` after the final candidate edit.
4. Run `python3 scripts/autoskill_cli.py register --candidate <slug> --receipt <verify-receipt>` only after verify passes.

Cron entry:

- `scripts/cron/autoskill_maintain.sh` writes Rainevo and SupremeFormless maintain reports under `logs/autoskill/`.
- The cron wrapper does not create or register skills. Automatic registration requires an explicit `autoskill run` call for a specific observation or candidate.

## Output Format

- Duplicate decision: `create_new` or `extend_existing`.
- Observation path: `reports/autoskill/observations/<run-id>-<slug>.json`.
- Candidate path: `tmp/autoskill/candidates/<slug>/SKILL.md`.
- Verification receipt: `reports/autoskill/<run-id>-<slug>-verify.json`.
- Registered skill path: `skills/<slug>/SKILL.md`.
- Final review receipt: `reports/autoskill/<run-id>-<slug>-final-verify.json`.

## Anti-Patterns

- Writing an unverified candidate directly into `skills/`.
- Adding `risk_level` frontmatter.
- Creating a new skill when the duplicate check says `extend_existing`.
- Treating scheduled `maintain` reports as permission to register a new skill.
- Registering a skill without the final registered `skills/<slug>/SKILL.md` passing `scripts/codex_review_gate.sh`.
- Treating autoskill as a replacement for `skillify` or `skill-optimizer`.
