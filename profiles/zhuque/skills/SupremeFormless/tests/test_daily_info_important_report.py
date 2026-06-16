"""Tests for daily_info_important_report.py (fix 2)."""
from __future__ import annotations

import json
from pathlib import Path

from skills.rainevo.scripts.daily_info_important_report import (
    generate_important_report,
    parse_wiki_to_items,
)


def test_parse_wiki_to_items_extracts_headings():
    markdown = (
        "---\ntitle: test\n---\n"
        "# Daily Info 2026-06-04\n\n"
        "## AI Section\n\n"
        "### 1.1 Optical Module Demand\n"
        "- Normal content item here\n"
        "### 1.2 PCB Price Increase\n\n"
        "## Consumption\n\n"
        "### 2.1 Liquor Sector Correction\n"
        "- Another normal content item\n"
    )
    result = parse_wiki_to_items(markdown)
    assert result is not None
    assert len(result["items"]) >= 2
    assert result["formatted_summary"]


def test_parse_wiki_to_items_filters_noise():
    """Stock-code-dense lines are filtered."""
    markdown = (
        "## Test\n"
        "- 000001.SZ 000002.SZ 000003.SZ all codes\n"
        "- This is a normal content description with actual meaning\n"
    )
    result = parse_wiki_to_items(markdown)
    assert result is not None
    for item in result["items"]:
        assert "all codes" not in item


def test_parse_wiki_to_items_empty_on_blank():
    assert parse_wiki_to_items("") is None
    assert parse_wiki_to_items("   ") is None
    assert parse_wiki_to_items(None) is None


def test_generate_important_report_dry_run(monkeypatch, tmp_path):
    wiki_dir = tmp_path / "wiki"
    wiki_dir.mkdir()
    (wiki_dir / "2026-06-04.md").write_text(
        "---\ntitle: test\n---\n## Section\n### Item 1\n- Normal content item\n",
        encoding="utf-8",
    )

    import skills.rainevo.scripts.daily_info_important_report as mod
    monkeypatch.setattr(mod, "DAILY_INFO_WIKI_DIR", wiki_dir)
    monkeypatch.setattr(mod, "DAILY_NEWS_IMPORTANT_DIR", tmp_path / "output")

    result = generate_important_report("2026-06-04", dry_run=True)
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["item_count"] >= 1


def test_generate_important_report_missing_wiki():
    result = generate_important_report("1970-01-01", dry_run=True)
    assert result["ok"] is False


def test_generate_important_report_writes_json(monkeypatch, tmp_path):
    wiki_dir = tmp_path / "wiki"
    wiki_dir.mkdir()
    (wiki_dir / "2026-06-04.md").write_text(
        "---\ntitle: test\n---\n## Section\n### Test Item\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "output"
    import skills.rainevo.scripts.daily_info_important_report as mod
    monkeypatch.setattr(mod, "DAILY_INFO_WIKI_DIR", wiki_dir)
    monkeypatch.setattr(mod, "DAILY_NEWS_IMPORTANT_DIR", out_dir)

    result = generate_important_report("2026-06-04", dry_run=False)
    assert result["ok"] is True
    json_path = out_dir / "2026-06-04.json"
    assert json_path.exists()

    data = json.loads(json_path.read_text())
    assert data["date"] == "2026-06-04"
    assert "generated_at" in data
    assert "source" in data
    assert isinstance(data["summary_items"], list)
    assert isinstance(data["formatted_summary"], str)
