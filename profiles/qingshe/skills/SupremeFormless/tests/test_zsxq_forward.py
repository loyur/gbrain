from __future__ import annotations

import json
from pathlib import Path

import pytest

from skills.SupremeFormless.scripts.crawling import forward_zsjx_to_huben as forwarder

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]


class DummyConn:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self

    def execute(self, *args, **kwargs):
        return None

    def commit(self):
        return None


class AllowLimiter:
    def __init__(self):
        self.posts: list[str] = []

    def can_post(self, source="unknown", **_kwargs):
        return True, None

    def record_post(self, source="unknown", **_kwargs):
        self.posts.append(source)


class BlockLimiter(AllowLimiter):
    def can_post(self, source="unknown", **_kwargs):
        return False, "browser_interval: 3s remaining"


def _zsxq_record(record_id: int) -> forwarder.ZsxqForwardRecord:
    return forwarder.ZsxqForwardRecord(
        db_id=record_id,
        msg_id=f"topic-{record_id}",
        group_name="基业长青",
        title=f"标题{record_id}",
        content=f"正文{record_id}",
        images="[]",
        stock_codes="[]",
        stock_names="[]",
        extended_fields="{}",
        pub_date="2026-05-17 20:00:00",
    )


def _jiuyan_post(post_id: int) -> forwarder.JiuyanPost:
    return forwarder.JiuyanPost(
        msg_id=f"jiuyan:{post_id}",
        title=f"标题{post_id}",
        content=f"正文{post_id}",
        url=f"https://example.com/{post_id}",
        pub_date="2026-05-17 20:00:00",
    )


def test_clean_zsxq_text_decodes_hashtag_entity():
    raw = '<e type="hashtag" title="%23%E4%B8%AA%E8%82%A1%23" />正文<br>下一行'

    assert forwarder.clean_zsxq_text(raw) == "#个股#正文\n下一行"


def test_clean_zsxq_db_text_decodes_percent_encoded_title():
    raw = "%23%E5%AE%9E%E6%97%B6%E8%B5%84%E8%AE%AF%23%20%E4%B8%9C%E6%96%B9%E8%B4%A2%E5%AF%8C"

    assert forwarder.clean_zsxq_db_text(raw) == "#实时资讯# 东方财富"


def test_build_forward_text_uses_body_only():
    topic = forwarder.ForwardTopic(
        topic_id="123",
        content="正文",
        title="标题",
        topic_type="talk",
        create_time="2026-05-15T09:22:35.013+0800",
        owner_name="作者",
        image_urls=(),
        has_files=False,
        has_audio=False,
    )

    text = forwarder.build_zsxq_forward_text(topic, max_chars=1000)

    assert text == "正文"
    assert not text.startswith("##")
    assert "基业长青" not in text
    assert "作者" not in text
    assert "原帖 ID" not in text


def test_build_forward_text_includes_attachment_summary():
    topic = forwarder.ForwardTopic(
        topic_id="123",
        content="正文",
        title="标题",
        topic_type="talk",
        create_time="",
        owner_name="",
        image_urls=("https://example.com/1.jpg", "https://example.com/2.jpg"),
        has_files=True,
        has_audio=False,
    )

    text = forwarder.build_zsxq_forward_text(topic, max_chars=1000)

    assert "图片 2 张" not in text
    assert "含附件" not in text
    assert text == "正文"
    assert "基业长青" not in text


def test_build_forward_text_truncates_without_metadata_footer():
    topic = forwarder.ForwardTopic(
        topic_id="123",
        content="正文" * 100,
        title="标题",
        topic_type="talk",
        create_time="",
        owner_name="",
        image_urls=(),
        has_files=False,
        has_audio=False,
    )

    text = forwarder.build_zsxq_forward_text(topic, max_chars=120)

    assert "（原帖较长，已截断）" not in text
    assert "原帖 ID" not in text
    assert len(text) <= 120
    assert text.startswith("正文")


def test_build_plain_forward_text_uses_content_only():
    text = forwarder.build_plain_forward_text(
        "标题",
        "正文\n\n第二段",
        max_chars=1000,
    )

    assert text == "正文\n\n第二段"
    assert "标题" not in text
    assert "来源" not in text
    assert "2026-05-17" not in text





def test_build_zsxq_db_forward_text_can_use_27b_cleanup(monkeypatch):
    record = forwarder.ZsxqForwardRecord(
        db_id=1,
        msg_id="topic-1",
        group_name="基业长青",
        title="标题",
        content="正文<br>下一行",
        images="[]",
        stock_codes="[]",
        stock_names="[]",
        extended_fields="{}",
        pub_date="2026-05-17 20:00:00",
    )
    calls = []

    def fake_cleanup(text, *, source_name="", enable_27b=False):
        calls.append((text, source_name, enable_27b))
        return "正文\n下一行", {"backend": "27b", "input_chars": len(text), "output_chars": 5}

    monkeypatch.setattr(forwarder, "clean_text_for_forwarding", fake_cleanup)

    text = forwarder.build_zsxq_db_forward_text(record, enable_27b_cleanup=True)

    assert text == "正文\n下一行"
    assert calls[0][1] == "zsxq_forward:topic-1"
    assert calls[0][2] is True


def test_strip_stock_tags_removes_only_known_stock_tags():
    text = "#易点天下# 正文 #实时资讯# $301171.SZ$ $其他$"

    cleaned = forwarder.strip_stock_tags(
        text,
        stock_codes=["301171.SZ"],
        stock_names=["易点天下"],
    )

    assert cleaned == "正文 #实时资讯# $其他$"


def test_extract_topic_id_handles_nested_topic_payload():
    result = {"success": True, "topic": {"topic_id": "topic-123"}}

    assert forwarder._extract_topic_id(result) == "topic-123"


def test_zsxq_dry_run_reports_db_queue_records(monkeypatch):
    record = forwarder.ZsxqForwardRecord(
        db_id=1,
        msg_id="topic-1",
        group_name="基业长青",
        title="%E6%A0%87%E9%A2%98",
        content="正文",
        images="[]",
        stock_codes='["000001"]',
        stock_names='["平安银行"]',
        extended_fields="{}",
        pub_date="2026-05-17 20:00:00",
    )
    monkeypatch.setattr(forwarder.shutil, "which", lambda _: "/bin/echo")
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **_: [record])

    args = forwarder.build_parser().parse_args(["--dry-run"])
    summary = forwarder.forward_zsxq(args)

    assert summary["queued"] == 1
    assert summary["records"][0] == {
        "db_id": 1,
        "msg_id": "topic-1",
        "group_name": "基业长青",
        "title": "标题",
        "pub_date": "2026-05-17 20:00:00",
    }


def test_zsxq_replay_window_flag_is_explicit(monkeypatch):
    calls = []
    monkeypatch.setattr(forwarder.shutil, "which", lambda _: "/bin/echo")
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **kwargs: calls.append(kwargs) or [])

    args = forwarder.build_parser().parse_args(
        ["--dry-run", "--created-since-date", "2026-05-30", "--use-pub-date-window"]
    )
    summary = forwarder.forward_zsxq(args)

    assert summary["queued"] == 0
    assert calls[0]["created_since_date"] == "2026-05-30"
    assert calls[0]["use_pub_date_window"] is True


def test_parser_defaults():
    args = forwarder.build_parser().parse_args([])
    assert args.browser_timeout == 180
    assert args.post_delay_seconds == 5.0
    assert not hasattr(args, 'post_backend')
    assert not hasattr(args, 'browser_after_429')
    assert not hasattr(args, 'zsxq_cli')
    assert not hasattr(args, 'include_images')


def test_apply_zsxq_browser_cookie_uses_jinfutou_cookie_file(monkeypatch, tmp_path):
    cookie_path = tmp_path / "zsxq_cookies.json"
    cookie_path.write_text(
        json.dumps({"zsxq_access_token": "fake-token", "domain": ".zsxq.com"}),
        encoding="utf-8",
    )
    added = []

    class DummyContext:
        def add_cookies(self, cookies):
            added.extend(cookies)

    monkeypatch.setattr(forwarder, "ZSXQ_COOKIE_PATH", cookie_path)

    assert forwarder._apply_zsxq_browser_cookie(DummyContext()) is True
    assert {cookie["domain"] for cookie in added} == {".zsxq.com", "wx.zsxq.com", "api.zsxq.com"}
    assert all(cookie["name"] == "zsxq_access_token" for cookie in added)
    assert all(cookie["value"] == "fake-token" for cookie in added)


def test_browser_join_paywall_detection_saves_debug_artifacts(monkeypatch, tmp_path):
    class DummyLocator:
        def __init__(self, count):
            self._count = count

        def count(self):
            return self._count

    class DummyPage:
        url = "https://wx.zsxq.com/group/48884148284128"

        def __init__(self):
            self.locator_calls = []

        def locator(self, selector):
            self.locator_calls.append(selector)
            return DummyLocator(0)

        def inner_text(self, selector, timeout=None):
            assert selector == "body"
            return "￥500 加入星球\n加入星球后可查看全部 3w+ 主题"

        def screenshot(self, path, full_page=True):
            Path(path).write_bytes(b"fake-png")

    monkeypatch.setattr(forwarder, "WORKSPACE_ROOT", tmp_path)
    page = DummyPage()
    counts = forwarder._browser_selector_counts(page)

    assert forwarder._is_browser_join_paywall(page.inner_text("body"), counts, membership_ok=True) is True

    artifacts = forwarder._save_browser_debug_artifacts(
        page,
        reason="join_paywall_instead_of_writable_group",
        target_group_id="48884148284128",
    )

    artifact_dir = Path(artifacts["dir"])
    assert artifact_dir.is_dir()
    assert (artifact_dir / "body_text.txt").read_text(encoding="utf-8").startswith("￥500 加入星球")
    assert json.loads((artifact_dir / "selector_counts.json").read_text(encoding="utf-8"))["textarea"] == 0
    assert (artifact_dir / "screenshot.png").read_bytes() == b"fake-png"

class FakeBrowserSession:
    """Fake BrowserSession for tests — tracks post() calls."""

    def __init__(self, *, target_group_id="48884148284128", timeout=180):
        self._target_group_id = target_group_id
        self.calls: list[dict] = []
        self._post_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, text=""):
        self.calls.append({"text": text})
        self._post_count += 1
        return {"topic_id": f"b-{self._post_count}", "backend": "browser"}

    @property
    def post_count(self):
        return self._post_count


def test_forward_zsxq_browser_backend(monkeypatch):
    import psycopg

    record = _zsxq_record(1)
    limiter = AllowLimiter()
    marked = []
    session = FakeBrowserSession()

    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: DummyConn())
    monkeypatch.setattr(forwarder, "get_rate_limiter", lambda: limiter)
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **_: [record])
    monkeypatch.setattr(forwarder, "BrowserSession", lambda **_: session)
    monkeypatch.setattr(forwarder, "mark_zsxq_forwarded", lambda _conn, db_id, topic_id, **_: marked.append((db_id, topic_id)))

    args = forwarder.build_parser().parse_args(
        ["--max-forward-per-run", "1", "--post-delay-seconds", "0"]
    )
    summary = forwarder.forward_zsxq(args)

    assert summary["status"] == "success"
    assert summary["forwarded"] == 1
    assert session.calls[0]["text"] == "正文1"
    assert marked == [(1, "b-1")]

def test_forward_zsxq_browser_failure_on_remaining_stops_queue(monkeypatch):
    import psycopg

    records = [_zsxq_record(1), _zsxq_record(2), _zsxq_record(3)]
    limiter = AllowLimiter()
    marked = []
    failed = []
    post_count = 0

    class FailOnSecond(FakeBrowserSession):
        def post(self, text=""):
            nonlocal post_count
            post_count += 1
            self.calls.append({"text": text})
            if post_count == 2:
                raise forwarder.BrowserFallbackError("publish blocked")
            self._post_count += 1
            return {"topic_id": f"b-{self._post_count}", "backend": "browser"}

    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: DummyConn())
    monkeypatch.setattr(forwarder, "get_rate_limiter", lambda: limiter)
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **_: records)
    monkeypatch.setattr(forwarder, "BrowserSession", lambda **_: FailOnSecond())
    monkeypatch.setattr(forwarder, "mark_zsxq_forwarded", lambda _conn, db_id, topic_id, **_: marked.append((db_id, topic_id)))
    monkeypatch.setattr(forwarder, "mark_zsxq_forward_failed", lambda _conn, db_id, error: failed.append((db_id, error)))

    args = forwarder.build_parser().parse_args(
        ["--max-forward-per-run", "3", "--post-delay-seconds", "0"]
    )
    summary = forwarder.forward_zsxq(args)

    assert summary["status"] == "partial_failure"
    # BrowserFallbackError now triggers continue (not break), so record 3 is attempted
    # after record 2 fails: records 1 and 3 succeed, record 2 fails.
    assert summary["forwarded"] == 2
    assert marked == [(1, "b-1"), (3, "b-2")]
    assert failed[0][0] == 2
    assert summary["errors"][0]["db_id"] == 2


def test_forward_zsxq_browser_consecutive_errors_break(monkeypatch):
    """Consecutive 3 BrowserFallbackErrors should stop the run, preventing waste on a degraded session."""
    import psycopg

    records = [_zsxq_record(i) for i in range(1, 6)]  # 5 records
    limiter = AllowLimiter()
    marked = []
    failed = []

    class AlwaysFail(FakeBrowserSession):
        def post(self, text=""):
            self.calls.append({"text": text})
            raise forwarder.BrowserFallbackError("editor not found")

    monkeypatch.setattr(psycopg, "connect", lambda *_, **__: DummyConn())
    monkeypatch.setattr(forwarder, "get_rate_limiter", lambda: limiter)
    monkeypatch.setattr(forwarder, "fetch_new_zsxq_forwards", lambda **_: records)
    monkeypatch.setattr(forwarder, "BrowserSession", lambda **_: AlwaysFail())
    monkeypatch.setattr(forwarder, "mark_zsxq_forwarded", lambda _conn, db_id, topic_id, **_: marked.append((db_id, topic_id)))
    monkeypatch.setattr(forwarder, "mark_zsxq_forward_failed", lambda _conn, db_id, error: failed.append((db_id, error)))

    args = forwarder.build_parser().parse_args(
        ["--max-forward-per-run", "5", "--post-delay-seconds", "0"]
    )
    summary = forwarder.forward_zsxq(args)

    assert summary["status"] == "failure"
    assert summary["forwarded"] == 0
    # Should stop after 3 consecutive failures, not try all 5
    assert len(failed) == 3
    assert [f[0] for f in failed] == [1, 2, 3]
    assert len(summary["errors"]) == 3



def test_forward_jiuyan_browser_backend(monkeypatch):
    post = _jiuyan_post(1)
    limiter = AllowLimiter()
    marked = []
    session = FakeBrowserSession()

    monkeypatch.setattr(forwarder, "get_rate_limiter", lambda: limiter)
    monkeypatch.setattr(forwarder, "fetch_new_jiuyan", lambda limit, **_: [post])
    monkeypatch.setattr(forwarder, "BrowserSession", lambda **_: session)
    monkeypatch.setattr(forwarder, "mark_jiuyan_forwarded", lambda msg_id: marked.append(msg_id))

    args = forwarder.build_parser().parse_args(
        ["--skip-zsxq", "--jiuyan-limit", "1", "--jiuyan-delay-seconds", "0"]
    )
    summary = forwarder.forward_jiuyan(args)

    assert summary["status"] == "success"
    assert summary["forwarded"] == 1
    assert session.calls[0]["text"] == "正文1"
    assert marked == ["jiuyan:1"]


def test_forward_jiuyan_browser_consecutive_errors_break(monkeypatch):
    """Consecutive 3 BrowserFallbackErrors should stop the jiuyan run."""
    posts = [_jiuyan_post(i) for i in range(1, 6)]  # 5 posts
    limiter = AllowLimiter()
    marked = []
    post_count = 0

    class AlwaysFail(FakeBrowserSession):
        def post(self, text=""):
            nonlocal post_count
            post_count += 1
            self.calls.append({"text": text})
            raise forwarder.BrowserFallbackError("editor not found")

    monkeypatch.setattr(forwarder, "get_rate_limiter", lambda: limiter)
    monkeypatch.setattr(forwarder, "fetch_new_jiuyan", lambda limit, **_: posts)
    monkeypatch.setattr(forwarder, "BrowserSession", lambda **_: AlwaysFail())
    monkeypatch.setattr(forwarder, "mark_jiuyan_forwarded", lambda msg_id: marked.append(msg_id))

    args = forwarder.build_parser().parse_args(
        ["--skip-zsxq", "--jiuyan-limit", "5", "--jiuyan-delay-seconds", "0"]
    )
    summary = forwarder.forward_jiuyan(args)

    assert summary["status"] == "failure"
    assert summary["forwarded"] == 0
    assert post_count == 3  # stopped after 3 consecutive failures
    assert len(summary["errors"]) == 3



def test_jiuyan_replay_window_flag_is_explicit(monkeypatch):
    calls = []
    monkeypatch.setattr(forwarder, "fetch_new_jiuyan", lambda limit, **kwargs: calls.append((limit, kwargs)) or [])

    args = forwarder.build_parser().parse_args(
        ["--skip-zsxq", "--dry-run", "--jiuyan-limit", "2", "--created-since-date", "2026-05-30", "--use-pub-date-window"]
    )
    summary = forwarder.forward_jiuyan(args)

    assert summary["fetched"] == 0
    assert calls[0] == (
        2,
        {"created_since_date": "2026-05-30", "use_pub_date_window": True},
    )





def test_forward_cron_jobs_are_registered():
    data = json.loads((Path.home() / ".hermes" / "cron" / "jobs.json").read_text(encoding="utf-8"))
    jobs = {item.get("id"): item for item in data.get("jobs", [])}

    regular = jobs["huben-forward-regular"]
    final = jobs["huben-forward-final"]

    assert regular["enabled"] is True
    assert regular["schedule"] == {"kind": "cron", "expr": "0 7-21/2 * * *", "tz": "Asia/Shanghai"}
    assert "FORWARD_ZSXQ_LIMIT=25" in regular["payload"]["message"]
    assert "run_forward_zsjx.sh" in regular["payload"]["message"]
    assert regular["delivery"]["mode"] == "announce"
    assert regular["delivery"]["channel"] == "openclaw-weixin"

    assert final["enabled"] is True
    assert final["schedule"] == {"kind": "cron", "expr": "0 23 * * *", "tz": "Asia/Shanghai"}
    assert "FORWARD_DRAIN_ALL=1" in final["payload"]["message"]
    assert "run_forward_zsjx.sh" in final["payload"]["message"]
    assert final["delivery"]["mode"] == "announce"
    assert final["delivery"]["channel"] == "openclaw-weixin"
