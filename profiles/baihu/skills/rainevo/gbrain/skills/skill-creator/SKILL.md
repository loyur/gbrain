---
name: skill-creator
version: 1.0.0
description: |
  Legacy entry for creating skills. Delegate new OpenClaw skill creation to
  autoskill for observation, proposal, duplicate, verification, registration,
  and final review-gate workflow; use skillify for completeness standards.
triggers:
  - "create a skill"
  - "new skill"
  - "improve this skill"
tools:
  - search
  - list_pages
mutating: true
---

# Skill Creator

## Contract

This skill is a compatibility alias. For OpenClaw workspace skills, it delegates
creation to `skills/autoskill/SKILL.md` and uses `skillify` as the completeness
standard. It no longer maintains a parallel manifest or resolver update flow.

## Phases

1. **Identify the gap.** What capability is missing? What user intent has no skill?
2. **Check duplicates.** Run `python3 scripts/autoskill_cli.py check` with the proposed slug, description, and triggers. If it returns `extend_existing`, update that skill instead of creating a new one.
3. **Create an inactive candidate.** Run `python3 scripts/autoskill_cli.py create`; candidates live under `tmp/autoskill/candidates/<slug>/` and are not scanned by `skill-trigger-index`.
4. **Apply skillify standards.** Ensure the candidate has frontmatter, Contract, Phases, Output Format, Anti-Patterns, and tests where deterministic behavior exists.
5. **Verify.** Run `python3 scripts/autoskill_cli.py verify --candidate <slug>` after the final candidate edit. The receipt must show `scripts/codex_review_gate.sh` with status `pass`.
6. **Register.** Run `python3 scripts/autoskill_cli.py register --candidate <slug> --receipt <verify-receipt>` only when that verify receipt passes. Registration writes `skills/<slug>/SKILL.md` as a direct child so frontmatter triggers become active.

Automatic path:

1. Record a task, failure review, or repeated workflow with `python3 scripts/autoskill_cli.py observe`.
2. Generate the inactive candidate with `python3 scripts/autoskill_cli.py propose`.
3. Use `python3 scripts/autoskill_cli.py run --observation <path-or-slug>` only when explicit automatic registration is intended. `run` verifies the candidate, registers it, and runs a final review gate over the registered `skills/<slug>/SKILL.md` diff.

Minimum candidate shape:

- Frontmatter: `name`, `version`, `description`, `triggers`, `tools`, `mutating`.
- Body sections: `Contract`, `Phases`, `Output Format`, `Anti-Patterns`.
- No `risk_level` frontmatter.

## Output Format

Autoskill duplicate decision, inactive candidate path, verification receipt, and
registered `skills/<slug>/SKILL.md` path.

## Anti-Patterns

- Creating a skill that overlaps with an existing one (violates MECE)
- Skipping autoskill duplicate checks against existing skills
- Creating a skill without triggers in frontmatter
- Adding `risk_level` frontmatter
- Registering a candidate without a passing `scripts/codex_review_gate.sh` receipt
- Creating a skill without an Anti-Patterns section
