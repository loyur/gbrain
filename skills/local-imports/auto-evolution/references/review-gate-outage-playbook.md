# Review Gate Outage Playbook

When `scripts/review_gate.sh --tier high` fails (GLM-5.2 HTTP 422 / Codex HTTP 401 / etc.), follow this 5-step playbook. Established 2026-06-19 when the dispatcher reported `Broken pipe / no_change` for 4 rounds while qingshe had actually completed work; subsequent incident on 2026-06-19 root-caused GLM 422 to a 3-spurious-`)` bug in `scripts/glm_review.sh` heredoc openers, and Codex 401 to `CODEX_API_KEY=*** env pollution forcing the Codex CLI onto the wrong auth branch.

## Step 1: Diagnose first

Run these probes in order to localize the failure:

```bash
# 1a. Is GLM API itself working?
bash scripts/glm_review.sh --paths tests/test_auto_evolution_contract.py 2>&1 | tail -10
# Look for: HTTP 200 + verdict JSON. If 422, jump to Step 4 (GLM diagnostics).
# If 200 but verdict is FAIL on a benign diff, jump to Step 5 (GLM blind-spot check).

# 1b. Is Codex CLI OAuth healthy?
env -u CODEX_API_KEY codex doctor 2>&1 | head -20
# Look for: 'auth configured', 'websocket connected', 'stored ChatGPT tokens true'. 
# If 'Incorrect API key provided: codex-ap****rver' appears, jump to Step 3 (Codex env pollution).

# 1c. Are the failures correlated (single root cause) or independent?
# If both 1a and 1b fail, check whether the same env var is at fault. Often they ARE independent.
```

## Step 2: Don't blanket-skip the gate

Per skill §Medium-High Acceptance, "skip review_gate" is only acceptable for **test-only** rounds with these conditions ALL met:

1. allowed files are all in `tests/`
2. fresh verification (pytest) all pass
3. at least one independent post-hoc review is clean:
   - GLM direct call on same diff returns PASS/PASS_WITH_NOTE, OR
   - Codex with `CODEX_API_KEY` unset returns PASS, OR
   - 白虎 (opencode-go) review explicitly says `no blockers`
4. commit / trace / wiki explicitly mark `review_gate=skipped`, `posthoc_review`, `fresh_verification`, `followup`

If a future medium-high round bypasses gate without all four conditions, it is a governance violation — escalate to 朱雀 and pause the run.

## Step 3: Fix Codex env pollution

If Step 1b shows `Incorrect API key provided: codex-ap****rver`, the local Hermes app-server exports `CODEX_API_KEY=*** as a sentinel; the Codex CLI 0.141.0 mis-reads this as a real OpenAI Responses API key and hits `api.openai.com` 401.

**Fix in `scripts/codex_review_gate.sh` codex-cli branch** (around line 600):

```bash
# Conditional strip — only strip the sentinel, NOT a real API key
if [[ "${CODEX_API_KEY:-}" == "codex-app-server" ]]; then
    run_with_timeout "$REVIEW_DIR/review_output.txt" env -u CODEX_API_KEY "$CODEX_BIN" review -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
else
    run_with_timeout "$REVIEW_DIR/review_output.txt" "$CODEX_BIN" review -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
fi
```

Verify with: `env -u CODEX_API_KEY codex doctor` should show `auth configured` + `websocket connected`.

## Step 4: Add GLM non-200 diagnostics

If Step 1a shows HTTP 422 / 5xx with no body, the existing `scripts/glm_review.sh` only logs the status code, which is useless for post-mortem. Add a diagnostics block that writes the sanitized provider body to `$REVIEW_DIR/glm_provider_error.txt`:

```bash
if [[ "$http_status" != "200" ]]; then
    local sanitized_body
    sanitized_body=$(printf '%s' "$body_only" | head -c 500 | tr -d '\0' | tr '\n' ' ')
    echo "{\"verdict\":\"FAIL\",\"reasons\":[\"GLM API HTTP $http_status: $sanitized_body\"],\"risks\":[\"review unavailable\"]}"
    if [[ -n "${REVIEW_DIR:-}" ]] && [[ -d "$REVIEW_DIR" ]]; then
        printf 'GLM provider error body (sanitized, first 500 chars):\n%s\n' "$body_only" > "$REVIEW_DIR/glm_provider_error.txt" 2>/dev/null || true
    fi
    return 0
fi
```

This makes future root-cause analysis possible — the 2026-06-19 GLM 422 was originally diagnosed only as "GLM API HTTP 422" with no body, and the root cause (heredoc bug) was found only after re-trying and capturing the body in a later round.

## Step 5: Re-verify and resume

After Step 3 + Step 4:

```bash
# 5a. Re-test GLM directly
bash scripts/glm_review.sh --paths tests/test_auto_evolution_contract.py
# Expect: HTTP 200 + verdict JSON

# 5b. Re-test full review_gate on a benign diff
REVIEW_TIER=high CODEX_REVIEW_PATHS='tests/test_auto_evolution_contract.py' \
  bash scripts/review_gate.sh --uncommitted
# Expect: GLM Review: PASSED → Status: PASS

# 5c. Resume the manual run from Round 02 onward
```

If 5b still fails, escalate to 朱雀 with `zhuque_review_gate_outage_plan.md`-style diagnostic report (GLM status, Codex doctor output, recent commits, current `CODEX_API_KEY` env, recent trace.json verdicts).

## Lessons learned (2026-06-19)

1. **Don't trust "Broken pipe" as a transient failure.** It usually means the upstream API actually returned a 4xx/5xx that the wrapper didn't preserve. Always add diagnostics BEFORE assuming transient.
2. **Don't trust Codex CLI auth in a Hermes session.** The app-server exports `CODEX_API_KEY=*** sentinel that breaks Codex CLI's auth branch detection. Conditional strip the sentinel, never the whole env var.
3. **Don't blanket-skip the gate.** Test-only + post-hoc GLM clean is the ONLY acceptable skip path. Round 1 of 2026-06-19 was the last accepted exception.
4. **Don't allow 27B to auto-commit on gate failure.** That is a governance violation. The run must be paused, escalated, or downgraded with full audit trail.
5. **GLM-5.2 has a documented blind spot on bash heredoc-in-$(...) diffs.** When a heredoc-related diff triggers GLM FAIL, always take Codex (GPT-5.5) second opinion and verify with `bash -n`. See `glm-5.2-heredoc-blindspot.md` for full details.

## See also

- `glm-5.2-heredoc-blindspot.md` — GLM-5.2 specific blind spot
- `no-change-diagnostic.md` — three-path diagnostic for dispatcher no_change classifications
- `~/.hermes/reports/agent_artifacts/2026-06-19/zhuque_review_gate_outage_plan.md` — full 2026-06-19 incident report
