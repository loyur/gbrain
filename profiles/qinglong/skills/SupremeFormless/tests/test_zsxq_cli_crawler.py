from __future__ import annotations

from skills.SupremeFormless.data.crawlers import zsxq_cli_crawler as zsxq


def test_redact_secrets_masks_mcp_api_key_in_urls():
    text = "POST https://mcp.zsxq.com/topic/mcp?api_key=secret123&x=1"

    redacted = zsxq._redact_secrets(text)

    assert "secret123" not in redacted
    assert "api_key=<redacted>" in redacted


def test_zsxq_status_record_distinguishes_no_new_from_empty():
    status, items, error, note = zsxq._status_record_from_result(
        {"status": "success", "items_crawled": 20, "items_saved": 0, "note": "all existing"}
    )

    assert status == "success_no_new"
    assert items == 20
    assert error is None
    assert note == "all existing"

    status, items, error, note = zsxq._status_record_from_result(
        {"status": "success", "items_crawled": 0, "items_saved": 0}
    )

    assert status == "empty"
    assert items == 0
    assert error is None
    assert "无可处理数据" in note


def test_zsxq_status_update_is_skipped_for_dry_run(monkeypatch):
    calls = []
    monkeypatch.setattr(zsxq, "update_crawler_status", lambda *args, **kwargs: calls.append((args, kwargs)))

    zsxq._update_crawler_status_from_result({"status": "success", "items_crawled": 1}, dry_run=True)

    assert calls == []
