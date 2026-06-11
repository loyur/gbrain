from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location(
    "session_summary",
    ROOT / "scripts" / "session_summary.py",
)
assert spec and spec.loader
session_summary = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = session_summary
spec.loader.exec_module(session_summary)


def test_extracts_legacy_verdict() -> None:
    assert session_summary.extract_verdict("verdict: pass-with-note") == "pass-with-note"


def test_extracts_baiqi_risk_judgment() -> None:
    assert session_summary.extract_verdict("风险判断：clear") == "clear"
    assert session_summary.extract_verdict("**风险判断**：clear") == "clear"
    assert session_summary.extract_verdict("审查结论: block") == "block"
    assert session_summary.extract_verdict("**Verdict**: pass") == "pass"
    assert session_summary.extract_verdict("结论：risk") == "risk"
