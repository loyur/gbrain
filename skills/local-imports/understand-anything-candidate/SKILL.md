---
name: understand-anything-candidate
description: "Candidate checkout of Understand-Anything — updated weekly via git pull, pending manual activation review before switching to active."
version: 1.0.0
metadata:
  hermes:
    tags: [code-understanding, knowledge-graph, candidate-update, git-maintenance]
    related_skills: [understand-anything]
---

# Understand-Anything Candidate

> The candidate (pre-release) checkout of the Understand-Anything knowledge graph plugin. Updated weekly via unified-upgrader git pull; requires manual review before activation.

## Overview

This represents the candidate checkout at `~/.understand-anything/candidate/repo/`. It is automatically updated by unified-upgrader on a weekly cadence (every Sunday 01:20 via cron). The active version at `~/.understand-anything/repo/` is only switched after manual review of the candidate.

## Update Mechanism

- **Auto-update**: `git merge --ff-only origin/HEAD` via unified-upgrader
- **Smoke test**: verifies candidate HEAD matches origin/HEAD and is distinct from active repo
- **Activation**: Manual symlink/repo switch after reviewing candidate changes
- **Rollback**: `git checkout <old_commit>` via unified-upgrader snapshot

## Separation from Active

| Dimension | Candidate | Active |
|-----------|-----------|--------|
| Path | `~/.understand-anything/candidate/repo/` | `~/.understand-anything/repo/` |
| Update | Automatic (weekly) | Manual activation only |
| Risk | Low (auto-update, not in use) | Medium (in production use) |
| Review | Post-update review required | N/A |

## Cron

- **Job**: `understand-anything-update-weekly`
- **Schedule**: `20 1 * * 0` (Sunday 01:20)
- **Action**: git fetch + merge --ff-only on candidate checkout
