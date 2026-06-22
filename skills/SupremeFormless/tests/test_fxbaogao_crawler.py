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



def test_normalize_pub_ts_handles_seconds_and_milliseconds():
    assert fxbaogao._normalize_pub_ts(1_772_000_000) == 1_772_000_000
    assert fxbaogao._normalize_pub_ts(1_772_000_000_123) == 1_772_000_000
    assert fxbaogao._normalize_pub_ts("1772000000123") == 1_772_000_000
    assert fxbaogao._normalize_pub_ts(None) is None


def test_is_recent_24h_boundaries():
    now = 1_772_000_000
    assert fxbaogao._is_recent_24h(now - 86340, now) is True
    assert fxbaogao._is_recent_24h(now - 86400, now) is True
    assert fxbaogao._is_recent_24h(now - 86401, now) is False
    assert fxbaogao._is_recent_24h(now + 1, now) is False


def test_fetch_report_list_cli_dedup_recent_24h_and_matched_keywords(monkeypatch):
    now = 1_772_000_000

    responses = {
        "AI": {
            "code": 0,
            "data": [
                {"reportId": 101, "pubTime": now - 60, "title": "AI 近"},
                {"reportId": 102, "pubTime": now - 86401, "title": "AI 旧"},
            ],
        },
        "人工智能": {
            "code": 0,
            "data": [
                {"reportId": 101, "pubTime": now - 30, "title": "AI 近 duplicate"},
                {"reportId": 103, "pubTime": (now - 3600) * 1000, "title": "毫秒近"},
                {"reportId": 104, "pubTime": now + 1, "title": "未来"},
            ],
        },
    }

    def fake_run_cli(args, timeout=fxbaogao.CLI_TIMEOUT):
        assert args[0] == "search"
        assert "--time" in args and "last1day" in args
        return responses[args[1]]

    monkeypatch.setattr(fxbaogao, "_run_cli", fake_run_cli)

    reports, stats = fxbaogao._fetch_report_list_cli(["AI", "人工智能"], limit=50, now_ts=now)

    assert stats == {"raw": 5, "recent_24h": 3, "deduped": 2}
    assert [r["reportId"] for r in reports] == [101, 103]
    assert reports[0]["matched_keywords"] == ["AI", "人工智能"]
    assert reports[1]["matched_keywords"] == ["人工智能"]
    assert reports[1]["pubTime"] == now - 3600
