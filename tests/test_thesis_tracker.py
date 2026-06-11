from pathlib import Path

from skills.rainevo.wiki_manager.thesis_tracker import append_thesis_log, detect_thesis_contradictions


def test_thesis_tracker_detects_negative_raw_against_bull_logic(tmp_path: Path) -> None:
    compiled_body = (
        "# 平安银行\n\n"
        "## 当前有效结论\n\n"
        "### 看多逻辑\n"
        "- 零售业务改善，盈利增长。[S1]\n\n"
        "### 风险因素\n"
        "- 暂无。\n\n"
        "### 退出条件\n"
        "- 净利润低于预期。\n"
    )
    raw_body = "# 新财报\n\n净利润下滑，资产质量低于预期，并出现减持风险。"

    report = detect_thesis_contradictions(
        stock_code="000001.SZ",
        compiled_body=compiled_body,
        raw_body=raw_body,
        raw_file="finance/raw/个股分析/000001.SZ-平安银行.md",
        compiled_file="finance/compiled/个股分析/000001.SZ-平安银行.md",
    )

    assert report["contradictions"]
    assert report["new_risks"]
    assert report["exit_triggers"]

    log_path = append_thesis_log(report, tmp_path / "thesis.log")
    assert "000001.SZ" in log_path.read_text(encoding="utf-8")
