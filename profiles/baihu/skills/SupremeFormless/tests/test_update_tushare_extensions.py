from __future__ import annotations

from skills.SupremeFormless.data.pipeline import update_tushare


def test_sanitize_postgres_text_removes_nul_from_nested_payload():
    payload = {
        "name\x00": "题材\x00名称",
        "items": ["个股\x00", ("行业\x00",)],
    }

    assert update_tushare._sanitize_postgres_text(payload) == {
        "name": "题材名称",
        "items": ["个股", ("行业",)],
    }
