from __future__ import annotations

import sys
import types

from skills.SupremeFormless.data.crawlers import zsxq_jinfutou_browser_crawler as crawler


def test_jinfutou_imports_deduped_topics_with_zsxq_importer(monkeypatch):
    calls = []

    class FakeImporter:
        def __init__(self, group_id, *, group_name="", early_exit_threshold=0, skip_preprocess=False, process_attachments=False):
            self.group_id = group_id
            self.group_name = group_name
            self.early_exit_threshold = early_exit_threshold
            self.skip_preprocess = skip_preprocess
            self.process_attachments = process_attachments

        def import_topics(self, topics, *, skip_existing=True, group_name=None):
            calls.append(
                {
                    "group_id": self.group_id,
                    "group_name": group_name,
                    "skip_existing": skip_existing,
                    "topics": list(topics),
                    "early_exit_threshold": self.early_exit_threshold,
                }
            )
            return {"fetched": len(topics), "saved": len(topics), "updated": 0, "skipped": 0, "failed": 0}

    monkeypatch.setattr(crawler, "ZsxqImporter", FakeImporter)

    selected, duplicates = crawler._dedupe_topics(
        [
            {"topic_id": "1", "talk": {"text": "alpha"}},
            {"topic_id": "1", "talk": {"text": "alpha duplicate"}},
            {"id": "2", "content": "bravo"},
        ],
        limit=10,
    )
    stats = crawler._import_topics_to_news_data(selected)

    assert duplicates == 1
    assert stats["saved"] == 2
    assert calls == [
        {
            "group_id": crawler.GROUP_ID,
            "group_name": crawler.GROUP_NAME,
            "skip_existing": True,
            "topics": [{"topic_id": "1", "talk": {"text": "alpha"}}, {"id": "2", "content": "bravo"}],
            "early_exit_threshold": crawler.CONSECUTIVE_STOP,
        }
    ]


def test_jinfutou_default_sources_include_short_info():
    assert crawler.ZSXQ_SOURCES == [
        {"id": "28851184124151", "name": "金斧头"},
        {"id": "48418411254128", "name": "短评&信息"},
    ]


def test_backfill_dsn_prefers_database_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://explicit")

    assert crawler._resolve_backfill_dsn() == "postgresql://explicit"


def test_backfill_dsn_falls_back_to_project_settings(monkeypatch):
    fake_settings = types.ModuleType("settings")
    fake_settings.load_project_env = lambda: None
    fake_settings.get_db_url = lambda: "postgresql://from-settings"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setitem(sys.modules, "skills.SupremeFormless.core.settings", fake_settings)

    assert crawler._resolve_backfill_dsn() == "postgresql://from-settings"


def test_main_backfills_each_source_group(monkeypatch):
    crawled = []
    backfilled = []

    def fake_crawl_via_api(*, limit, dry_run, skip_preprocess, group_id, group_name):
        crawled.append((group_id, group_name, limit, dry_run, skip_preprocess))
        return {
            "status": "success",
            "mode": "http_api",
            "group_id": group_id,
            "group_name": group_name,
            "items_found": 1,
            "items_saved": 1,
            "items_skipped": 0,
            "items_failed": 0,
            "pages_fetched": 1,
        }

    def fake_backfill(*, limit, group_name):
        backfilled.append((group_name, limit))
        return 0

    monkeypatch.setattr(crawler, "_crawl_via_api", fake_crawl_via_api)
    monkeypatch.setattr(crawler, "_backfill_preprocess", fake_backfill)
    monkeypatch.setattr(crawler, "AUTO_BACKFILL_PREPROCESS", True)
    monkeypatch.setattr(crawler, "AUTO_BACKFILL_LIMIT", 7)
    monkeypatch.setattr(crawler.time, "sleep", lambda _seconds: None)

    assert crawler.main(["--limit", "3"]) == 0
    assert [item[1] for item in crawled] == ["金斧头", "短评&信息"]
    assert backfilled == [("金斧头", 7), ("短评&信息", 7)]


def test_backfill_mode_uses_requested_group_name(monkeypatch):
    calls = []

    def fake_backfill(*, limit, group_name):
        calls.append((limit, group_name))
        return 0

    monkeypatch.setattr(crawler, "_backfill_preprocess", fake_backfill)

    assert crawler.main(["--backfill-preprocess", "--group-id", "48418411254128", "--limit", "5"]) == 0
    assert calls == [(5, "短评&信息")]


def test_jinfutou_filters_realtime_research_schedule_and_attachments():
    topics = [
        {"topic_id": "keep", "talk": {"text": "正常正文，包含足够长度用于入库判断"}},
        {"topic_id": "realtime", "talk": {"text": "#实时资讯# 这类信息不需要抓取"}},
        {"topic_id": "research", "talk": {"text": "调研日程：今日会议安排"}},
        {"topic_id": "schedule", "type": "schedule", "talk": {"text": "公司调研"}},
        {"topic_id": "pdf", "talk": {"text": "报告附件", "files": [{"file_id": "f1", "name": "report.pdf"}]}},
        {"topic_id": "mp3", "talk": {"text": "音频附件", "files": [{"file_id": "f2", "name": "summary.mp3"}]}},
        {"topic_id": "docx", "talk": {"text": "文档附件", "files": [{"file_id": "f3", "name": "memo.docx"}]}},
    ]

    filtered, counts = crawler._filter_unwanted_topics(topics)

    assert [topic["topic_id"] for topic in filtered] == ["keep"]
    assert counts == {
        "schedule_filtered": 1,
        "text_marker_filtered": 2,
        "attachment_filtered": 3,
        "tag_filtered": 0,
    }


def test_jinfutou_filters_all_unwanted_tags():
    topics = [
        {"topic_id": f"tag-{idx}", "tags": [{"title": tag}], "talk": {"text": "普通正文"}}
        for idx, tag in enumerate(crawler.SKIP_TAG_KEYWORDS)
    ]
    topics.extend(
        [
            {"topic_id": "topic-tags", "topic_tags": [{"name": "卖方私信"}], "talk": {"text": "普通正文"}},
            {"topic_id": "tag-names", "tag_names": ["段子总结"], "talk": {"text": "普通正文"}},
            {"topic_id": "single-tag", "tags": "录音摘要", "talk": {"text": "普通正文"}},
            {"topic_id": "body-tags", "talk": {"text": "普通正文", "tags": [{"label": "金斧头涨幅榜"}]}},
            {
                "topic_id": "encoded-hashtag",
                "talk": {"text": '<e type="hashtag" title="%23%E6%97%A5%E7%A8%8B%E6%B1%87%E6%80%BB%23" />普通正文'},
            },
        ]
    )

    filtered, counts = crawler._filter_unwanted_topics(topics)

    assert filtered == []
    assert counts == {
        "schedule_filtered": 0,
        "text_marker_filtered": 0,
        "attachment_filtered": 0,
        "tag_filtered": len(crawler.SKIP_TAG_KEYWORDS) + 5,
    }


def test_jinfutou_selects_import_batch_after_filtering_realtime():
    topics = [
        {"topic_id": "realtime", "type": "talk", "talk": {"text": "#实时资讯# 这类信息不需要抓取"}},
        {"topic_id": "normal", "type": "talk", "talk": {"text": "正常正文，应该进入本次导入"}},
    ]

    selected, duplicates, counts, eligible_found = crawler._select_import_topics(topics, limit=1)

    assert [topic["topic_id"] for topic in selected] == ["normal"]
    assert duplicates == 0
    assert eligible_found == 1
    assert counts == {
        "schedule_filtered": 0,
        "text_marker_filtered": 1,
        "attachment_filtered": 0,
        "tag_filtered": 0,
    }


def test_jinfutou_select_keeps_supported_topic_types():
    topics = [
        {"topic_id": "talk", "type": "talk", "talk": {"text": "普通帖子"}},
        {"topic_id": "qa", "type": "q&a", "question": {"text": "问题"}, "answer": {"text": "回答"}},
        {"topic_id": "solution", "type": "solution", "solution": {"text": "方案"}},
        {"topic_id": "task", "type": "task", "task": {"text": "任务"}},
    ]

    selected, duplicates, counts, eligible_found = crawler._select_import_topics(topics, limit=10)

    assert [topic["topic_id"] for topic in selected] == ["talk", "qa", "solution", "task"]
    assert duplicates == 0
    assert eligible_found == 4
    assert counts == {
        "schedule_filtered": 0,
        "text_marker_filtered": 0,
        "attachment_filtered": 0,
        "tag_filtered": 0,
    }


def test_jinfutou_api_filters_realtime_before_limit(monkeypatch):
    imported = []

    class FakeImporter:
        def __init__(self, group_id, *, group_name="", early_exit_threshold=0, skip_preprocess=False, process_attachments=False):
            self.group_id = group_id
            self.group_name = group_name
            self.early_exit_threshold = early_exit_threshold
            self.skip_preprocess = skip_preprocess
            self.process_attachments = process_attachments

        def import_topics(self, topics, *, skip_existing=True, group_name=None):
            imported.extend(topics)
            return {"fetched": len(topics), "saved": len(topics), "updated": 0, "skipped": 0, "failed": 0}

    fetch_end_times = []

    def fake_fetch(access_token, *, end_time=None, retries=2, group_id=crawler.GROUP_ID):
        fetch_end_times.append(end_time)
        if end_time is None:
            return {
                "topics": [
                    {
                        "topic_id": "realtime",
                        "create_time": "2026-06-03T10:00:00.000+0800",
                        "type": "talk",
                        "talk": {"text": "#实时资讯# 这类信息不需要抓取"},
                    },
                ]
            }
        return {
            "topics": [
                {
                    "topic_id": "normal",
                    "create_time": "2026-06-03T09:00:00.000+0800",
                    "type": "talk",
                    "talk": {"text": "正常正文，应该进入本次导入"},
                },
            ]
        }

    monkeypatch.setattr(crawler, "ZsxqImporter", FakeImporter)
    monkeypatch.setattr(crawler, "_load_access_token", lambda: "token")
    monkeypatch.setattr(crawler, "_fetch_api_page", fake_fetch)
    monkeypatch.setattr(crawler.time, "sleep", lambda _seconds: None)

    result = crawler._crawl_via_api(limit=1)

    assert [topic["topic_id"] for topic in imported] == ["normal"]
    assert fetch_end_times == [None, "2026-06-03T10:00:00.000+0800"]
    assert result["items_found"] == 1
    assert result["items_saved"] == 1
    assert result["text_marker_filtered"] == 1
