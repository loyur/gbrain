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


def test_classify_finance_raw_category_by_content() -> None:
    assert ingest._classify_finance_raw_category({}, "央企红利 高股息 地产 银行 避风港") == "金融地产"
    assert ingest._classify_finance_raw_category({}, "AI算力 GPU 数据中心 光模块 液冷") == "AI算力"
    assert ingest._classify_finance_raw_category({}, "完全没有明确行业词的普通内容") == "市场热点"


def test_ingested_done_recognizes_status_key() -> None:
    assert ingest._ingested_done({"notebooklm": {"status": "ingested"}}) is True
    assert ingest._ingested_done({"notebooklm": {"status": "prepared"}}) is False
    assert ingest._ingested_done({}) is False
    assert ingest._ingested_done({"notebooklm": "not-a-dict"}) is False


def test_extract_text_reads_txt(tmp_path: Path, monkeypatch) -> None:
    from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import (
        ZsxqAttachmentExtractor,
    )

    txt = tmp_path / "note.txt"
    txt.write_text("第一行内容\n第二行内容", encoding="utf-8")
    extractor = ZsxqAttachmentExtractor()

    text = ingest._extract_text(txt, ".txt", extractor)

    assert "第一行内容" in text
    assert "第二行内容" in text


def test_extract_text_missing_file_returns_empty(tmp_path: Path, monkeypatch) -> None:
    from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import (
        ZsxqAttachmentExtractor,
    )

    extractor = ZsxqAttachmentExtractor()
    missing = tmp_path / "ghost.pdf"

    text = ingest._extract_text(missing, ".pdf", extractor)

    assert text == ""


def test_extract_text_docx(tmp_path: Path) -> None:
    from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import (
        ZsxqAttachmentExtractor,
    )

    try:
        from docx import Document
    except ImportError:
        return  # python-docx not installed in this env; skip gracefully

    docx_path = tmp_path / "doc.docx"
    doc = Document()
    doc.add_paragraph("报告正文段落一")
    doc.add_paragraph("报告正文段落二")
    doc.save(str(docx_path))

    extractor = ZsxqAttachmentExtractor()
    text = ingest._extract_text(docx_path, ".docx", extractor)

    assert "报告正文段落一" in text
    assert "报告正文段落二" in text


def test_summarize_with_llm_uses_call_llm_str(monkeypatch) -> None:
    captured: dict = {}

    def fake_call_llm_str(prompt, system_prompt="", **kwargs):
        captured["prompt"] = prompt
        captured["system_prompt"] = system_prompt
        captured["kwargs"] = kwargs
        return "# 摘要结果"

    monkeypatch.setattr(ingest, "call_llm_str", fake_call_llm_str)

    result = ingest._summarize_with_llm("测试标题", "这是来源文本内容", "标题占位: <标题>")

    assert result == "# 摘要结果"
    assert "测试标题" in captured["prompt"]
    assert "这是来源文本内容" in captured["prompt"]
    assert captured["system_prompt"]
