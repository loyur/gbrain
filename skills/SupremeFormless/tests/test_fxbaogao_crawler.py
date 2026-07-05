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


def test_cst_window_and_in_window_boundaries():
    """CST window produces aligned timestamps; _in_cst_window filters correctly."""
    start, end = fxbaogao._cst_window_ts(window_days=1)
    assert end > start
    assert (end - start) <= 86400 * 2  # at most ~2 days span
    # inside window
    assert fxbaogao._in_cst_window(start, start, end) is True
    assert fxbaogao._in_cst_window(end, start, end) is True
    assert fxbaogao._in_cst_window((start + end) // 2, start, end) is True
    # outside window
    assert fxbaogao._in_cst_window(start - 1, start, end) is False
    assert fxbaogao._in_cst_window(end + 1, start, end) is False
    assert fxbaogao._in_cst_window(None, start, end) is False


def test_fetch_report_list_cli_cst_window_and_dedup(monkeypatch):
    """_fetch_report_list_cli filters by CST window and deduplicates by reportId."""
    now = 1_772_000_000
    start_ts = now - 86400  # yesterday
    end_ts = now  # today
    window_reports = {
        "AI": {
            "code": 0,
            "data": [
                {"reportId": 101, "pubTime": now - 60, "title": "AI 近"},
                {"reportId": 102, "pubTime": now - 86401, "title": "AI 旧"},
            ],
        },
    }

    def fake_run_cli(args, timeout=fxbaogao.CLI_TIMEOUT):
        kw = args[1]
        if kw in window_reports:
            return window_reports[kw]
        return {"code": 0, "data": []}

    monkeypatch.setattr(fxbaogao, "_run_cli", fake_run_cli)
    monkeypatch.setattr(fxbaogao, "_cst_window_ts", lambda window_days=1: (start_ts, end_ts))
    monkeypatch.setattr(fxbaogao, "EMPTY_SEARCH_ENABLED", False)
    monkeypatch.setattr(fxbaogao, "ORG_POLL_NAMES", [])
    monkeypatch.setattr(fxbaogao, "SUPPLEMENT_KEYWORDS", ["AI"])

    reports, stats = fxbaogao._fetch_report_list_cli(window_days=1)

    assert stats["keyword_unique"] == 1  # only reportId 101 passes CST window
    assert [r["reportId"] for r in reports] == [101]
    assert reports[0]["matched_keywords"] == ["AI"]

