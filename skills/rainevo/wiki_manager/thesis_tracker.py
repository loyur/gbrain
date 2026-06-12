from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .core import WIKI_ROOT, load_markdown, now_iso


POSITIVE_TERMS = ("看多", "增长", "改善", "提升", "盈利", "订单", "景气", "超预期", "买入", "增持")
NEGATIVE_TERMS = ("下滑", "下降", "亏损", "低于预期", "不及预期", "减持", "处罚", "违约", "退市", "暴雷")
RISK_TERMS = ("风险", "处罚", "问询", "诉讼", "减持", "违约", "亏损", "退市", "下滑", "不及预期")
TRIGGER_TERMS = ("触发", "跌破", "低于", "不及", "终止", "减持", "清仓", "亏损")


def _wiki_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(WIKI_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _stock_page(stock_code: str) -> Path | None:
    normalized = stock_code.strip().upper()
    stock_dir = WIKI_ROOT / "finance" / "compiled" / "个股分析"
    if not stock_dir.exists():
        return None
    exact = sorted(stock_dir.glob(f"{normalized}-*.md"))
    if exact:
        return exact[0]
    code = normalized.split(".", 1)[0]
    fallback = sorted(stock_dir.glob(f"{code}.*.md"))
    return fallback[0] if fallback else None


def _section(text: str, heading: str) -> str:
    pattern = re.compile(rf"^##\s+{re.escape(heading)}\s*$", re.MULTILINE)
    match = pattern.search(text or "")
    if not match:
        return ""
    next_match = re.search(r"^##\s+", text[match.end():], re.MULTILINE)
    end = match.end() + next_match.start() if next_match else len(text)
    return text[match.end():end].strip()


def _subsection(text: str, heading: str) -> str:
    pattern = re.compile(rf"^###\s+{re.escape(heading)}\s*$", re.MULTILINE)
    match = pattern.search(text or "")
    if not match:
        return ""
    next_match = re.search(r"^###\s+", text[match.end():], re.MULTILINE)
    end = match.end() + next_match.start() if next_match else len(text)
    return text[match.end():end].strip()


def _bullets(text: str) -> list[str]:
    result: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(("- ", "* ")):
            result.append(stripped[2:].strip())
    return result


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def detect_thesis_contradictions(
    *,
    stock_code: str,
    compiled_body: str,
    raw_body: str,
    raw_file: str,
    compiled_file: str = "",
) -> dict[str, Any]:
    """Heuristically compare new raw evidence against the current thesis section."""
    thesis = _section(compiled_body, "当前有效结论")
    bull_logic = _subsection(thesis, "看多逻辑") or thesis
    risk_section = _subsection(thesis, "风险因素")
    exit_section = _subsection(thesis, "退出条件")
    raw_text = raw_body or ""

    contradictions: list[dict[str, str]] = []
    if bull_logic and _contains_any(bull_logic, POSITIVE_TERMS) and _contains_any(raw_text, NEGATIVE_TERMS):
        matched_terms = [term for term in NEGATIVE_TERMS if term in raw_text]
        contradictions.append({
            "type": "bull_logic_weakened",
            "message": "新 raw 出现削弱现有看多逻辑的负面证据",
            "evidence_terms": ", ".join(matched_terms[:6]),
        })

    existing_risk_text = risk_section or thesis
    new_risks = [
        term for term in RISK_TERMS
        if term in raw_text and term not in existing_risk_text
    ]

    exit_triggers: list[str] = []
    for condition in _bullets(exit_section):
        condition_terms = [term for term in re.split(r"[\s，。；、/]+", condition) if len(term) >= 2]
        trigger_overlap = any(term in condition and term in raw_text for term in TRIGGER_TERMS)
        if trigger_overlap or (any(term in raw_text for term in condition_terms) and _contains_any(raw_text, TRIGGER_TERMS)):
            exit_triggers.append(condition)

    return {
        "stock_code": stock_code,
        "raw_file": raw_file,
        "compiled_file": compiled_file,
        "checked_at": now_iso(),
        "contradictions": contradictions,
        "new_risks": sorted(set(new_risks)),
        "exit_triggers": exit_triggers,
    }


def append_thesis_log(report: dict[str, Any], log_path: Path | None = None) -> Path:
    path = log_path or (WIKI_ROOT.parent / ".state" / "thesis_contradictions.log")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        (path.read_text(encoding="utf-8", errors="replace") if path.exists() else "")
        + json.dumps(report, ensure_ascii=False, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    return path


def update_thesis(stock_code: str, new_raw_file: str) -> dict[str, Any]:
    """Compare one new raw file with the current compiled thesis for a stock."""
    raw_path = Path(new_raw_file).expanduser()
    if not raw_path.is_absolute():
        raw_path = WIKI_ROOT / raw_path
    if not raw_path.exists():
        raise FileNotFoundError(f"raw file not found: {new_raw_file}")

    compiled_path = _stock_page(stock_code)
    if compiled_path is None or not compiled_path.exists():
        raise FileNotFoundError(f"compiled stock page not found: {stock_code}")

    _frontmatter, compiled_body = load_markdown(compiled_path)
    _raw_fm, raw_body = load_markdown(raw_path)
    report = detect_thesis_contradictions(
        stock_code=stock_code,
        compiled_body=compiled_body,
        raw_body=raw_body,
        raw_file=_wiki_relative(raw_path),
        compiled_file=_wiki_relative(compiled_path),
    )
    if report["contradictions"] or report["new_risks"] or report["exit_triggers"]:
        append_thesis_log(report)
    return report
