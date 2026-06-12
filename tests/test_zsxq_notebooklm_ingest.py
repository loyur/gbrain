from pathlib import Path

from skills.SupremeFormless.scripts.crawling import run_zsxq_notebooklm_ingest as ingest


def test_parse_groups_default() -> None:
    groups = ingest._parse_groups(None)

    assert [group.id for group in groups] == ["15285211418852", "28851184124151"]
    assert groups[0].name == "基业长青"


def test_parse_groups_custom_names() -> None:
    groups = ingest._parse_groups("1:Alpha,2, 3:中文")

    assert [(group.id, group.name) for group in groups] == [
        ("1", "Alpha"),
        ("2", "group_2"),
        ("3", "中文"),
    ]


def test_safe_slug_removes_unsafe_path_chars() -> None:
    slug = ingest._safe_slug(' A/B:C*D?"E<>F| #x ')

    assert slug == "A-B-C-D-E-F-x"


def test_manifest_round_trip(tmp_path: Path) -> None:
    manifest = {"job_id": "job-1", "status": "prepared", "title": "测试"}

    ingest._write_manifest(tmp_path, manifest)

    assert ingest._load_manifest(tmp_path) == manifest


def test_capture_text_heuristic_requires_structured_answer() -> None:
    text = "摘要\n内容很多。" + ("测试" * 160) + "\n核心观点\n来源\n待复核"

    assert ingest._looks_like_notebooklm_markdown(text)
    assert not ingest._looks_like_notebooklm_markdown("只有普通页面按钮和菜单")
    assert not ingest._looks_like_notebooklm_markdown(text + "\n我暂时无法回答。refresh重试")


def test_normalize_captured_text_starts_at_answer_marker() -> None:
    text = "NotebookLM\n菜单\n## 摘要\n这里是正文\n## 核心观点\n- A"

    assert ingest._normalize_captured_text(text).startswith("## 摘要")


def test_classify_finance_raw_category_by_content() -> None:
    assert ingest._classify_finance_raw_category({}, "央企红利 高股息 地产 银行 避风港") == "金融地产"
    assert ingest._classify_finance_raw_category({}, "AI算力 GPU 数据中心 光模块 液冷") == "AI算力"
    assert ingest._classify_finance_raw_category({}, "完全没有明确行业词的普通内容") == "市场热点"
