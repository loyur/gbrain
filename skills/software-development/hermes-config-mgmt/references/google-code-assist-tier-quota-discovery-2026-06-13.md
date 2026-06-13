# Google Code Assist Tier & Quota Discovery

**Date:** 2026-06-13
**Trigger:** User asked "我不是 Google AI pro 吗？不应该走免费额度啊" after seeing 429 errors on qinglong (gemini-3.1-pro-preview).

## Discovery

### Code Assist Has Its Own Tier System

The `google-gemini-cli` provider in Hermes routes through **Cloud Code Assist** (`cloudcode-pa.googleapis.com`), not Google AI Studio. Code Assist has three tiers:

| Tier ID | Name | Description |
|---------|------|-------------|
| `free-tier` | Free | ~200 RPD daily limit |
| `standard-tier` | Gemini Code Assist | "Unlimited coding assistant" but ~10 RPM minute-level rate limiting |
| `g1-pro-tier` | Google One AI Pro | Requires explicit upgrade from standard-tier |

**Key finding:** The account (ruanzeyu@gmail.com) has a Google One AI Pro subscription, but Code Assist is on **standard-tier**, not `g1-pro-tier`. The Pro subscription and Code Assist tier are independent systems.

### Code Assist ≠ Google AI Studio

| Aspect | Code Assist | Google AI Studio / Gemini API |
|--------|-------------|-------------------------------|
| Endpoint | `cloudcode-pa.googleapis.com` | `generativelanguage.googleapis.com` |
| Auth | OAuth PKCE | API Key (`GOOGLE_API_KEY`) |
| Quota | Independent per-model buckets | AI Pro = unlimited |
| Use case | Coding assistant | General LLM |

### Quota Buckets (retrieved via `retrieveUserQuota` API)

```
gemini-2.5-flash:       remainingFraction: 1.0
gemini-2.5-flash-lite:  remainingFraction: 1.0
gemini-2.5-pro:         remainingFraction: 1.0
gemini-3.1-flash-lite:  remainingFraction: 1.0
```

**Notable:** `gemini-3.1-pro-preview` is NOT in the quota bucket list, but it works when called. Likely routed to the `gemini-2.5-pro` bucket internally.

### How to Query Tier + Quota

```python
# Must use Hermes venv Python (has google_oauth deps):
# /Users/loyuruan/hermes-agent/venv/bin/python3
import sys
sys.path.insert(0, '/Users/loyuruan/hermes-agent')

from agent.google_oauth import get_valid_access_token
from agent.google_code_assist import load_code_assist, retrieve_user_quota

token = get_valid_access_token()

# Tier
info = load_code_assist(token)
print(f"tier: {info.current_tier_id}")
print(f"project: {info.cloudaicompanion_project}")

# Quota
buckets = retrieve_user_quota(token)
for b in buckets:
    print(f"  {b.model_id}: {b.remaining_fraction:.0%}")
```

### The 429 Error

Error message: `HTTP 429: Gemini quota exhausted (Your quota will reset after 49s.)`

This is **minute-level rate limiting** (~10 RPM on standard-tier), NOT daily quota exhaustion. The message "resets after Ns" tells you how long to wait (~50 seconds). Normal task patterns (qinglong runs 1-3 requests per cron cycle, 2h apart) will never hit this.

### loadCodeAssist Raw Response

```json
{
  "currentTier": {
    "id": "standard-tier",
    "name": "Gemini Code Assist",
    "description": "Unlimited coding assistant with the most powerful Gemini models"
  },
  "paidTier": {
    "id": "g1-pro-tier",
    "name": "Gemini Code Assist in Google One AI Pro",
    "description": "Google One AI Pro tier for Gemini Code Assist"
  },
  "cloudaicompanionProject": "rosy-aloe-17r50"
}
```

The `paidTier` field shows the available upgrade path but indicates the account hasn't switched to it.

## Profile Config Drift (Related Finding)

During this investigation, discovered that `profiles/qinglong/config.yaml` had been silently changed from:
- `provider: google-gemini-cli, model: gemini-3.1-pro-preview`
to:
- `provider: zai, model: glm-5.1`

Cause unknown. Since `profiles/` is in `.gitignore`, there's no git history to trace when/why it changed. Fixed by patching back to Gemini config.

**Recommendation:** Periodically verify profile configs match expected values, especially after batch operations or migrations.
