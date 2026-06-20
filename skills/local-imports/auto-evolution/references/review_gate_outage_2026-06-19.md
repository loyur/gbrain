# Review Gate Outage — 2026-06-19 Root Cause and Recovery

## Summary

On 2026-06-19, `scripts/review_gate.sh --tier high --uncommitted` failed for
the manual_multi_round auto-evolution run. The 27B qingshe report summarized
the failure as `GLM-5.2: FAIL (HTTP 422) + Codex: FAIL (HTTP 401)`.
That summary **conflated two unrelated root causes**. The recovery required
fixing both, plus three follow-up issues found by the Codex independent
review.

## Root cause 1 — GLM-5.2 HTTP 422 was NOT transient

### Initial misdiagnosis
Zhuque's first read of the symptom (HTTP 422) plus the provider returning
200 on a minimal request led to the guess "transient provider validation
failure / model routing". This was wrong.

### Real root cause
`scripts/glm_review.sh` had **three Python heredocs inside `$(...)`
command substitutions** with a spurious trailing `)` on the opener line:

```bash
# BROKEN — heredoc body captured as string, not executed
output=$(python3 - <<'PY')
import json, sys
...
PY
)

# FIXED — heredoc body passed to python3 stdin, executed
output=$(python3 - <<'PY'
import json, sys
...
PY
)
```

With the broken form, the heredoc **body** (the Python source) was
captured as the request body string. Z.AI's BigModel Anthropic-compatible
endpoint returned 422 with:

```json
{"detail":[{"type":"json_invalid","loc":["body",1],"msg":"JSON decode error","input":{},"ctx":{"error":"Expecting value"}}]}
```

### Diagnosis recipe
1. Add body capture to `glm_review.sh` non-200 branch:
   ```bash
   if [[ "$http_status" != "200" ]]; then
     local sanitized
     sanitized=$(printf '%s' "$body_only" | head -c 500 | tr -d '\0')
     echo "{\"verdict\":\"FAIL\",\"reasons\":[\"GLM API HTTP $http_status: $sanitized\"],...}"
     [[ -n "${REVIEW_DIR:-}" ]] && printf '%s\n' "$body_only" > "$REVIEW_DIR/glm_provider_error.txt"
   fi
   ```
2. Run `bash scripts/glm_review.sh --paths <harmless>` and inspect
   `glm_provider_error.txt`. If body is `import json, sys` instead of JSON,
   it is the heredoc bug.
3. Fix by removing the trailing `)` from opener lines.

### Empirical proof
- VARIANT 1 (with `)`) → body captures Python source → 422
- VARIANT 2 (without `)`) → body captures `json.dumps` output → 200

### GLM-5.2 review blind spot
After the fix, GLM-5.2 reviewed the diff and returned **FAIL**, claiming
the `)` removal broke bash syntax / heredoc quoting. This is a known
GLM-5.2 blind spot on the bash `heredoc-in-$(...)` pattern. Objective
rebuttal:

1. The diff shows `<<'PY'` delimiter unchanged; only the trailing `)` on
   the opener was removed.
2. `bash -n scripts/glm_review.sh` passes.
3. The VARIANT test above proves the fix is correct.
4. GLM ITSELF now returns 200 because of this exact fix.

Codex (GPT-5.5) correctly understood the diff.

## Root cause 2 — Codex HTTP 401 was env pollution, not quota

### Symptom
Codex CLI returned `Incorrect API key provided: codex-ap****rver`.

### Real root cause
The current shell environment contains `CODEX_API_KEY=***` placeholder
sentinel (length 16, matches `codex-app-server`). Codex CLI 0.141.0 sees
that env var and routes to `api.openai.com` Responses API-key auth
instead of the local ChatGPT OAuth flow.

### Diagnosis recipe
```bash
codex doctor                              # wrong endpoint
env -u CODEX_API_KEY codex doctor         # correct: ChatGPT OAuth websocket
```

### Fix (precise, not blanket)
In `scripts/codex_review_gate.sh` around line 596, replace:

```bash
run_with_timeout "$REVIEW_DIR/review_output.txt" "$CODEX_BIN" review \
  -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
```

with conditional sentinel-stripping (do **not** unconditionally
`env -u CODEX_API_KEY` — that breaks CI setups with real API keys):

```bash
# Strip only the placeholder sentinel; preserve real API keys
strip_arg=()
if [[ "${CODEX_API_KEY:-}" == "*** \
then
  strip_arg=(env -u CODEX_API_KEY)
fi
run_with_timeout "$REVIEW_DIR/review_output.txt" \
  "${strip_arg[@]}" "$CODEX_BIN" review \
  -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
```

## Follow-up issues found during recovery

These were caught by the Codex independent review of the recovery commit
itself (P2/P3 are Codex review severity labels):

| ID    | Severity | File                         | Fix                                                                    |
|-------|----------|------------------------------|------------------------------------------------------------------------|
| P2-1  | medium   | `glm_review.sh` diagnostics | Build FAIL verdict via `python3 json.dumps` for quote-safety           |
| P3-1  | low      | `glm_review.sh` diagnostics | Persist `$sanitized_body` not `$body_only` to artifact                 |
| P2-2  | medium   | `codex_review_gate.sh` env  | Conditional sentinel strip, not unconditional `env -u`                 |

## Recovery commit

`d1bc9496 fix(review-gate): restore GLM high-tier + Codex env isolation + GLM diagnostics`

Only `scripts/codex_review_gate.sh` and `scripts/glm_review.sh` touched.
Forbidden files (.env, auth.json, cron/jobs.json, providers config)
unchanged. Verified via `git show --stat --name-only HEAD`.

## Round 01 governance exception

The Round 01 commit `acf120dd` landed **before** the gate was fixed.
Accepted as governance exception because:

- Test-only diff (`tests/test_auto_evolution_contract.py`)
- No dispatcher behavior change
- `pytest` 7/7 pass (baseline was 2 failed)
- Post-hoc GLM-5.2 direct review on the same diff: `PASS_WITH_NOTE`
  (non-blocking notes only)

Wiki entry must mark:

```markdown
- round_01_commit: acf120dd
- round_01_decision: accepted_by_zhuque_exception
- review_gate: skipped
- review_gate_reason: GLM-5.2 HTTP 422 + Codex HTTP 401 during original gate
- posthoc_review: GLM-5.2 direct review PASS_WITH_NOTE on same diff
- governance_note: 27B direct commit was a violation; accepted only because test-only,
  no dispatcher behavior change, and posthoc evidence is clean
- followup: rerun formal review_gate after Qinglong restores Codex env isolation /
  GLM diagnostics
```

Do **not** amend `acf120dd`'s commit message after trace/wiki reference its SHA.

## Reference

- Zhuque outage plan: `~/.hermes/reports/agent_artifacts/2026-06-19/zhuque_review_gate_outage_plan.md`
- Recovery trace: `~/.hermes/reports/agent_artifacts/2026-06-19/trace_review_gate_fix.json`
- GLM provider body example: `~/.hermes/reports/review/20260619_163258/glm_provider_error.txt`
  (after the fix)
- Codex doctor output: same `reports/review/.../review_output.txt`