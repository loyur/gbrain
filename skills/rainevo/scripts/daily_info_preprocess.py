#!/usr/bin/env python3
"""Build lossless incremental daily info packs for Xuanwu cron jobs."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
import unicodedata
import urllib.parse

import psycopg
from psycopg.rows import dict_row

def _find_workspace_root(start: Path) -> Path:
    """向上查找含 skills/rainevo + scripts 的 workspace root。"""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    return Path(__file__).resolve().parents[3]

WORKSPACE_ROOT = _find_workspace_root(Path(__file__).resolve())
HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402

DEFAULT_SOURCES = ("知识星球", "韭研公社")
OUTPUT_ROOT = WORKSPACE_ROOT / "state" / "daily_info"
WINDOWS = {
    "morning": ("00:00", "09:00"),
    "midday": ("00:00", "12:30"),
    "afternoon": ("12:30", "16:30"),
    "evening": ("16:30", "24:00"),
    "all": ("00:00", "24:00"),
}



# Control characters to strip (keep \n, \t)
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Number-placeholder pattern: '1??', '2??', '1？？', etc.
NUMBER_PLACEHOLDER_RE = re.compile(r"(?m)(^|\s)([1-9][0-9]?)\?{2,}(?=\S|$)")


def decode_percent_text(text: str) -> str:
    """Percent-decode text for title/content fields."""
    return urllib.parse.unquote(text, encoding="utf-8", errors="replace")


def normalize_emoji_placeholders(text: str) -> str:
    """Normalize number placeholders like '1??' / '2??' to '1.' / '2.'."""
    return NUMBER_PLACEHOLDER_RE.sub(r"\1\2. ", text)


def clean_rich_text(value) -> str:
    """Full cleaning pipeline for title/content: clean_text -> percent-decode -> NFKC -> strip control chars -> normalize placeholders."""
    text = clean_text(value)
    text = decode_percent_text(text)
    text = unicodedata.normalize("NFKC", text)
    text = CONTROL_CHARS_RE.sub("", text)
    text = normalize_emoji_placeholders(text)
    return text.strip()


def clean_text(value: Any) -> str:
    text = str(value or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_inline(value: Any) -> str:
    return re.sub(r"\s+", " ", clean_text(value)).strip()


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        raw_items = value
    else:
        text = str(value).strip()
        if not text:
            return []
        if text.startswith("{") and text.endswith("}"):
            text = text[1:-1]
        raw_items = re.split(r"[,，;；\s]+", text)
    items: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        item = clean_inline(raw).strip('"').strip("'")
        if item and item not in seen:
            seen.add(item)
            items.append(item)
    return items


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build lossless incremental daily info pack from news_data.")
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD, default today")
    parser.add_argument("--window", choices=sorted(WINDOWS), default="all")
    parser.add_argument("--start-time", help="Override window start, HH:MM or HH:MM:SS")
    parser.add_argument("--end-time", help="Override window end, HH:MM or HH:MM:SS")
    parser.add_argument("--output-root", default=str(OUTPUT_ROOT), help="Output root directory")
    parser.add_argument("--chunk-size", type=int, default=8, help="Maximum rows per lossless markdown/jsonl part")
    parser.add_argument("--chunk-max-bytes", type=int, default=45000, help="Soft max bytes per markdown part")
    parser.add_argument("--triage", action="store_true", help="Run LLM triage (glm-5-turbo via glm skill shim) for Xuanwu follow-up")
    parser.add_argument("--localmodel-triage", dest="triage", action="store_true", help=argparse.SUPPRESS)  # backward compat alias
    parser.add_argument("--triage-max-items", type=int, default=25, help="Maximum items included in triage input")
    parser.add_argument("--triage-max-tokens", type=int, default=2048, help="Max output tokens for triage")
    parser.add_argument("--triage-timeout-seconds", type=int, default=180, help="Timeout for triage subprocess")
    return parser.parse_args()


def resolve_date(raw: str | None) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date() if raw else datetime.now().date()


def parse_clock(raw: str) -> time:
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(raw, fmt).time()
        except ValueError:
            pass
    raise ValueError(f"invalid time: {raw}")


def resolve_window(target_date: date, window: str, start_raw: str | None, end_raw: str | None) -> tuple[datetime, datetime]:
    start_text, end_text = WINDOWS[window]
    start_clock = parse_clock(start_raw or start_text)
    start_dt = datetime.combine(target_date, start_clock)
    raw_end = end_raw or end_text
    if raw_end == "24:00":
        end_dt = datetime.combine(target_date + timedelta(days=1), time.min)
    else:
        end_dt = datetime.combine(target_date, parse_clock(raw_end))
    if end_dt <= start_dt:
        end_dt += timedelta(days=1)
    return start_dt, end_dt


def fetch_rows(start_dt: datetime, end_dt: datetime) -> list[dict[str, Any]]:
    sql = """
        SELECT id, source, title, content, stock_codes, stock_names, category, pub_date
        FROM public.news_data
        WHERE pub_date >= %s
          AND pub_date < %s
          AND source = ANY(%s)
        ORDER BY pub_date, id
    """
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (start_dt, end_dt, list(DEFAULT_SOURCES)))
            return [dict(row) for row in cur.fetchall()]


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    pub_date = row.get("pub_date")
    pub_text = pub_date.isoformat(sep=" ", timespec="seconds") if hasattr(pub_date, "isoformat") else clean_inline(pub_date)
    raw_title = row.get("title")
    raw_content = row.get("content")
    return {
        "id": row.get("id"),
        "time": pub_text,
        "source": clean_inline(row.get("source") or "未知来源"),
        "category": clean_inline(row.get("category") or "未分类"),
        "title": clean_inline(clean_rich_text(raw_title)),
        "stock_codes": normalize_list(row.get("stock_codes")),
        "stock_names": normalize_list(row.get("stock_names")),
        "content": clean_rich_text(raw_content or raw_title),
    }
def build_pack(rows: list[dict[str, Any]], target_date: date, window: str, start_dt: datetime, end_dt: datetime) -> dict[str, Any]:
    items = [normalize_row(row) for row in rows]
    source_counts = Counter(item["source"] for item in items)
    category_counts = Counter(item["category"] for item in items)
    stock_counts: Counter[str] = Counter()
    for item in items:
        for idx, code in enumerate(item["stock_codes"][:12]):
            name = item["stock_names"][idx] if idx < len(item["stock_names"]) else ""
            stock_counts[f"{code}-{name}" if name else code] += 1
    return {
        "date": target_date.isoformat(),
        "window": window,
        "start": start_dt.isoformat(sep=" ", timespec="seconds"),
        "end": end_dt.isoformat(sep=" ", timespec="seconds"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "sources": list(DEFAULT_SOURCES),
        "row_count": len(items),
        "source_counts": dict(source_counts.most_common()),
        "category_counts": dict(category_counts.most_common()),
        "top_stocks": [{"stock": key, "count": count} for key, count in stock_counts.most_common()],
        "items": items,
    }


def render_markdown(pack: dict[str, Any]) -> str:
    lines = [
        f"# 每日信息汇总增量包 {pack['date']} {pack['window']}",
        "",
        f"- generated_at: {pack['generated_at']}",
        f"- window: {pack['start']} -> {pack['end']}",
        f"- row_count: {pack['row_count']}",
        f"- sources: {', '.join(pack['sources'])}",
        "",
        "## 来源统计",
    ]
    for source, count in pack["source_counts"].items():
        lines.append(f"- {source}: {count}")
    lines.extend(["", "## 分类统计"])
    for category, count in pack["category_counts"].items():
        lines.append(f"- {category}: {count}")
    lines.extend(["", "## 高频个股"])
    # top_stocks 去重并限制前20
    seen_stocks = set()
    deduped_stocks = []
    for s in pack.get("top_stocks", []):
        key = s.get("stock", "")
        if key and key not in seen_stocks:
            seen_stocks.add(key)
            deduped_stocks.append(s)
        if len(deduped_stocks) >= 20:
            break
    for item in deduped_stocks:
        lines.append(f"- {item['stock']}: {item['count']}")
    lines.extend(["", "## 完整条目"])
    for item in pack["items"]:
        codes = ", ".join(item["stock_codes"]) or "-"
        names = ", ".join(item["stock_names"]) or "-"
        lines.extend(
            [
                "",
                f"### [{item['id']}] {item['title'] or '无标题'}",
                f"- 时间: {item['time']}",
                f"- 来源: {item['source']}",
                f"- 分类: {item['category']}",
                f"- 个股代码: {codes}",
                f"- 个股名称: {names}",
                "",
                item["content"] or item["title"] or "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def render_items_markdown(pack: dict[str, Any], items: list[dict[str, Any]], part_label: str) -> str:
    lines = [
        f"# 每日信息汇总增量分片 {pack['date']} {pack['window']} {part_label}",
        "",
        f"- generated_at: {pack['generated_at']}",
        f"- window: {pack['start']} -> {pack['end']}",
        f"- part_row_count: {len(items)}",
        "",
        "## 完整条目",
    ]
    for item in items:
        codes = ", ".join(item["stock_codes"]) or "-"
        names = ", ".join(item["stock_names"]) or "-"
        lines.extend(
            [
                "",
                f"### [{item['id']}] {item['title'] or '无标题'}",
                f"- 时间: {item['time']}",
                f"- 来源: {item['source']}",
                f"- 分类: {item['category']}",
                f"- 个股代码: {codes}",
                f"- 个股名称: {names}",
                "",
                item["content"] or item["title"] or "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def split_items_for_parts(pack: dict[str, Any], chunk_size: int, chunk_max_bytes: int) -> list[list[dict[str, Any]]]:
    parts: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for item in pack["items"]:
        tentative = [*current, item]
        part_label = f"part-{len(parts) + 1:03d}"
        tentative_bytes = len(render_items_markdown(pack, tentative, part_label).encode("utf-8"))
        if current and (len(tentative) > chunk_size or tentative_bytes > chunk_max_bytes):
            parts.append(current)
            current = [item]
        else:
            current = tentative
    if current:
        parts.append(current)
    return parts


def roman_numeral(value: int) -> str:
    if value <= 0:
        raise ValueError(f"roman numeral value must be positive: {value}")
    numerals = (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )
    parts: list[str] = []
    remaining = value
    for amount, numeral in numerals:
        count, remaining = divmod(remaining, amount)
        if count:
            parts.append(numeral * count)
    return "".join(parts)


def is_roman_shard(path: Path, prefix: str) -> bool:
    suffix = path.stem.removeprefix(prefix)
    return bool(suffix) and set(suffix).issubset(set("IVXLCDM"))


def write_part_files(pack: dict[str, Any], output_dir: Path, chunk_size: int, chunk_max_bytes: int) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = str(pack["window"])
    for old_file in output_dir.glob(f"{stem}[IVXLCDM]*.*"):
        if not is_roman_shard(old_file, stem):
            continue
        old_file.unlink()

    items = list(pack["items"])
    if not items:
        return []
    part_paths: list[str] = []
    for part_no, part_items in enumerate(split_items_for_parts(pack, chunk_size, chunk_max_bytes), start=1):
        part_label = f"{stem}{roman_numeral(part_no)}"
        md_path = output_dir / f"{part_label}.md"
        jsonl_path = output_dir / f"{part_label}.jsonl"
        md_path.write_text(render_items_markdown(pack, part_items, part_label), encoding="utf-8")
        with jsonl_path.open("w", encoding="utf-8") as f:
            for item in part_items:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
        part_paths.append(str(md_path))
    return part_paths


def write_outputs(
    pack: dict[str, Any],
    output_root: Path,
    chunk_size: int,
    chunk_max_bytes: int,
) -> dict[str, str | int | bool | list[str]]:
    output_dir = output_root / pack["date"]
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = str(pack["window"])
    summary_path = output_dir / f"{stem}.summary.json"
    jsonl_path = output_dir / f"{stem}.jsonl"
    md_path = output_dir / f"{stem}.md"

    summary = {key: value for key, value in pack.items() if key != "items"}
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with jsonl_path.open("w", encoding="utf-8") as f:
        for item in pack["items"]:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    md_path.write_text(render_markdown(pack), encoding="utf-8")
    part_paths = write_part_files(pack, output_dir, max(1, chunk_size), max(1024, chunk_max_bytes))

    return {
        "ok": True,
        "date": pack["date"],
        "window": pack["window"],
        "row_count": pack["row_count"],
        "summary_path": str(summary_path),
        "jsonl_path": str(jsonl_path),
        "md_path": str(md_path),
        "md_bytes": md_path.stat().st_size,
        "jsonl_bytes": jsonl_path.stat().st_size,
        "part_count": len(part_paths),
        "part_paths": part_paths,
    }


def render_glm_triage_input(pack: dict[str, Any], max_items: int) -> str:
    # 压缩 top_stocks，去重并限制到前20
    seen_stocks = set()
    deduped_stocks = []
    for s in pack.get("top_stocks", []):
        key = s.get("stock", "")
        if key and key not in seen_stocks:
            seen_stocks.add(key)
            deduped_stocks.append(s)
        if len(deduped_stocks) >= 20:
            break

    lines = [
        f"# Xuanwu daily triage input (glm-5-turbo) {pack['date']} {pack['window']}",
        "",
        "只做候选提取和路由建议；不要写最终 Wiki 正文。",
        "",
        "## Summary",
        f"- window: {pack['start']} -> {pack['end']}",
        f"- row_count: {pack['row_count']}",
        f"- sources: {', '.join(pack['sources'])}",
        f"- source_counts: {json.dumps(pack['source_counts'], ensure_ascii=False)}",
        f"- category_counts: {json.dumps(pack['category_counts'], ensure_ascii=False)}",
        f"- top_stocks: {json.dumps(deduped_stocks, ensure_ascii=False)}",
        "",
        "## Items",
    ]
    for item in pack["items"][: max(0, max_items)]:
        content = clean_inline(item.get("content", ""))[:200]
        stock_codes = item.get("stock_codes", [])[:3]
        stock_names = item.get("stock_names", [])[:3]
        lines.extend(
            [
                "",
                f"### [{item['id']}] {item['title'] or '无标题'}",
                f"- time: {item['time']}",
                f"- source: {item['source']}",
                f"- category: {item['category']}",
                f"- stock_codes: {', '.join(stock_codes) or '-'}",
                f"- stock_names: {', '.join(stock_names) or '-'}",
                f"- content_preview: {content}",
            ]
        )
    if len(pack["items"]) > max_items:
        lines.append(f"\n[truncated_items: {len(pack['items']) - max_items}]")
    return "\n".join(lines).rstrip() + "\n"


def run_glm_triage(
    pack: dict[str, Any],
    output_root: Path,
    max_items: int,
    max_tokens: int,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    output_dir = output_root / pack["date"]
    output_dir.mkdir(parents=True, exist_ok=True)
    input_path = output_dir / f"{pack['window']}.glm_triage_input.md"
    output_path = output_dir / f"{pack['window']}.glm_triage.json"
    input_path.write_text(render_glm_triage_input(pack, max_items), encoding="utf-8")

    command = [
        sys.executable,
        "-m",
        "skills.xunfei.cli",
        "--mode",
        "wiki-news",
        "--title",
        f"每日信息汇总 {pack['date']} {pack['window']}",
        "--file",
        str(input_path),
        "--max-tokens",
        str(max(128, max_tokens)),
        "--output",
        str(output_path),
    ]
    env = os.environ.copy()
    pythonpath = [str(HERMES_HOME), str(WORKSPACE_ROOT)]
    if env.get("PYTHONPATH"):
        pythonpath.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = ":".join(pythonpath)
    env.setdefault("HERMES_WORKSPACE", str(WORKSPACE_ROOT))
    started = datetime.now()
    try:
        completed = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(1, timeout_seconds),
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        elapsed_sec = round((datetime.now() - started).total_seconds(), 3)
        return {
            "ok": False,
            "valid": False,
            "timed_out": True,
            "timeout_seconds": max(1, timeout_seconds),
            "input_path": str(input_path),
            "output_path": str(output_path),
            "returncode": None,
            "elapsed_sec": elapsed_sec,
            "stderr_tail": ((e.stderr or "") if isinstance(e.stderr, str) else "").strip()[-1000:],
            "missing_keys": sorted(EXPECTED_TRIAGE_KEYS),
            "parse_error": "triage timed out",
        }
    base = {
        "ok": completed.returncode == 0,
        "input_path": str(input_path),
        "output_path": str(output_path),
        "returncode": completed.returncode,
        "elapsed_sec": round((datetime.now() - started).total_seconds(), 3),
        "stderr_tail": completed.stderr[-1000:],
    }
    result = _check_triage_output(output_path, base["ok"])
    result.update(base)
    if not result["ok"]:
        result["stderr_tail"] = base["stderr_tail"]
    return result


EXPECTED_TRIAGE_KEYS = {"symbols", "industries", "themes", "summary", "evidence", "routing_notes", "risks", "confidence"}


def _extract_first_json_object(text: str) -> str | None:
    """从可能截断/带噪声的字符串中提取第一个完整 JSON 对象。

    用花括号深度追踪，遇到首个深度归零的 ``}`` 即截取。
    字符串内部的括号通过简单的逐字符状态机跳过。
    返回原始子串（未解析），调用方自行 json.loads。
    """
    if not text:
        return None
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"' and not escape:
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None  # 深度始终 >0 → 截断


def _validate_triage_dict(triage: dict[str, Any]) -> dict[str, Any]:
    """检查 triage dict 是否包含全部期望键，返回 schema 验证结果（不含 ok）。"""
    present = set(triage.keys())
    missing = EXPECTED_TRIAGE_KEYS - present
    result: dict[str, Any] = {
        "present_keys": sorted(present),
        "missing_keys": sorted(missing),
    }
    result["valid"] = not missing
    return result


def _check_triage_output(output_path: Path, base_ok: bool) -> dict[str, Any]:
    """校验 triage 输出 JSON 字段完整性，支持从 parsed.raw 中恢复。"""
    result: dict[str, Any] = {"ok": base_ok, "valid": False, "missing_keys": [], "parse_error": None}
    if not base_ok or not output_path.exists():
        return result
    try:
        content = output_path.read_text(encoding="utf-8").strip()
        data = json.loads(content)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        result["parse_error"] = str(e)
        result["ok"] = False
        return result
    if not isinstance(data, dict):
        result["parse_error"] = f"expected dict, got {type(data).__name__}"
        result["ok"] = False
        return result

    triage = data.get("parsed") if isinstance(data.get("parsed"), dict) else data

    # --- 尝试从 parsed.raw 恢复 ---
    if "raw" in triage and isinstance(triage["raw"], str):
        raw_text = triage["raw"]
        json_fragment = _extract_first_json_object(raw_text)
        if json_fragment is not None:
            try:
                recovered = json.loads(json_fragment)
            except (json.JSONDecodeError, ValueError):
                recovered = None
            if isinstance(recovered, dict):
                validation = _validate_triage_dict(recovered)
                result.update(validation)
                if validation["valid"]:
                    result["recovered_from_raw"] = True
                    result["parse_error"] = None
                    return result
                else:
                    # 提取到了 JSON 但缺键
                    result["ok"] = False
                    result["recovered_from_raw"] = False
                    result["parse_error"] = (
                        f"recovered JSON missing keys: {validation['missing_keys']}"
                    )
                    return result
        # 无法提取完整 JSON → 截断
        result["parse_error"] = "parsed.raw truncated, cannot extract complete JSON object"
        result["ok"] = False
        result["present_keys"] = []
        result["missing_keys"] = sorted(EXPECTED_TRIAGE_KEYS)
        result["recovered_from_raw"] = False
        return result

    # --- 正常 dict 路径 ---
    validation = _validate_triage_dict(triage)
    result.update(validation)
    if not validation["valid"]:
        result["ok"] = False
    return result


def run_localmodel_triage(
    pack: dict[str, Any],
    output_root: Path,
    max_items: int,
    max_tokens: int,
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    output_dir = output_root / pack["date"]
    output_dir.mkdir(parents=True, exist_ok=True)
    input_path = output_dir / f"{pack['window']}.localmodel_triage_input.md"
    output_path = output_dir / f"{pack['window']}.localmodel_triage.json"
    input_path.write_text(render_glm_triage_input(pack, max_items), encoding="utf-8")
    command = [
        sys.executable,
        "scripts/localmodel_assist.py",
        "--task",
        "wiki-news",
        "--file",
        str(input_path),
        "--output",
        str(output_path),
        "--max-tokens",
        str(max_tokens),
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=max(1, timeout_seconds),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "valid": False,
            "timed_out": True,
            "timeout_seconds": timeout_seconds,
            "missing_keys": sorted(EXPECTED_TRIAGE_KEYS),
            "parse_error": "localmodel triage timed out",
        }
    result = _check_triage_output(output_path, completed.returncode == 0)
    result["timed_out"] = False
    result["timeout_seconds"] = timeout_seconds
    return result


def main() -> int:
    args = parse_args()
    target_date = resolve_date(args.target_date)
    start_dt, end_dt = resolve_window(target_date, args.window, args.start_time, args.end_time)
    rows = fetch_rows(start_dt, end_dt)
    pack = build_pack(rows, target_date, args.window, start_dt, end_dt)
    result = write_outputs(pack, Path(args.output_root), args.chunk_size, args.chunk_max_bytes)
    if args.triage:
        result["glm_triage"] = run_glm_triage(
            pack,
            Path(args.output_root),
            args.triage_max_items,
            args.triage_max_tokens,
            args.triage_timeout_seconds,
        )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
