#!/usr/bin/env python3
"""Build a compact Zhangjuzheng candidate package from large session archives.

The output is meant to be sent to the 27B Zhangjuzheng model instead of feeding
full archive JSONL files into oMLX.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SESSION_ROOT = Path("/Users/loyuruan/.hermes/agents/zhangjuzheng/sessions")
DEFAULT_OUTPUT_DIR = WORKSPACE_ROOT / "reports" / "model_tuning"

SKIP_SUFFIXES = (
    ".trajectory.jsonl",
    ".trajectory-path.json",
    ".lock",
)
SKIP_PARTS = (
    ".checkpoint.",
    ".usage-cost-cache",
    ".bak-",
)
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{12,}", re.IGNORECASE),
    re.compile(r"(?i)(api[_-]?key|secret|token|authorization)\s*[:=]\s*['\"]?[^'\"\s,}]{8,}"),
]

KEYWORDS = {
    "wiki": ["wiki", "raw", "compiled", "index", "gbrain", "知识库", "归档", "编译", "索引"],
    "runtime": ["omlx", "4bit", "27b", "qwen3.6", "context", "prefill", "fallback", "主模型", "冷启动"],
    "quality": ["结论", "已验证", "待核实", "冲突", "来源", "证据", "verdict", "gate", "failed", "pass"],
    "routing": ["张居正", "zhangjuzheng", "route", "provider", "tools", "minimal", "fallbackUsed"],
}
BOOST_TERMS = [
    "已验证",
    "结论",
    "路径",
    "fallback",
    "主模型",
    "4bit",
    "v4d",
    "omlx",
    "编译",
    "索引",
    "健康",
    "待核实",
    "冲突",
    "context",
    "prefill",
]


@dataclass(frozen=True)
class Snippet:
    score: int
    topic: str
    source: str
    role: str
    text: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path, default=DEFAULT_SESSION_ROOT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--date", default=datetime.now().strftime("%Y%m%d"))
    parser.add_argument("--max-files", type=int, default=200)
    parser.add_argument("--max-snippets", type=int, default=80)
    parser.add_argument("--max-snippet-chars", type=int, default=1200)
    parser.add_argument("--max-output-chars", type=int, default=12000)
    parser.add_argument("--min-score", type=int, default=2)
    return parser.parse_args()


def should_read(path: Path) -> bool:
    name = path.name
    if path.suffix not in {".jsonl", ".json"}:
        return False
    if any(name.endswith(suffix) for suffix in SKIP_SUFFIXES):
        return False
    return not any(part in name for part in SKIP_PARTS)


def iter_files(root: Path, max_files: int) -> list[Path]:
    if root.is_file():
        return [root] if should_read(root) else []
    files = [path for path in root.rglob("*") if path.is_file() and should_read(path)]
    files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return files[:max_files]


def redact(text: str) -> str:
    redacted = text
    for pattern in SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED_SECRET]", redacted)
    return redacted


def flatten_content(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    if isinstance(value, dict):
        for key in ("text", "content", "message", "output"):
            if key in value:
                text = flatten_content(value[key])
                if text:
                    return text
    return ""


def extract_role_and_text(record: dict[str, Any]) -> tuple[str, str]:
    role = str(record.get("role") or record.get("speaker") or "")
    text = flatten_content(record.get("content") or record.get("message") or record.get("text"))
    if not text and isinstance(record.get("payload"), dict):
        payload = record["payload"]
        role = role or str(payload.get("role") or "")
        text = flatten_content(payload.get("content") or payload.get("message") or payload.get("text"))
    if not text and isinstance(record.get("data"), dict):
        data = record["data"]
        role = role or str(data.get("role") or "")
        text = flatten_content(data.get("content") or data.get("message") or data.get("text"))
    return role.lower() or "unknown", text


def classify_and_score(text: str) -> tuple[str, int]:
    lowered = text.lower()
    topic_scores: Counter[str] = Counter()
    for topic, terms in KEYWORDS.items():
        for term in terms:
            if term.lower() in lowered:
                topic_scores[topic] += 1
    score = sum(topic_scores.values())
    for term in BOOST_TERMS:
        if term.lower() in lowered:
            score += 2
    if re.search(r"/Users/loyuruan|/Volumes//Users/loyuruan/.hermes|reports/model_tuning", text):
        score += 2
    topic = topic_scores.most_common(1)[0][0] if topic_scores else "misc"
    return topic, score


def split_snippets(text: str, max_chars: int) -> list[str]:
    clean = redact(re.sub(r"\n{3,}", "\n\n", text.strip()))
    if not clean:
        return []
    blocks = [block.strip() for block in re.split(r"\n\s*\n", clean) if block.strip()]
    snippets: list[str] = []
    for block in blocks:
        if len(block) <= max_chars:
            snippets.append(block)
            continue
        for i in range(0, len(block), max_chars):
            snippets.append(block[i : i + max_chars].strip())
    return snippets


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    return rows


def collect_snippets(files: list[Path], max_snippet_chars: int, min_score: int) -> list[Snippet]:
    snippets: list[Snippet] = []
    seen: set[str] = set()
    for path in files:
        for record in read_jsonl(path):
            role, text = extract_role_and_text(record)
            if role in {"tool", "tool_result", "toolresult"}:
                continue
            for part in split_snippets(text, max_snippet_chars):
                topic, score = classify_and_score(part)
                if score < min_score:
                    continue
                digest = hashlib.sha1(part.encode("utf-8")).hexdigest()[:16]
                if digest in seen:
                    continue
                seen.add(digest)
                snippets.append(Snippet(score=score, topic=topic, source=path.name, role=role, text=part))
    snippets.sort(key=lambda item: (item.score, item.topic), reverse=True)
    return snippets


def render_markdown(snippets: list[Snippet], files: list[Path], args: argparse.Namespace) -> str:
    topics = Counter(item.topic for item in snippets)
    lines = [
        f"# Zhangjuzheng Archive Candidate Package {args.date}",
        "",
        "用途：把大型 session/archive 先压缩成候选事实包，再交给 27B 张居正做最终 Wiki/raw 提炼；不要把完整 JSONL 直接塞进模型。",
        "",
        "## Stats",
        "",
        f"- archive_dir: `{args.archive_dir}`",
        f"- files_scanned: {len(files)}",
        f"- snippets_selected: {len(snippets)}",
        f"- topic_counts: {dict(topics)}",
        f"- max_output_chars: {args.max_output_chars}",
        "",
        "## Final Prompt",
        "",
        "请只基于下面候选事实提炼可进入 Wiki raw/知识库的信息。保留路径、日期、模型、路由、验证证据；不确定内容放入“待核实”；不要补写候选包没有提供的事实。",
        "",
        "## Candidate Facts",
        "",
    ]
    used_chars = sum(len(line) + 1 for line in lines)
    for index, item in enumerate(snippets, 1):
        block = (
            f"### {index}. {item.topic} score={item.score}\n\n"
            f"- source: `{item.source}`\n"
            f"- role: `{item.role}`\n\n"
            f"{item.text}\n\n"
        )
        if used_chars + len(block) > args.max_output_chars:
            break
        lines.append(block.rstrip())
        lines.append("")
        used_chars += len(block)
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    args = parse_args()
    files = iter_files(args.archive_dir.expanduser(), args.max_files)
    snippets = collect_snippets(files, args.max_snippet_chars, args.min_score)[: args.max_snippets]
    output_dir = args.output_dir.expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{args.date}_zhangjuzheng_archive_candidate_package.md"
    output_path.write_text(render_markdown(snippets, files, args), encoding="utf-8")
    summary = {
        "output_path": str(output_path),
        "files_scanned": len(files),
        "selected_snippets": len(snippets),
        "topics": dict(Counter(item.topic for item in snippets)),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
