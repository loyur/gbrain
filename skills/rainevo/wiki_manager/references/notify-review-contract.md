# `notify-review` JSON Contract Reference

> **Load this** before writing or fixing any cron script, wrapper, or notification consumer that reads `python -m skills.rainevo.wiki_manager notify-review` output. The producer has emitted **stable fields** (`path`, `stale_days`, `updated`) since at least 2026-06; any consumer reading fields that aren't in this contract will silently render `?` (the default fallback in most consumers) and the cron output will look "successful but empty" — which is exactly what happened 2026-06-16 → 2026-06-18 with `scripts/wiki_review_notify.sh`.

## CLI invocation

```bash
python -m skills.rainevo.wiki_manager notify-review \
    --days <N> \
    --limit <M>
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--days` | 14 | Threshold — pages with `stale_days >= days` are flagged |
| `--limit` | 20 | Per-domain cap on `top_stale` array length |

Exit code: `0` on success, non-zero on failure. Output is a single JSON document on stdout (stderr may carry warnings; check both).

## Top-level shape

```json
{
  "date": "YYYYMMDD",
  "days_threshold": <int>,
  "total_stale": <int>,
  "top_stale": [ ... ],         // flat, de-duped list across all domains
  "domains": {
    "<domain_name>": {
      "domain": "<domain_name>",
      "date": "YYYYMMDD",
      "days_threshold": <int>,
      "total_stale": <int>,
      "top_stale": [ ... ]      // per-domain list
    },
    ...
  }
}
```

**`domains` is the canonical key for per-domain rendering.** `top_stale` at the root is a convenience view (deduped across domains) — consumers should prefer `d["domains"][name]["top_stale"]` if grouping by domain matters.

## Item shape (canonical — what consumers must read)

```json
{
  "domain": "finance",                                    // string, present in root top_stale; absent in domains.<name>.top_stale
  "path": "compiled/每日信息汇总/2026-05-15.md",          // ✅ RELATIVE path from vault root, INCLUDES .md suffix
  "updated": "2026-06-01 11:12",                          // last-modified timestamp, ISO-like, local TZ
  "stale_days": 17                                        // integer days since last review
}
```

### Fields — definitive table

| Field | Type | Where | Always present? | Consumer must read |
|-------|------|-------|-----------------|-------------------|
| `path` | string | both | ✅ | **Yes — derive title from this** |
| `stale_days` | int | both | ✅ | **Yes — this is the "days since review" value** |
| `updated` | string | both | ✅ | Optional — for display only |
| `domain` | string | root `top_stale` only | only there | Optional — already known when iterating `domains` |

### Fields that DO NOT EXIST (consumer trap)

| Field | Why it's tempting | Why it's wrong |
|-------|-------------------|----------------|
| `title` | Human-readable name | Never emitted — derive from `path` |
| `days_since_review` | Verbose name | Never emitted — use `stale_days` |
| `name` / `filename` | Filename guess | Never emitted — derive from `path` |

Any consumer reading these non-existent fields will silently get `?` (or `None` depending on `.get()` default). The command **does not warn** when fields are missing — it just emits the canonical shape.

## Deriving a title from `path`

`path` is relative to the vault root and includes the `.md` suffix. Use `os.path.splitext(os.path.basename(path))[0]` (or `Path(path).stem`) to strip both:

```python
from pathlib import Path
title = Path(item["path"]).stem        # "compiled/每日信息汇总/2026-05-15.md" → "2026-05-15"
```

For Hong Kong / US stocks the stem keeps the exchange suffix as part of the natural name:
```
"compiled/个股分析/港股/04335.HK-英特尔-T.md" → "04335.HK-英特尔-T"
"compiled/宏观研究/市场资讯-盘前2026-05-27.md" → "市场资讯-盘前2026-05-27"
```

This is the intended UX — the stem IS the human-readable title.

## Robust consumer template (Python, defensive)

```python
import json
import os
import sys

try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)  # silent = no notification

# Silent exit on zero stale pages (cron convention)
if d.get("total_stale", 0) == 0:
    sys.exit(0)

days = d.get("days_threshold", 14)
total = d.get("total_stale", 0)
print(f"📋 Wiki 待审提醒（>{days}天未审）共 {total} 篇")
print()

for domain_name, dom in d.get("domains", {}).items():
    stale = dom.get("top_stale", [])
    if not stale:
        continue
    print(f"【{domain_name}】")
    for item in stale[:10]:
        # Title — derive from path (NEVER read item["title"])
        path = item.get("path")
        title = os.path.splitext(os.path.basename(path))[0] if path else "?"

        # Days — read stale_days (NEVER read item["days_since_review"])
        sd = item.get("stale_days")
        days_old = sd if isinstance(sd, (int, float)) else "?"

        print(f"  • {title}（{days_old} 天未审）")
    print()
```

**Defensive properties**:
- `path` missing/None → title falls back to `?`
- `stale_days` missing/None/str → days_old falls back to `?`
- `total_stale == 0` → silent exit (no Feishu push, matches cron invariant)

## Real sample (verified 2026-06-19)

```bash
cd ~/.hermes && python -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20
```

```json
{
  "date": "20260619",
  "days_threshold": 14,
  "total_stale": 5,
  "top_stale": [
    {"domain": "finance", "path": "compiled/每日信息汇总/2026-05-15.md", "updated": "2026-06-01 11:12", "stale_days": 17},
    {"domain": "finance", "path": "compiled/每日信息汇总/2026-05-17.md", "updated": "2026-06-01 11:12", "stale_days": 17},
    {"domain": "finance", "path": "compiled/每日信息汇总/2026-05-20.md", "updated": "2026-06-01 20:56", "stale_days": 17},
    {"domain": "finance", "path": "compiled/个股分析/港股/04335.HK-英特尔-T.md", "updated": "2026-06-04 22:03", "stale_days": 14},
    {"domain": "finance", "path": "compiled/宏观研究/市场资讯-盘前2026-05-27.md", "updated": "2026-06-04 15:29", "stale_days": 14}
  ],
  "domains": {
    "ai": {"domain": "ai", "date": "20260619", "days_threshold": 14, "total_stale": 0, "top_stale": []},
    "finance": {"domain": "finance", "date": "20260619", "days_threshold": 14, "total_stale": 5,
      "top_stale": [
        {"path": "compiled/每日信息汇总/2026-05-15.md", "updated": "2026-06-01 11:12", "stale_days": 17},
        ...
      ]}
  }
}
```

## Bug history — 2026-06-16 → 2026-06-18 silent `?`

**Symptom**: `~/.hermes/cron/output/<job_id>/2026-06-{16,17,18}_22-30-*.md` rendered
```
📋 Wiki 待审提醒（>14天未审）共 5 篇

【finance】
  • ?（? 天未审）
  • ?（? 天未审）
  • ?（? 天未审）
  • ?（? 天未审）
  • ?（? 天未审）
```

**Root cause** (script `scripts/wiki_review_notify.sh:45-46`, pre-fix):
```python
title = item.get('title', '?')             # ❌ "title" never emitted
days_old = item.get('days_since_review', '?')  # ❌ "days_since_review" never emitted
```

Both `item.get(...)` calls returned the default `?` because the producer never emits these fields. The script's outer `total_stale == 5` check passed, so the cron fired — but every line was `?（? 天未审）` for 3 consecutive days before anyone noticed.

**Why it wasn't caught earlier**: the consumer read fields that don't exist, fell back to `?`, and the output looked syntactically correct. No exception, no exit code, no stderr — just garbage output delivered to Feishu.

**Fix** (commit `e479a9c0`, 2026-06-19): replaced the two field reads with the defensive template above.

## Verification recipe (after any consumer change)

```bash
# 1. Fresh verification — must show real titles, never `?（? 天未审）`
cd ~/.hermes && bash ./scripts/wiki_review_notify.sh
# Expected: lines like "  • 2026-05-15（17 天未审）"

# 2. Edge cases (feed each mock JSON to consumer's formatter heredoc):
echo '{"total_stale":0,"days_threshold":14,"domains":{}}' | <consumer-formatter>
# Expected: only the "共 0 篇" header, no items, exit 0

echo '{"total_stale":1,"days_threshold":14,"domains":{"x":{"top_stale":[{"stale_days":5}]}}}' | <consumer-formatter>
# Expected: "  • ?（5 天未审）" — path missing edge case

echo '{"total_stale":1,"days_threshold":14,"domains":{"x":{"top_stale":[{"path":"a/foo.md","stale_days":null}]}}}' | <consumer-formatter>
# Expected: "  • foo（? 天未审）" — null stale_days edge case
```

## Related

- `wiki_manager/SKILL.md` — parent skill; see the contract drift pitfall for the bug pattern
- `hermes-cron-ops` — broader cron maintenance context; `total_stale == 0` silent-exit follows the project-wide invariant "no_agent rc==0 → silent"