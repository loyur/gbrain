# Text Pipeline Filter Patterns

> Common pitfalls and patterns when implementing content filters in Python text-processing pipelines. Added 2026-07-04 after fixing `daily_info_compile.py` `_filter_forbidden_lines` bug.

## Filter Ordering Pitfall

### Problem

When implementing a markdown content filter that both "keeps structural lines" and "filters forbidden content," the structural keeper MUST NOT run before the forbidden check — otherwise forbidden section headings (which ARE structural) bypass the filter entirely.

### ❌ Wrong (headings bypass filter)

```python
for line in lines:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        kept.append(line)          # ← "## 板块归类" IS a heading → kept here, never checked!
        continue
    if not any(stripped.startswith(p) for p in FORBIDDEN_PREFIXES):
        kept.append(line)
```

### ✅ Correct (forbidden check first)

```python
for line in lines:
    stripped = line.strip()
    if not stripped:
        kept.append(line)
        continue
    if any(stripped.startswith(p) for p in FORBIDDEN_PREFIXES):
        continue                    # ← "## 板块归类" matches → filtered before heading keeper
    kept.append(line)
```

### Root cause

The structural rule `stripped.startswith("#")` is a superset of the forbidden headings (`"## 板块归类"`, `"## 风险提示"` etc.). When the structural rule runs first, it vacuums up every heading line before the forbidden rule ever sees them. A line can satisfy both rules; the evaluation order determines which wins.

### Detection

- Unit test that creates content with ONLY forbidden sections and checks the result is `None` (all filtered). If the heading is kept while only its content lines are removed, you have this bug.
- Also manifests when content under a forbidden heading accidentally passes through because the heading line (which is the section marker) is kept but the content under it is not filtered.

## Hardcoded Prompt Migration

When moving a hardcoded Python `"""..."""` string to an external file:

```python
# ❌ strip() removes too much (trailing space, intentional leading tabs)
return file.read_text(encoding="utf-8").strip()

# ✅ rstrip("\n") only removes the terminal newline, matching """...""" behavior
return file.read_text(encoding="utf-8").rstrip("\n")
```

### Why

Python `"""..."""` strings preserve internal whitespace. The trailing `\n` before the closing `"""` is an artifact of source formatting, not an intentional part of the string. `strip()` also removes leading/trailing whitespace the string intentionally contains. `rstrip("\n")` removes only the trailing newline(s).

## Pre-Write Audit Hook Pattern

When inserting an LLM-based quality audit between content assembly and file write:

```python
# 1. Assemble
content = frontmatter + "\n" + body

# 2. Pre-write audit (degradable)
if not dry_run:
    try:
        audit = run_audit(date, content)
        if not audit.get("ok") or not audit.get("pass"):
            if audit.get("severity") == "blocking":
                print("[PIPELINE] AUDIT BLOCKED", file=sys.stderr)
                return 1  # ← don't write
            else:
                print(f"[PIPELINE] AUDIT WARNING (severity={severity})", file=sys.stderr)
    except Exception as e:
        # LLM audit is optional — never block on audit infrastructure failure
        print(f"[PIPELINE] AUDIT ERROR: {e} — continuing (degraded)", file=sys.stderr)

# 3. Write
write_file(path, content)
```

### Design rules

| Condition | Action |
|-----------|--------|
| Audit passes (`pass: true`) | Write normally |
| Audit fails with `severity=blocking` | Return 1, don't write |
| Audit fails with `severity=warning` | Log warning, write anyway |
| Audit throws `Exception` | Log error, write anyway (LLM audit is optional) |
| `dry_run=True` | Skip audit entirely |
