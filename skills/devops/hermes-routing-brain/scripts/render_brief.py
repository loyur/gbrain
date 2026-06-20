#!/usr/bin/env python3
"""Render a 9-field structured dispatch brief from YAML to markdown.

大象派工时填 9 字段 YAML → 本脚本渲染成 markdown brief → 写 /tmp/<profile>_<target>_brief.md → 派工。
避免每次手工拼 ~500 字符重复内容；O2 决策树跑通后字段可由决策树步骤直接填充。

Usage
-----

    # 从 YAML 渲染到文件
    python3 render_brief.py --yaml brief_input.yaml --output /tmp/qinglong_fix_brief.md

    # 从 YAML 渲染到 stdout
    python3 render_brief.py --yaml brief_input.yaml --stdout

    # 从 stdin 读 YAML（管道）
    cat brief_input.yaml | python3 render_brief.py --yaml - --stdout

    # 从 stdin 读 YAML → 渲染 → 写文件（--output 指定路径）
    cat brief_input.yaml | python3 render_brief.py --yaml - --output /tmp/brief.md

9 字段（必填）：scope, risk_tier, allowed_files, forbidden_files, implementation,
verification, source_gate, no_commit_reason, final_output
可选字段：required_context, title

依赖：pyyaml (pip install pyyaml)

Exit codes: 0=success, 1=missing field, 2=IO/yaml error
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.stderr.write(
        "pyyaml not installed. Run: pip install pyyaml\n"
    )
    sys.exit(2)


# --- Field order: defines output structure. required must all be present. ---
REQUIRED_FIELDS = [
    "scope",
    "risk_tier",
    "allowed_files",
    "forbidden_files",
    "implementation",
    "verification",
    "source_gate",
    "no_commit_reason",
    "final_output",
]

OPTIONAL_FIELDS = [
    "title",
    "required_context",
]

# Render order (controls output layout)
RENDER_ORDER = [
    "title",
    "scope",
    "required_context",
    "risk_tier",
    "allowed_files",
    "forbidden_files",
    "implementation",
    "verification",
    "source_gate",
    "no_commit_reason",
    "final_output",
]


def _format_item(item) -> str:
    """Format a single list item into a string, handling dicts gracefully."""
    if isinstance(item, dict):
        # YAML parses "- commit message: foo" as {"commit message": "foo"}
        # Render back as "key: value" pairs
        parts = [f"{k}: {v}" for k, v in item.items()]
        return "; ".join(parts)
    return str(item)


def render_field(name: str, value):
    """Render a single field value into (header_line, body_lines).

    Returns a tuple of (header_line, body_lines):
    - header_line: the "field:" or "field: value" prefix line
    - body_lines: continuation lines (empty for simple scalars)

    - scalar str (single line) → ("field: value", [])
    - multi-line str → ("field:", [line1, line2, ...])
    - lists → ("field:", ["  - item", ...]) or numbered for implementation
    - other scalars → ("field: value", [])
    """
    if value is None:
        return f"{name}:", ["(empty)"]

    if isinstance(value, list):
        body: list[str] = []
        if name == "implementation":
            for i, item in enumerate(value, 1):
                body.append(f"{i}. {_format_item(item)}")
        else:
            for item in value:
                body.append(f"  - {_format_item(item)}")
        return f"{name}:", body

    if isinstance(value, str):
        stripped = value.rstrip("\n")
        if "\n" in stripped:
            # Multi-line string → block format
            return f"{name}:", stripped.split("\n")
        # Single-line scalar → same line
        return f"{name}: {stripped}", []

    # bool, int, float → stringify on same line
    return f"{name}: {value}", []


def render_brief(data: dict) -> str:
    """Render the 9-field dict into a markdown brief string."""
    # --- Validate required fields ---
    missing = [f for f in REQUIRED_FIELDS if f not in data or data[f] is None]
    if missing:
        sys.stderr.write(
            f"ERROR: missing required field(s): {', '.join(missing)}\n"
            f"Required: {', '.join(REQUIRED_FIELDS)}\n"
        )
        sys.exit(1)

    sections: list[str] = []

    # Title (optional) — if present, use as markdown header
    title = data.get("title")
    if title:
        sections.append(f"## 任务：{title}\n")

    for field in RENDER_ORDER:
        if field == "title":
            continue  # already handled above
        if field not in data:
            continue
        value = data[field]

        # Skip None/empty optional fields
        if field in OPTIONAL_FIELDS and not value:
            continue

        # Build section: header_line may be "field: value" (scalar) or
        # "field:" (list/multiline), body_lines holds the continuation
        header_line, body_lines = render_field(field, value)
        lines = [header_line]
        lines.extend(body_lines)
        sections.append("\n".join(lines))

    return "\n\n".join(sections) + "\n"


def load_yaml(source: str) -> dict:
    """Load YAML from file path or stdin (source='-')."""
    if source == "-":
        raw = sys.stdin.read()
    else:
        path = Path(source)
        if not path.is_file():
            sys.stderr.write(f"ERROR: file not found: {source}\n")
            sys.exit(2)
        raw = path.read_text(encoding="utf-8")

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        sys.stderr.write(f"ERROR: YAML parse failed: {exc}\n")
        sys.exit(2)

    if not isinstance(data, dict):
        sys.stderr.write(
            f"ERROR: top-level YAML must be a mapping (dict), got {type(data).__name__}\n"
        )
        sys.exit(2)

    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a 9-field structured dispatch brief from YAML to markdown.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Example:
  # YAML → markdown file
  %(prog)s --yaml brief.yaml --output /tmp/qinglong_brief.md

  # YAML → stdout
  %(prog)s --yaml brief.yaml --stdout

  # stdin → stdout
  cat brief.yaml | %(prog)s --yaml - --stdout
""",
    )
    parser.add_argument(
        "--yaml",
        required=True,
        help="YAML input file path, or '-' for stdin",
    )
    output_group = parser.add_mutually_exclusive_group(required=True)
    output_group.add_argument(
        "--output",
        help="Output file path (markdown brief written here)",
    )
    output_group.add_argument(
        "--stdout",
        action="store_true",
        help="Write rendered markdown to stdout instead of a file",
    )

    args = parser.parse_args(argv)

    data = load_yaml(args.yaml)
    rendered = render_brief(data)

    if args.stdout:
        sys.stdout.write(rendered)
    else:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        sys.stderr.write(f"OK: brief rendered to {out_path} ({len(rendered)} chars)\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
