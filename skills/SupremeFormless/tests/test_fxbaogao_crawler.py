from __future__ import annotations

from datetime import datetime

from skills.SupremeFormless.data.crawlers import fxbaogao_crawler as fxbaogao


def test_sanitize_postgres_text_removes_nul_from_nested_payload():
    payload = {
        "title": "研报\x00标题",
        "items": ["正\x00文", {"summary": "\x00摘要"}],
        "score": 3,
        "missing": None,
    }

    assert fxbaogao._sanitize_postgres_text(payload) == {
        "title": "研报标题",
        "items": ["正文", {"summary": "摘要"}],
        "score": 3,
        "missing": None,
    }


def test_fxbaogao_content_hash_duplicate_rolls_back_savepoint(monkeypatch):
    monkeypatch.setattr(fxbaogao, "preprocess_news_item", lambda *args, **kwargs: None)

    class FakeCursor:
        def __init__(self):
            self.sqls = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, params=None):
            self.sqls.append(str(sql))
            if "INSERT INTO news_data" in str(sql):
                raise RuntimeError(fxbaogao.CONTENT_HASH_UNIQUE_MARKER)

        def fetchone(self):
            return None

    class FakeConn:
        def __init__(self):
            self.cur = FakeCursor()

        def cursor(self):
            return self.cur

    conn = FakeConn()
    report = {
        "docId": 123,
        "title": "重复研报",
        "pubTime": int(datetime(2026, 5, 28).timestamp()),
        "orgName": "机构",
        "industryName": "行业",
    }
    detail = {"content": "正文", "summary_html": ""}

    assert fxbaogao._save_report(conn, report, detail) is False
    joined_sql = "\n".join(conn.cur.sqls)
    assert "SAVEPOINT fxbaogao_news_insert" in joined_sql
    assert "ROLLBACK TO SAVEPOINT fxbaogao_news_insert" in joined_sql
    assert "RELEASE SAVEPOINT fxbaogao_news_insert" in joined_sql
