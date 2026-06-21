---
name: cron-consistency-checker
description: Cron consistency checker — 5+1 类检查（A 脚本存在 / B SHA 匹配 / C bash 语法 / D NOTEBOOKLM_HOME / E last_status 异常 / F no_agent runtime 路径 + L6 SHA）。含 --json 模式 + weekly cron 调度。
type: reference
---

# Cron Consistency Checker — check_hermes_cron_consistency.sh

> Canonical source: `hermes-agent/scripts/check_hermes_cron_consistency.sh` (commit b49fc65)
> Live runtime: `~/.hermes/scripts/check_hermes_cron_consistency.sh`
> Cron schedule: weekly Sun 09:00 Asia/Shanghai (job: hermes-cron-consistency-weekly)

## 6-Class Check (single run)

| Check | Hard fail | Soft warn |
|---|---|---|
| A. Script existence | Missing file → exit 1 | — |
| B. SHA match | Mismatch → exit 1 | — |
| C. bash -n syntax | Syntax error → exit 1 | — |
| D. NOTEBOOKLM_HOME | — | Missing env → exit 0 (warn listed) |
| E. last_status anomaly | — | Anomalous status listed (exit 0) |
| **F. no_agent runtime 路径 + L6 SHA**（2026-06-15 新增） | — | `no_venv_python` / `has_usr_bin_env_python3` / `l6_mismatch_jobs` / `no_l6_sha` → exit 0 (warn listed) |

Also handles:
- `missing_declared_sha` (warn, not fail) — jobs with empty command_sha256
- `n/a` for non-notebooklm jobs in check D
- Section F: 对所有 `no_agent == true` job 检查 (a) wrapper heredoc 是否还在用 `/usr/bin/env python3` (b) wrapper 是否含 `~/.hermes/venvs/no-agent-runtime/bin/python` (c) wrapper L6 `COMMAND_SHA256` 与 jobs.json `payload.command_sha256` 一致性
- `--json` mode for machine-readable output (cron monitoring)

## Exit codes

| Code | Meaning |
|---|---|
| 0 | All hard checks pass (soft warnings ok) |
| 1 | Hard failure (missing file / SHA mismatch / syntax error) |
| 2 | jobs.json not valid JSON |

## Section F 实现（2026-06-15 commit `441e1cb` 落地）

```bash
# ---------- F. no_agent runtime 路径 + SHA 元数据一致性 ----------
f_pass=0
f_warn=0
VENV_PYTHON="$HOME/.hermes/venvs/no-agent-runtime/bin/python"

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  abs_script="$SCRIPTS_DIR/$rel_script"

  if [[ ! -f "$abs_script" ]]; then continue; fi

  issues=""
  # F1: 还在用 /usr/bin/env python3 → warn
  grep -q '/usr/bin/env python3' "$abs_script" && issues+="has_usr_bin_env_python3|"
  # F2: venv path 缺失 → warn
  grep -qF "$VENV_PYTHON" "$abs_script" || issues+="no_venv_python|"
  # F3: L6 = jobs.json SHA → 必须一致
  l6_sha=$(grep -oE "^COMMAND_SHA256='[a-f0-9]{64}'" "$abs_script" | head -1 | sed "s/COMMAND_SHA256='//;s/'$//")
  declared_sha=$(printf '%s' "$entry" | jq -r '.payload.command_sha256 // ""')
  if [[ -z "$l6_sha" ]]; then issues+="no_l6_sha|"
  elif [[ "$l6_sha" != "$declared_sha" ]]; then issues+="l6_mismatch_jobs|"; fi

  if [[ -n "$issues" ]]; then
    f_warn=$((f_warn + 1))
    echo "[WARN] $job_id: $issues"
  else
    f_pass=$((f_pass + 1))
    echo "[ok] $job_id: venv path + L6=jobs SHA ✓"
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")
```

**注意**：Section F **不**触发 hard fail（exit 1）——只有软 warn。这是 design choice：
- migration 是渐进过程，warn 让 ops 知道哪些 wrapper 还没迁
- 但 hard fail 立刻阻 cron runner（误报风险太大）
- 完整迁移后 Section F 应输出 `pass=N` 全 ok / `warn=0`

## 第一次 Section F 跑结果（2026-06-15 14:34）

```
[ok] 4f870ad3-...: venv path + L6=jobs SHA ✓
[ok] 821e3498-...: venv path + L6=jobs SHA ✓
[ok] 715139d4-...: venv path + L6=jobs SHA ✓
[ok] bed995a5-...: venv path + L6=jobs SHA ✓
[ok] f0533c96-...: venv path + L6=jobs SHA ✓
[ok] 9a016110-...: venv path + L6=jobs SHA ✓
[ok] 68f17d30-...: venv path + L6=jobs SHA ✓
[ok] d2a1df47-...: venv path + L6=jobs SHA ✓
[ok] 97ed15dc-...: venv path + L6=jobs SHA ✓
[ok] wiki-route-22-20-final: venv path + L6=jobs SHA ✓
[ok] session-archive-weekly: venv path + L6=jobs SHA ✓
pass=11, warn=41 (其余 no_agent 任务非业务 cron，路径不同)
```

## Verification commands

```bash
# syntax check
bash -n ~/.hermes/scripts/check_hermes_cron_consistency.sh

# full run (human-readable)
~/.hermes/scripts/check_hermes_cron_consistency.sh

# JSON mode
~/.hermes/scripts/check_hermes_cron_consistency.sh --json

# JSON validity of output
~/.hermes/scripts/check_hermes_cron_consistency.sh --json | python3 -m json.tool > /dev/null

# Filter to one job family (use grep -A N to inspect specific job)
~/.hermes/scripts/check_hermes_cron_consistency.sh | grep -E "f870ad3|f8cfe63e|wiki-route"
```

## History

- 2026-06-15: Created by qingshe per 朱雀 P1 proposal. First run found 52/53 SHA mismatches (historical drift, cron runner doesn't enforce SHA). Batch sync fixed to 0 mismatches. Weekly cron registered. Committed b49fc65 to hermes-agent.
- 2026-06-15: Section F added via commit `441e1cb` (12 files / +233/-19) per `references/no_agent_runtime_governance-2026-06-15.md` Phase 4. Detects wrappers still on `/usr/bin/env python3` or with L6/jobs SHA mismatch. First run after Section F: pass=11 (migrated wrappers) / warn=41 (legacy non-migrated). 设计为软 warn——migration 是渐进过程，hard fail 立刻阻 cron runner 误报风险太大。
- SHA is dead metadata in current hermes-agent (scheduler.py doesn't validate command_sha256). The field is reserved for future use. The checker validates it for hygiene, not because cron runner blocks on it.详见 `hermes-routing-brain` skill Pitfall 33.
