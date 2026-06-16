#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日新闻 -> WIKI / Ontology 管道。"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time as time_module
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

import psycopg
from psycopg.rows import dict_row

def find_workspace_root(start: Path) -> Path:
    """Find the OpenClaw workspace root from script or symlink paths."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


WORKSPACE_ROOT = find_workspace_root(Path(__file__).resolve())
MEM_CONSOLIDATION_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "memory_consolidation"
WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw" / "宏观分析"
EXPECTED_DOMAIN = "finance"
FUSION_QUEUE = WORKSPACE_ROOT / "state" / "rainevo" / "pending_fusion_write.jsonl"
IMPORTANT_NEWS_REPORT_DIR = WORKSPACE_ROOT / "state" / "reports" / "daily_news_important"
# Model unified — uses skills.rainevo.core.llm_config default

for path in (WORKSPACE_ROOT, MEM_CONSOLIDATION_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

sys.path.insert(0, str(WORKSPACE_ROOT))
sys.path.insert(0, os.path.expanduser("~/.hermes/workspace"))
sys.path.insert(0, os.path.expanduser("~/.hermes/workspace/skills/rainevo/scripts/memory_consolidation"))

from skills.SupremeFormless.core.settings import get_db_url  # noqa: E402
from skills.rainevo.core.llm_config import call_llm  # noqa: E402

from fusion_write import enqueue_fusion_candidate  # noqa: E402


class NewsItem(Dict[str, Any]):
    pass


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip()


def truncate(text: str, limit: int = 200) -> str:
    text = clean_text(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def normalize_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [clean_text(x) for x in value if clean_text(x)]
    if isinstance(value, tuple):
        return [clean_text(x) for x in value if clean_text(x)]
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return []
        if s.startswith("{") and s.endswith("}"):
            s = s[1:-1]
        return [clean_text(x) for x in s.split(",") if clean_text(x)]
    return [clean_text(value)] if clean_text(value) else []


def validate_domain() -> None:
    """校验 WIKI_ROOT 路径是否属于预期域，防止文件误写入其他域。"""
    wiki_root_str = str(WIKI_ROOT)
    expected_segment = f"/MacClaw/{EXPECTED_DOMAIN}/"
    if expected_segment not in wiki_root_str:
        raise RuntimeError(
            f"域校验失败: WIKI_ROOT={wiki_root_str} 不包含 '{expected_segment}'。"
            f"每日新闻应写入 {EXPECTED_DOMAIN} 域，而非其他域。"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="每日新闻 -> WIKI / Ontology 管道")
    parser.add_argument("--date", dest="target_date", help="YYYY-MM-DD，默认当天")
    parser.add_argument("--limit", type=int, default=50, help="最多读取新闻条数，默认 50")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不落盘")
    return parser.parse_args()


def resolve_target_date(raw: str | None) -> date:
    return datetime.strptime(raw, "%Y-%m-%d").date() if raw else datetime.now().date()


def day_range(target_date: date) -> tuple[datetime, datetime]:
    start_dt = datetime.combine(target_date, time.min)
    return start_dt, start_dt + timedelta(days=1)


def load_project_env():
    """加载项目环境变量"""
    import os
    env_path = Path(os.path.expanduser("~/.hermes/workspace/.env"))
    if env_path.exists():
        with open(env_path, "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, value = line.split("=", 1)
                    os.environ[key.strip()] = value.strip().strip('"').strip("'")


def fetch_today_news(target_date: date, limit: int) -> List[NewsItem]:
    load_project_env()
    start_dt, end_dt = day_range(target_date)
    sql = """
    SELECT id, title, content, source, created_at, stock_codes, stock_names, COALESCE(source_url, url, '') AS url
    FROM news_data
    WHERE created_at >= %s AND created_at < %s
    ORDER BY created_at DESC, id DESC
    LIMIT %s
    """
    items: List[NewsItem] = []
    with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (start_dt, end_dt, limit))
            for row in cur.fetchall():
                items.append(
                    NewsItem(
                        id=int(row["id"]),
                        title=clean_text(row.get("title")),
                        content=clean_text(row.get("content")),
                        source=clean_text(row.get("source") or "未知来源"),
                        created_at=row["created_at"],
                        stock_codes=normalize_str_list(row.get("stock_codes")),
                        stock_names=normalize_str_list(row.get("stock_names")),
                        url=clean_text(row.get("url")),
                    )
                )
    return items


def preview_lines(news_list: Sequence[NewsItem], limit: int = 10) -> List[str]:
    lines: List[str] = []
    for idx, item in enumerate(news_list[:limit], start=1):
        codes = ", ".join(item.get("stock_codes", [])[:5]) or "-"
        lines.append(
            f"[{idx}] id={item['id']} | {item['source']} | {item['created_at']:%H:%M:%S} | 股票={codes} | {truncate(item['title'], 100)}"
        )
    return lines


def prompt_payload(news_list: Sequence[NewsItem]) -> List[Dict[str, Any]]:
    payload: List[Dict[str, Any]] = []
    for item in news_list:
        payload.append(
            {
                "id": item["id"],
                "source": item["source"],
                "created_at": item["created_at"].isoformat(sep=" ", timespec="seconds"),
                "title": truncate(item["title"], 240),
                "content_snippet": truncate(item.get("content") or item["title"], 320),
                "stock_codes": item.get("stock_codes", [])[:8],
                "stock_names": item.get("stock_names", [])[:8],
            }
        )
    return payload


def _fix_common_json_issues(text: str) -> str:
    """修复 LLM 返回 JSON 中的常见问题。"""
    # 1. 移除首尾空白和控制字符
    text = text.strip()
    # 2. 如果内容被双引号包裹（JSON string），尝试解包
    if text.startswith('"') and text.endswith('"') and not text.startswith('{"'):
        try:
            text = json.loads(text)
        except Exception:
            pass
    # 3. 处理字符串中的未转义双引号（简单启发式：在冒号后的值中）
    # 更安全的做法：尝试逐行修复
    lines = text.split('\n')
    fixed_lines = []
    for line in lines:
        # 如果行内有奇数个未转义的双引号，尝试修复
        # 简单策略：找到 key: "value" 模式，确保 value 中的引号被转义
        fixed_lines.append(line)
    return '\n'.join(fixed_lines)


def extract_json_object(raw: str) -> Dict[str, Any]:
    raw = str(raw or "")
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.I | re.S).strip()
    candidates = [raw]
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", raw, flags=re.I | re.S)
    candidates.extend(x.strip() for x in fenced if x.strip())
    match = re.search(r"\{.*\}", raw, flags=re.S)
    if match:
        candidates.append(match.group(0).strip())
    # 尝试直接解析
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    # 尝试修复常见 JSON 问题后再解析
    for candidate in candidates:
        try:
            fixed = _fix_common_json_issues(candidate)
            data = json.loads(fixed)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    raise ValueError(f"无法解析 LLM JSON: {truncate(clean_text(raw), 400)}")


def repair_json_with_llm(raw: str) -> Dict[str, Any]:
    last_error = ""
    for attempt in range(1, 4):
        result = call_llm(
            prompt=f"把下面内容修复成严格合法的 JSON 对象，只输出 JSON，不要解释。\n\n{raw}",
            system_prompt="你是 JSON 修复器，只返回合法 JSON。",
            max_tokens=2200,
            temperature=0.0,
        )
        if result.get("ok"):
            return extract_json_object(str(result.get("content") or ""))
        last_error = str(result.get("error") or "JSON 修复失败")
        if "HTTP 529" in last_error and attempt < 3:
            time_module.sleep(2 * attempt)
            continue
        break
    raise RuntimeError(last_error or "JSON 修复失败")


def summarize_with_llm(target_date: date, news_list: Sequence[NewsItem]) -> Dict[str, Any]:
    payload = prompt_payload(news_list)
    prompt = f"""
目标日期: {target_date.isoformat()}
新闻数量: {len(payload)}

请只输出 JSON 对象，结构如下：
{{
  "important_finance": [{{
    "headline": "",
    "impact": "",
    "related_sectors": [""],
    "related_stocks": [""],
    "evidence_news_ids": [123]
  }}],
  "daily_summary": ["..."],
  "key_events": [{{
    "stock": "",
    "stock_codes": [""],
    "event": "",
    "impact": "",
    "signal": "bullish|neutral|bearish",
    "themes": [""],
    "evidence_news_ids": [123]
  }}],
  "market_themes": [{{
    "theme": "",
    "trend": "strengthening|mixed|weakening",
    "rationale": "",
    "related_stocks": [""],
    "evidence_news_ids": [123]
  }}],
  "risk_signals": [{{
    "risk": "",
    "severity": "high|medium|low",
    "impact": "",
    "affected_targets": [""],
    "evidence_news_ids": [123]
  }}]
}}

要求：
1. important_finance 5~8 条，直接作为晚间融合报告「重磅财经信息」段落使用；从最新输入新闻中提炼，风格要像每日新闻摘要：核心事件 + 影响方向 + 关联板块/个股，简洁但信息密度高
2. daily_summary 3~6 条
3. key_events 最多 8 条，强调股票、事件、影响
4. market_themes 最多 6 条
5. risk_signals 最多 6 条
6. 只基于输入新闻，不要杜撰

新闻(JSON):
{json.dumps(payload, ensure_ascii=False, indent=2)}
""".strip()
    last_error = ""
    for attempt in range(1, 4):
        result = call_llm(
            prompt=prompt,
            system_prompt="你是 A 股新闻研究助手，只返回合法 JSON。",
            max_tokens=3200,
            temperature=0.2,
        )
        if result.get("ok"):
            raw = str(result.get("content") or "")
            try:
                data = extract_json_object(raw)
            except Exception:
                data = repair_json_with_llm(raw)
            data.setdefault("daily_summary", [])
            data.setdefault("important_finance", [])
            data.setdefault("key_events", [])
            data.setdefault("market_themes", [])
            data.setdefault("risk_signals", [])
            return data
        last_error = str(result.get("error") or "LLM 调用失败")
        if "HTTP 529" in last_error and attempt < 3:
            time_module.sleep(2 * attempt)
            continue
        break
    raise RuntimeError(last_error or "LLM 调用失败")


def wiki_path(target_date: date) -> Path:
    return WIKI_ROOT / f"{target_date.isoformat()}-daily-news.md"


def yaml_quote(value: Any) -> str:
    text = clean_text(value).replace('\\', '\\\\').replace('"', '\\"')
    return f'"{text}"'


def bullets(items: Iterable[str]) -> List[str]:
    rows = [clean_text(x) for x in items if clean_text(x)]
    return [f"- {x}" for x in rows] or ["- 无"]


def render_wiki(target_date: date, news_list: Sequence[NewsItem], summary: Dict[str, Any]) -> str:
    lines: List[str] = [
        "---",
        f"date: {yaml_quote(target_date.isoformat())}",
        "tags:",
        "  - daily_news",
        "  - auto_generated",
        f"domain: {EXPECTED_DOMAIN}",
        f"news_count: {len(news_list)}",
        f"generated_at: {yaml_quote(datetime.now().isoformat(timespec='seconds'))}",
        "---",
        "",
        f"# {target_date.isoformat()} 每日新闻摘要",
        "",
        "## LLM 摘要",
    ]
    lines.extend(bullets(summary.get("daily_summary", [])))
    lines.extend(["", "## 关键股票事件"])
    events = summary.get("key_events", [])
    if events:
        for idx, event in enumerate(events, start=1):
            codes = ", ".join(normalize_str_list(event.get("stock_codes"))) or "-"
            themes = ", ".join(normalize_str_list(event.get("themes"))) or "-"
            evidence = ", ".join(str(x) for x in event.get("evidence_news_ids", []) if str(x).strip()) or "-"
            lines.extend([
                f"### {idx}. {clean_text(event.get('stock') or '未命名标的')}",
                f"- 股票代码: {codes}",
                f"- 事件: {clean_text(event.get('event')) or '-'}",
                f"- 影响: {clean_text(event.get('impact')) or '-'}",
                f"- 信号: {clean_text(event.get('signal')) or '-'}",
                f"- 关联主题: {themes}",
                f"- 证据新闻ID: {evidence}",
                "",
            ])
    else:
        lines.append("- 无")
    lines.extend(["", "## 市场主题"])
    themes = summary.get("market_themes", [])
    if themes:
        for idx, theme in enumerate(themes, start=1):
            related = ", ".join(normalize_str_list(theme.get("related_stocks"))) or "-"
            evidence = ", ".join(str(x) for x in theme.get("evidence_news_ids", []) if str(x).strip()) or "-"
            lines.extend([
                f"### {idx}. {clean_text(theme.get('theme') or '未命名主题')}",
                f"- 趋势: {clean_text(theme.get('trend')) or '-'}",
                f"- 逻辑: {clean_text(theme.get('rationale')) or '-'}",
                f"- 相关标的: {related}",
                f"- 证据新闻ID: {evidence}",
                "",
            ])
    else:
        lines.append("- 无")
    lines.extend(["", "## 风险信号"])
    risks = summary.get("risk_signals", [])
    if risks:
        for idx, risk in enumerate(risks, start=1):
            affected = ", ".join(normalize_str_list(risk.get("affected_targets"))) or "-"
            evidence = ", ".join(str(x) for x in risk.get("evidence_news_ids", []) if str(x).strip()) or "-"
            lines.extend([
                f"### {idx}. {clean_text(risk.get('risk') or '未命名风险')}",
                f"- 严重度: {clean_text(risk.get('severity')) or '-'}",
                f"- 影响: {clean_text(risk.get('impact')) or '-'}",
                f"- 影响范围: {affected}",
                f"- 证据新闻ID: {evidence}",
                "",
            ])
    else:
        lines.append("- 无")
    lines.extend(["", "## 原始新闻样本（前 20 条）"])
    for idx, item in enumerate(news_list[:20], start=1):
        codes = ", ".join(item.get("stock_codes", [])[:5]) or "-"
        lines.append(f"{idx}. [{item['source']}] {item['title']}（id={item['id']}，股票={codes}）")
    return "\n".join(lines).rstrip() + "\n"


def existing_queue_count(target_date: date) -> int:
    if not FUSION_QUEUE.exists():
        return 0
    prefix = f"daily-news:{target_date.isoformat()}:"
    count = 0
    with FUSION_QUEUE.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if str(rec.get("source_memory_id") or "").startswith(prefix):
                count += 1
    return count


def stable_fragment(kind: str, idx: int, label: str) -> str:
    base = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "-", clean_text(label).lower()).strip("-")
    base = re.sub(r"-+", "-", base)
    return f"{kind}-{idx:02d}-{base or kind}"


def build_fusion_payloads(target_date: date, summary: Dict[str, Any]) -> List[Dict[str, Any]]:
    date_text = target_date.isoformat()
    payloads: List[Dict[str, Any]] = []
    for idx, event in enumerate(summary.get("key_events", [])[:8], start=1):
        stock = clean_text(event.get("stock") or f"event-{idx}")
        payloads.append({
            "source_memory_id": f"daily-news:{date_text}:event:{stable_fragment('event', idx, stock)}",
            "routing_tags": {"domain": "finance", "topic": ["daily_news", "stock_signal"], "type": "event", "is_core": True},
            "text": json.dumps({
                "entity": {"type": "NewsEvent", "name": f"{date_text}-{stock}", "date": date_text, "stock": stock, "stock_codes": normalize_str_list(event.get("stock_codes"))},
                "relation": "implies",
                "target": {"type": "StockSignal", "name": clean_text(event.get("event") or stock), "signal": clean_text(event.get("signal") or "neutral")},
                "properties": {"impact": clean_text(event.get("impact")), "themes": normalize_str_list(event.get("themes")), "evidence_news_ids": event.get("evidence_news_ids", []), "source": "daily_news_to_knowledge"},
            }, ensure_ascii=False),
        })
    for idx, theme in enumerate(summary.get("market_themes", [])[:6], start=1):
        theme_name = clean_text(theme.get("theme") or f"theme-{idx}")
        payloads.append({
            "source_memory_id": f"daily-news:{date_text}:theme:{stable_fragment('theme', idx, theme_name)}",
            "routing_tags": {"domain": "finance", "topic": ["daily_news", "market_theme"], "type": "event", "is_core": idx <= 3},
            "text": json.dumps({
                "entity": {"type": "MarketTheme", "name": theme_name, "date": date_text},
                "relation": "supported_by",
                "target": {"type": "NewsEvent", "name": f"{date_text}-{theme_name}-news-cluster"},
                "properties": {"trend": clean_text(theme.get("trend")), "rationale": clean_text(theme.get("rationale")), "related_stocks": normalize_str_list(theme.get("related_stocks")), "evidence_news_ids": theme.get("evidence_news_ids", []), "source": "daily_news_to_knowledge"},
            }, ensure_ascii=False),
        })
    for idx, risk in enumerate(summary.get("risk_signals", [])[:6], start=1):
        risk_name = clean_text(risk.get("risk") or f"risk-{idx}")
        payloads.append({
            "source_memory_id": f"daily-news:{date_text}:risk:{stable_fragment('risk', idx, risk_name)}",
            "routing_tags": {"domain": "finance", "topic": ["daily_news", "risk_signal"], "type": "event", "is_core": clean_text(risk.get("severity")) == "high"},
            "text": json.dumps({
                "entity": {"type": "StockSignal", "name": risk_name, "date": date_text, "signal_type": "risk"},
                "relation": "warns_of",
                "target": {"type": "MarketTheme", "name": ", ".join(normalize_str_list(risk.get("affected_targets"))) or "broad-market"},
                "properties": {"severity": clean_text(risk.get("severity")), "impact": clean_text(risk.get("impact")), "affected_targets": normalize_str_list(risk.get("affected_targets")), "evidence_news_ids": risk.get("evidence_news_ids", []), "source": "daily_news_to_knowledge"},
            }, ensure_ascii=False),
        })
    return payloads


def write_wiki(target_date: date, content: str, dry_run: bool) -> Dict[str, Any]:
    path = wiki_path(target_date)
    if dry_run:
        return {"path": str(path), "status": "dry_run"}
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return {"path": str(path), "status": "already_exists"}
    path.write_text(content, encoding="utf-8")
    return {"path": str(path), "status": "written"}


def write_fusion_queue(target_date: date, summary: Dict[str, Any], dry_run: bool) -> Dict[str, Any]:
    existing = existing_queue_count(target_date)
    payloads = build_fusion_payloads(target_date, summary)
    if dry_run:
        return {"existing_count": existing, "payload_count": len(payloads), "written": 0, "skipped": existing}
    if existing > 0:
        return {"existing_count": existing, "payload_count": len(payloads), "written": 0, "skipped": existing, "skip_reason": "date_already_enqueued"}
    written = 0
    skipped = 0
    errors: List[str] = []
    for payload in payloads:
        result = enqueue_fusion_candidate(
            text=payload["text"],
            source_memory_id=payload["source_memory_id"],
            source_file="scripts/daily_news_to_knowledge.py",
            source_type="daily_summary",
            user_id="shared",
            routing_tags=payload["routing_tags"],
            agent_id="zhangliang",
            dry_run=False,
        )
        if result.get("ok"):
            if result.get("skip_reason"):
                skipped += 1
            else:
                written += 1
        else:
            errors.append(str(result.get("error") or "unknown error"))
    return {"existing_count": existing, "payload_count": len(payloads), "written": written, "skipped": skipped, "errors": errors}


def _strip_leading_number(text: str) -> str:
    return re.sub(r"^\s*[\d一二三四五六七八九十]+[.)、．]\s*", "", clean_text(text))


def _important_finance_item_text(item: Any) -> str:
    if isinstance(item, str):
        return _strip_leading_number(item)
    if not isinstance(item, dict):
        return _strip_leading_number(str(item))

    headline = clean_text(
        item.get("headline")
        or item.get("title")
        or item.get("event")
        or item.get("summary")
    )
    impact = clean_text(item.get("impact") or item.get("rationale") or item.get("reason"))
    sectors = normalize_str_list(item.get("related_sectors") or item.get("themes"))
    stocks = normalize_str_list(item.get("related_stocks") or item.get("stock_names") or item.get("stock"))
    related = "、".join([x for x in [*sectors[:4], *stocks[:4]] if x])

    parts = []
    if headline:
        parts.append(headline)
    if impact:
        parts.append(f"影响方向：{impact}")
    if related:
        parts.append(f"关联：{related}")
    return "；".join(parts)


def build_important_finance_items(summary: Dict[str, Any]) -> List[str]:
    raw_items = summary.get("important_finance") or summary.get("important_news") or []
    items = [_important_finance_item_text(item) for item in raw_items]
    items = [item for item in items if item]

    if len(items) < 5:
        for event in summary.get("key_events", []):
            text = _important_finance_item_text(event)
            if text and text not in items:
                items.append(text)
            if len(items) >= 8:
                break

    if len(items) < 5:
        for text in summary.get("daily_summary", []):
            text = _strip_leading_number(text)
            if text and text not in items:
                items.append(text)
            if len(items) >= 8:
                break

    return items[:8]


def format_important_finance_summary(items: Sequence[str]) -> str:
    cleaned = [_strip_leading_number(item) for item in items if _strip_leading_number(item)]
    return "\n".join(f"{idx}. {item}" for idx, item in enumerate(cleaned[:8], start=1))


def important_report_path(target_date: date) -> Path:
    return IMPORTANT_NEWS_REPORT_DIR / f"{target_date.isoformat()}.json"


def write_important_report(
    target_date: date,
    news_list: Sequence[NewsItem],
    summary: Dict[str, Any],
    dry_run: bool,
) -> Dict[str, Any]:
    items = build_important_finance_items(summary)
    artifact = {
        "date": target_date.isoformat(),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": "daily_news_to_knowledge",
        "style": "daily_news_latest_50_llm_extract",
        "news_count": len(news_list),
        "summary_items": items,
        "formatted_summary": format_important_finance_summary(items),
    }
    path = important_report_path(target_date)
    if dry_run:
        return {"path": str(path), "status": "dry_run", "items": len(items), "artifact": artifact}
    if path.exists():
        return {"path": str(path), "status": "already_exists", "items": len(items)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"path": str(path), "status": "written", "items": len(items)}


def main() -> int:
    args = parse_args()
    validate_domain()
    target_date = resolve_target_date(args.target_date)
    news_list = fetch_today_news(target_date, args.limit)
    print(f"📅 目标日期: {target_date.isoformat()}")
    print(f"📰 命中新闻: {len(news_list)} 条")
    if not news_list:
        print("⚠️ 当日无新闻")
        return 0
    print("\n=== 前10条摘要示例 ===")
    for line in preview_lines(news_list, limit=10):
        print(line)
    summary = summarize_with_llm(target_date, news_list)
    print("\n=== LLM 结构化摘要(JSON) ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    wiki_content = render_wiki(target_date, news_list, summary)
    wiki_result = write_wiki(target_date, wiki_content, dry_run=args.dry_run)
    queue_result = write_fusion_queue(target_date, summary, dry_run=args.dry_run)
    important_result = write_important_report(target_date, news_list, summary, dry_run=args.dry_run)
    if args.dry_run:
        print("\n=== Dry Run 结果 ===")
        print(f"Wiki: {wiki_result['status']} -> {wiki_result['path']}")
        print(f"FusionQueue: payloads={queue_result['payload_count']}, existing={queue_result['existing_count']}, would_write={queue_result['payload_count'] if queue_result['existing_count']==0 else 0}")
        print(f"ImportantReport: {important_result['status']} -> {important_result['path']} (items={important_result['items']})")
        return 0
    print("\n=== 实际写入结果 ===")
    print(f"Wiki: {wiki_result['status']} -> {wiki_result['path']}")
    print(f"FusionQueue: payloads={queue_result['payload_count']}, existing={queue_result['existing_count']}, written={queue_result.get('written', 0)}, skipped={queue_result.get('skipped', 0)}")
    print(f"ImportantReport: {important_result['status']} -> {important_result['path']} (items={important_result['items']})")
    if queue_result.get("skip_reason"):
        print(f"FusionQueue skip_reason: {queue_result['skip_reason']}")
    if queue_result.get("errors"):
        print("FusionQueue errors:")
        for err in queue_result["errors"]:
            print(f"- {err}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
