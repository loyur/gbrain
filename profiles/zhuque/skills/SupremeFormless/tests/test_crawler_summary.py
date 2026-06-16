from __future__ import annotations

from pathlib import Path

from skills.SupremeFormless.scripts.crawling import send_crawler_summary as summary


def test_extract_items_reads_pretty_json_with_items_found(tmp_path: Path) -> None:
    log = tmp_path / "jinfutou.log"
    log.write_text(
        """
金斧头爬虫
{
  "status": "success",
  "items_found": 6,
  "items_saved": 3,
  "items_skipped": 3,
  "items_failed": 0
}
""",
        encoding="utf-8",
    )

    assert summary.extract_items(str(log)) == {
        "crawled": 6,
        "saved": 3,
        "failed": 0,
        "status": "success",
    }


def test_extract_items_totals_forward_nested_summary(tmp_path: Path) -> None:
    log = tmp_path / "forward.log"
    log.write_text(
        """
{
  "status": "success",
  "zsxq": {"status": "success", "fetched": 20, "new": 0, "forwarded": 0},
  "jiuyan": {"status": "success", "fetched": 20, "new": 20, "forwarded": 20}
}
""",
        encoding="utf-8",
    )

    items = summary.extract_items(str(log))

    assert items["status"] == "success"
    assert items["crawled"] == 40
    assert items["saved"] == 20
    assert items["failed"] == 0


def test_extract_items_totals_forward_nested_multi_source_counts(tmp_path: Path) -> None:
    log = tmp_path / "forward_multi.log"
    log.write_text(
        """
{
  "status": "success",
  "zsxq": {
    "status": "success",
    "fetched": {"15285211418852": 20, "28851184124151": 6},
    "new": 3,
    "forwarded": 2
  },
  "jiuyan": {"status": "success", "fetched": 20, "new": 20, "forwarded": 20}
}
""",
        encoding="utf-8",
    )

    items = summary.extract_items(str(log))

    assert items["status"] == "success"
    assert items["crawled"] == 46
    assert items["saved"] == 22
    assert items["failed"] == 0


def test_build_summary_treats_ok_and_skipped_as_non_failures() -> None:
    text = summary.build_summary_text(
        [
            {"label": "jinfutou_zsxq", "status": "ok", "duration": "12", "items": {"crawled": 6, "saved": 3}},
            {"label": "xueqiu", "status": "skipped", "duration": "0", "items": {"crawled": 0, "saved": 0}},
        ]
    )

    assert "✅ ok" in text
    assert "⏭️ skipped" in text
    assert "个子任务失败" not in text
    assert "共获取 6 条，新增 3 条" in text
