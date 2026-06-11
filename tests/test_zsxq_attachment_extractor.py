from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import ZsxqAttachmentExtractor


def test_extract_attachment_meta_keeps_file_id_only_documents() -> None:
    extractor = ZsxqAttachmentExtractor()

    metas = extractor.extract_attachment_meta(
        {
            "files": [
                {"file_id": "f1", "name": "report.pdf", "size": 123},
                {"file_id": "f2", "name": "meeting.docx", "size": 456},
            ]
        }
    )

    assert [item["file_id"] for item in metas] == ["f1", "f2"]
    assert [item["ext"] for item in metas] == [".pdf", ".docx"]


def test_extract_attachment_meta_accepts_mp3() -> None:
    extractor = ZsxqAttachmentExtractor()

    metas = extractor.extract_attachment_meta(
        {"files": [{"file_id": "audio-1", "name": "call.mp3", "size": 789, "mime_type": "audio/mpeg"}]}
    )

    assert len(metas) == 1
    assert metas[0]["ext"] == ".mp3"
