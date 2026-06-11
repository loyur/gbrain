from __future__ import annotations

import asyncio
from datetime import datetime

from skills.SupremeFormless.data.crawlers import jiuyan_crawler as jiuyan


def test_jiuyan_post_api_uses_instance_rate_limiter(monkeypatch):
    crawler = jiuyan.JiuYanCrawler()
    calls = {"waits": 0, "delays": 0}

    class DummyLimiter:
        async def async_wait(self):
            calls["waits"] += 1

    async def fake_delay(*args, **kwargs):
        calls["delays"] += 1

    async def fake_post(endpoint, payload, *, referer="", client=None):
        return {"ok": True}

    monkeypatch.setattr(crawler, "_rate_limiter", DummyLimiter())
    monkeypatch.setattr(jiuyan, "async_random_delay", fake_delay)
    monkeypatch.setattr(jiuyan, "_post_jiuyan_api", fake_post)

    result = asyncio.run(crawler._post_api("/api/v1/article/detail", {"article_id": "1"}))

    assert result == {"ok": True}
    assert calls == {"waits": 1, "delays": 1}


def test_jiuyan_redirect_kwargs_are_curl_cffi_compatible():
    crawler = jiuyan.JiuYanCrawler()

    assert crawler._normalize_redirect_kwargs({"follow_redirects": True}) == {"allow_redirects": True}
    assert crawler._normalize_redirect_kwargs({"follow_redirects": True, "allow_redirects": False}) == {
        "allow_redirects": False,
    }


def test_jiuyan_public_pages_use_direct_connection():
    crawler = jiuyan.JiuYanCrawler()

    assert crawler._public_page_proxy() is None


def test_jiuyan_content_hash_duplicate_rolls_back_savepoint(monkeypatch):
    crawler = jiuyan.JiuYanCrawler()
    monkeypatch.setattr(jiuyan, "preprocess_news_item", lambda *args, **kwargs: None)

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
                raise RuntimeError(jiuyan.CONTENT_HASH_UNIQUE_MARKER)

        def fetchone(self):
            return None

    class FakeConn:
        def __init__(self):
            self.cur = FakeCursor()

        def cursor(self):
            return self.cur

    conn = FakeConn()
    article = {
        "article_id": "abc",
        "title": "重复内容",
        "content_text": "正文",
        "create_time": datetime(2026, 5, 28),
        "stock_list": [],
    }

    assert crawler._save_news_with_conn(conn, article) is False
    joined_sql = "\n".join(conn.cur.sqls)
    assert "SAVEPOINT jiuyan_news_insert" in joined_sql
    assert "ROLLBACK TO SAVEPOINT jiuyan_news_insert" in joined_sql
    assert "RELEASE SAVEPOINT jiuyan_news_insert" in joined_sql


def test_jiuyan_status_record_marks_partial_success_degraded():
    result = {
        "status": "success",
        "items_crawled": 2,
        "articles_found": 10,
        "articles_processed": 3,
        "ssr_page_failures": ["/plan"],
        "api_403_count": 1,
        "api_circuit_open": True,
    }

    status, items, error, note = jiuyan._status_record_from_result(result)

    assert status == "degraded"
    assert items == 2
    assert error is None
    assert "found=10" in note


def test_jiuyan_status_record_marks_zero_with_failures_error():
    result = {
        "status": "success",
        "items_crawled": 0,
        "articles_found": 0,
        "ssr_page_failures": ["/plan"],
    }

    status, items, error, note = jiuyan._status_record_from_result(result)

    assert status == "error"
    assert items == 0
    assert "列表/API" in error
    assert "ssr_failures=1" in note


def test_jiuyan_extract_detail_handles_escaped_quotes_and_stock_list_nuxt():
    html = r'''
    <html>
      <body>
        <script>
          window.__NUXT__={
            data:[{
              article_id:"987654",
              title:"带\"引号\"的标题",
              create_time:"2026-05-30 09:30:00",
              content:"<p>正文含有\"转义引号\"和&nbsp;股票</p>",
              stock_list:[{name:"长江电力",code:"sh600900"}],
              user:{nickname:"研究员"}
            }]
          };
        </script>
      </body>
    </html>
    '''

    detail = jiuyan._extract_detail_from_html(
        html,
        "987654",
        "https://www.jiuyangongshe.com/a/987654",
    )

    assert detail is not None
    assert detail["article_id"] == "987654"
    assert detail["title"] == '带"引号"的标题'
    assert detail["content_text"] == '正文含有"转义引号"和 股票'
    assert detail["stock_list"] == [{"name": "长江电力", "code": "sh600900"}]
