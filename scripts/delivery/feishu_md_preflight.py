#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
feishu_md_preflight.py — Feishu markdown content preflight validator

Reads markdown content from stdin or a file path argument, validates it against
common Feishu API field-validation constraints, reports issues, and optionally
auto-fixes them.

Usage:
    cat report.md | python3 feishu_md_preflight.py
    python3 feishu_md_preflight.py < report.md
    python3 feishu_md_preflight.py /path/to/file.md

Exit codes:
    0  — content is Feishu-safe (or auto-fixed)
    1  — content has fixable issues (auto-fixed)
    2  — content has unfixable issues (rejected)

Environment:
    FEISHU_MD_PREFLIGHT_STRICT=1   — treat all issues as fatal (exit 2)
    FEISHU_MD_PREFLIGHT_QUIET=1    — only output fixed content, no stderr
"""

import os
import sys
import re


# ── Feishu constraints ──────────────────────────────────────────────
MAX_LINE_LEN = 2000          # Feishu markdown line length limit (conservative)
MAX_TOTAL_CHARS = 28000      # Feishu message size limit (HERMES_SUMMARY_MAX_CHARS)
ILLEGAL_PATTERNS = [
    (r'\x00', 'null-byte', 'Null byte in content — breaks JSON serialization'),
    (r'[\x01-\x08\x0b\x0c\x0e-\x1f]', 'control-char',
     'Control character (not \\t\\r\\n) in content — may break Feishu parser'),
    (r'\ufffe|\uffff', 'bom-nonchar', 'BOM or non-character in content'),
    (r'\u202a|\u202b|\u202c|\u202d|\u202e|\u2066|\u2067|\u2068|\u2069',
     'bidi-override', 'Unicode bidi override character — rejected by Feishu'),
]


def validate(content: str) -> dict:
    """Run all checks on markdown content.

    Returns dict with keys:
      - issues: list of (severity, code, message)
      - fixes_applied: list of fix descriptions
      - fixed_content: the (possibly modified) content
    """
    issues = []
    fixes = []
    fixed = content

    # 0. Empty/whitespace-only content
    if not fixed or not fixed.strip():
        issues.append(('error', 'empty-content', 'Content is empty or whitespace-only'))
        return {'issues': issues, 'fixes_applied': fixes, 'fixed_content': fixed}

    # 1. Total length check
    if len(fixed) > MAX_TOTAL_CHARS:
        issues.append(('error', 'too-long',
                       f'Content length {len(fixed)} > {MAX_TOTAL_CHARS} chars'))

    # 2. Line length check
    long_lines = []
    for i, line in enumerate(fixed.splitlines(), 1):
        if len(line) > MAX_LINE_LEN:
            long_lines.append((i, len(line)))
    if long_lines:
        sample = ', '.join(f'L{n}={l}chars' for n, l in long_lines[:5])
        if len(long_lines) > 5:
            sample += f' ... (+{len(long_lines) - 5} more)'
        issues.append(('warn', 'long-line',
                       f'{len(long_lines)} line(s) exceed {MAX_LINE_LEN} chars: {sample}'))

    # 3. Illegal patterns (fixable)
    for pat, code, msg in ILLEGAL_PATTERNS:
        matches = list(re.finditer(pat, fixed))
        if matches:
            if code == 'null-byte':
                old_len = len(fixed)
                fixed = fixed.replace('\x00', '')
                fixes.append(f'Removed {len(matches)} null byte(s) ({old_len - len(fixed)} chars removed)')
            elif code == 'control-char':
                count = 0
                for m in matches:
                    fixed = fixed.replace(m.group(), '')
                    count += 1
                fixes.append(f'Removed {count} control character(s)')
            elif code == 'bom-nonchar':
                count = 0
                for m in matches:
                    fixed = fixed.replace(m.group(), '')
                    count += 1
                fixes.append(f'Removed {count} BOM/non-character(s)')
            elif code == 'bidi-override':
                count = 0
                for m in matches:
                    fixed = fixed.replace(m.group(), '')
                    count += 1
                fixes.append(f'Removed {count} bidi override character(s)')
            issues.append(('warn' if not os.environ.get('FEISHU_MD_PREFLIGHT_STRICT') else 'error',
                           code, msg))

    # 4. Unbalanced bold/italic markers
    # Count ** and __ pairs — odd count suggests unclosed marker
    bold_stars = len(re.findall(r'(?<!\*)\*\*(?!\*)', fixed))
    bold_under = len(re.findall(r'(?<!_)__(?!_)', fixed))
    if bold_stars % 2 != 0:
        issues.append(('warn', 'unbalanced-bold-star',
                       f'Unbalanced ** markers: odd count ({bold_stars})'))
    if bold_under % 2 != 0:
        issues.append(('warn', 'unbalanced-bold-underscore',
                       f'Unbalanced __ markers: odd count ({bold_under})'))

    # 5. Trailing whitespace on lines (cosmetic but can cause Feishu whitespace bugs)
    trailing = sum(1 for line in fixed.splitlines() if line.rstrip() != line)
    if trailing > 0:
        fixed = '\n'.join(line.rstrip() for line in fixed.splitlines())
        if fixed != content:
            fixes.append(f'Trimmed trailing whitespace from {trailing} line(s)')

    # 6. Ensure trailing newline (Feishu may behave unexpectedly without it)
    if not fixed.endswith('\n'):
        fixed += '\n'
        fixes.append('Added trailing newline')

    return {'issues': issues, 'fixes_applied': fixes, 'fixed_content': fixed}


def main():
    # Read content
    content = ''
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        with open(sys.argv[1], 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
    else:
        content = sys.stdin.read()

    result = validate(content)
    quiet = os.environ.get('FEISHU_MD_PREFLIGHT_QUIET')

    # Report issues
    has_error = any(s == 'error' for s, c, m in result['issues'])
    has_warn = any(s == 'warn' for s, c, m in result['issues'])

    if result['issues'] and not quiet:
        print(f'[feishu-md-preflight] {len(result["issues"])} issue(s):',
              file=sys.stderr)
        for sev, code, msg in result['issues']:
            icon = '❌' if sev == 'error' else '⚠️'
            print(f'  {icon} [{code}] {msg}', file=sys.stderr)

    if result['fixes_applied'] and not quiet:
        print(f'[feishu-md-preflight] {len(result["fixes_applied"])} fix(es) applied:',
              file=sys.stderr)
        for f in result['fixes_applied']:
            print(f'  ✅ {f}', file=sys.stderr)

    # Output fixed content
    sys.stdout.write(result['fixed_content'])
    sys.stdout.flush()

    # Determine exit code
    if has_error:
        return 2
    elif has_warn:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
