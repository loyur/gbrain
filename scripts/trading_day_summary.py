#!/usr/bin/env python3
"""Extract trading-related events from Hermes session logs into daily notes.

Usage:
  python3 scripts/trading_day_summary.py
  python3 scripts/trading_day_summary.py --date 2026-05-06
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
SESSION_ROOT = Path.home() / ".hermes" / "agents"
OUTPUT_DIR = WORKSPACE_ROOT / "memory" / "trading-days"
LOCAL_TZ = ZoneInfo("Asia/Shanghai")
TRADING_KEYWORDS = ("持仓", "买入", "卖出", "盈亏", "止损", "止盈", "仓位", "carry")
SECTION_RULES = {
    "异常事件": ("异常", "故障", "错误", "失败", "超时", "数据问题", "报错"),
    "临时规则": ("临时规则", "本周有效", "今日规则", "当日规则", "规则"),
    "待晋级": ("经验", "复盘", "晋级", "长期", "保留", "教训"),
}


@dataclass(frozen=True)
class Event:
    timestamp: str
    agent: str
    source: Path
    section: str
    text: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a trading-day note from Hermes session JSONL logs.")
    parser.add_argument("--date", help="Target local date, YYYY-MM-DD. Defaults to today in Asia/Shanghai.")
    parser.add_argument("--session-root", type=Path, default=SESSION_ROOT, help="Hermes agents root. Default: ~/.hermes/agents")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help="Output directory. Default: memory/trading-days")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing daily note.")
    return parser.parse_args()


def target_date(raw: str | None) -> date:
    if not raw:
        return datetime.now(LOCAL_TZ).date()
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError as exc:
        raise SystemExit(f"invalid --date {raw!r}; expected YYYY-MM-DD") from exc


def is_weekday(day: date) -> bool:
    return day.weekday() < 5


def parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LOCAL_TZ)
    return dt.astimezone(LOCAL_TZ)


def line_matches_date(path: Path, day: date) -> bool:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            for _ in range(5):
                line = fh.readline()
                if not line:
                    break
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                dt = parse_timestamp(obj.get("timestamp") or obj.get("ts"))
                if dt:
                    return dt.date() == day
    except OSError:
        return False
    return False


def session_files(session_root: Path, day: date) -> Iterable[Path]:
    if not session_root.exists():
        return []
    files = sorted(session_root.glob("*/sessions/*.jsonl"))
    return [p for p in files if not p.name.endswith(".trajectory.jsonl") and line_matches_date(p, day)]


def compact_text(value: Any, *, limit: int = 800) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    elif isinstance(value, (int, float, bool)):
        text = str(value)
    else:
        try:
            text = json.dumps(value, ensure_ascii=False)
        except TypeError:
            text = str(value)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def extract_content(obj: dict[str, Any]) -> list[str]:
    message = obj.get("message")
    chunks: list[str] = []
    if isinstance(message, dict):
        role = message.get("role") or obj.get("type") or "message"
        content = message.get("content")
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                kind = item.get("type")
                if kind == "text":
                    chunks.append(f"{role}: {compact_text(item.get('text'))}")
                elif kind == "toolCall":
                    chunks.append(f"toolCall {item.get('name')}: {compact_text(item.get('arguments'), limit=500)}")
        elif isinstance(content, str):
            chunks.append(f"{role}: {compact_text(content)}")
    elif isinstance(message, str):
        chunks.append(compact_text(message))

    if obj.get("type") in {"user", "assistant", "toolResult"} and not chunks:
        chunks.append(compact_text(obj))
    return [c for c in chunks if any(k in c for k in TRADING_KEYWORDS)]


def classify(text: str) -> str:
    for section, keywords in SECTION_RULES.items():
        if any(keyword in text for keyword in keywords):
            return section
    return "盘中决策"


def agent_from_path(path: Path) -> str:
    parts = path.parts
    try:
        idx = parts.index("agents")
        return parts[idx + 1]
    except (ValueError, IndexError):
        return "unknown"


def collect_events(files: Iterable[Path], day: date) -> list[Event]:
    events: list[Event] = []
    for path in files:
        agent = agent_from_path(path)
        try:
            fh = path.open("r", encoding="utf-8", errors="ignore")
        except OSError:
            continue
        with fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                dt = parse_timestamp(obj.get("timestamp") or obj.get("ts"))
                if not dt or dt.date() != day:
                    continue
                for text in extract_content(obj):
                    events.append(Event(dt.strftime("%H:%M:%S"), agent, path, classify(text), text))
    return events


def render_note(day: date, events: list[Event]) -> str:
    sections = {"盘中决策": [], "临时规则": [], "异常事件": [], "待晋级": []}
    for event in events:
        source = event.source.name
        sections[event.section].append(f"- {event.timestamp} [{event.agent}] {event.text} _(source: {source})_")

    lines = [f"# 交易日笔记 {day.isoformat()}", ""]
    for section in ("盘中决策", "临时规则", "异常事件", "待晋级"):
        lines.extend([f"## {section}"])
        if sections[section]:
            lines.extend(sections[section])
        else:
            if section == "盘中决策":
                lines.append("> 当日盘中产生的交易决策及理由")
            elif section == "临时规则":
                lines.append("> 当日生效的临时规则（本周有效）")
            elif section == "异常事件":
                lines.append("> 盘中异常、系统故障、数据问题等")
            else:
                lines.append("> 值得长期保留的经验，待周末审核晋级到 L2")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    args = parse_args()
    day = target_date(args.date)
    if not is_weekday(day):
        print(f"[SKIP] {day.isoformat()} is not a weekday/trading day candidate")
        return 0

    files = list(session_files(args.session_root.expanduser(), day))
    events = collect_events(files, day)
    if not events:
        print(f"[SKIP] no trading-related events found for {day.isoformat()} in {len(files)} session files")
        return 0

    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{day.isoformat()}.md"
    if output.exists() and not args.force:
        print(f"[SKIP] output exists: {output}; use --force to overwrite")
        return 0

    output.write_text(render_note(day, events), encoding="utf-8")
    print(f"[OK] wrote {output} events={len(events)} files={len(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
