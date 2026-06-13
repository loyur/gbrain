# Google Gemini: API Key vs OAuth Billing & Tier Activation

**Date:** 2026-06-13
**Trigger:** User asked to use AI Studio API Key instead of Code Assist OAuth after seeing 429 errors.

## Key Discovery: API Key Uses Prepayment, Not AI Pro Quota

Tested API Key `AIzaSyBSuB4-...` against `generativelanguage.googleapis.com`:

```
List models: ✅ (30+ models returned, including gemini-3.1-pro-preview)
generateContent: ❌ HTTP 429
  "Your prepayment credits are depleted. Please go to AI Studio
   at https://ai.studio/projects to manage your project and billing."
```

**Root cause:** AI Studio API Keys use a **prepayment credits** billing model. Google One AI Pro subscription does NOT apply to API Key usage. The two billing systems are completely independent:

| System | Auth | Billing |
|--------|------|---------|
| Gemini web app + Code Assist | OAuth (Google account) | AI Pro subscription (fixed price) |
| AI Studio API | API Key | Pay-per-token (prepayment or pay-as-you-go) |

User initially thought API Key creation would be free and share AI Pro quota. It does not.

## OAuth Token Refresh Path (401 Fix)

When Hermes reports `401: token expired or incorrect` (often seen in context compaction summaries):

```bash
# gemini CLI shares the same OAuth client_id as Hermes
# Running it refreshes ~/.hermes/auth/google_oauth.json
gemini -p "Reply with OK" --model gemini-2.5-flash
# → triggers browser OAuth if needed, refreshes token
# → Hermes picks up new token on next API call, no restart needed
```

## g1-pro-tier Activation Cannot Be Done via API

Attempted `onboardUser` with multiple body formats:

| Attempt | Body | Result |
|---------|------|--------|
| With project + metadata | `{tierId, cloudaicompanionProject, metadata}` | 400 INVALID_ARGUMENT |
| Without project | `{tierId, metadata}` | 400 INVALID_ARGUMENT |
| Minimal | `{tierId}` | 400 INVALID_ARGUMENT |

`loadCodeAssist` shows:
```json
{
  "currentTier": {"id": "standard-tier"},
  "allowedTiers": [{"id": "standard-tier"}],
  "paidTier": {"id": "g1-pro-tier"},
  "cloudaicompanionProject": "rosy-aloe-17r50",
  "manageSubscriptionUri": "https://accounts.google.com/AccountChooser?Email=ruanzeyu%40gmail.com&continue=https%3A%2F%2Fone.google.com%2Fsettings"
}
```

`paidTier` exists but `allowedTiers` only contains `standard-tier`. The tier upgrade path is visible but not API-accessible.

## gemini CLI Headless Mode (Quick Testing)

```bash
# Test individual models (each takes ~3-8s)
for model in gemini-2.5-pro gemini-2.5-flash gemini-3-pro-preview gemini-3.1-pro-preview gemini-3-flash-preview; do
  echo -n "[$model] "
  gemini -p "Reply with only: OK" --model "$model" 2>&1 | head -1
done
```

Confirmed working models (2026-06-13, standard-tier):
- ✅ gemini-2.5-pro
- ✅ gemini-2.5-flash
- ✅ gemini-3-pro-preview
- ✅ gemini-3.1-pro-preview
- ✅ gemini-3-flash-preview
- ❌ gemini-3.5-flash (404 — not yet available on standard-tier)

## Hermes Profile Verification

```bash
# Quick connectivity check via Hermes (not gemini CLI directly)
cd /Users/loyuruan/hermes-agent
./venv/bin/hermes --profile qinglong chat -q "Reply with only: OK"
# Expected: "OK" response in ~8s
```

This verifies the full chain: Hermes config → OAuth token → Code Assist API → model inference.

## Conclusion

The `google-gemini-cli` provider at standard-tier (1000 RPD + ~10 RPM) is sufficient for 青龙's usage pattern (1-3 requests per task, 2h apart). No need to chase g1-pro-tier activation or pay for API Key credits.
