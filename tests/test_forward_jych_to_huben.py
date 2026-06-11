from pathlib import Path

from skills.SupremeFormless.scripts.crawling import forward_jych_to_huben as forwarder


def test_audio_file_detection_by_extension_and_mime() -> None:
    assert forwarder._is_audio_file({"name": "meeting.mp3"})
    assert forwarder._is_audio_file({"name": "unknown.bin", "mime": "audio/mpeg"})
    assert not forwarder._is_audio_file({"name": "report.pdf", "mime": "application/pdf"})


def test_create_topic_splits_text_and_single_file_uploads(monkeypatch, tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []
    files = [tmp_path / "a.pdf", tmp_path / "b.pdf"]

    monkeypatch.setattr(
        forwarder,
        "_create_text_topic",
        lambda *, text, target_group_id: {"text": text, "group_id": target_group_id},
    )
    monkeypatch.setattr(forwarder, "_ensure_zsxq_cli_authenticated", lambda zsxq_cli: None)

    def fake_upload(*, file_path, target_group_id, zsxq_cli, text, max_retries, timeout):
        calls.append((file_path.name, text))
        return {"ok": True, "file": file_path.name, "retries": max_retries, "timeout": timeout}

    monkeypatch.setattr(forwarder, "_upload_file_topic_with_retry", fake_upload)

    result = forwarder.create_topic(
        text="正文",
        file_paths=files,
        target_group_id="target",
        zsxq_cli="/bin/zsxq-cli",
        upload_retries=5,
        upload_timeout=60,
    )

    assert result["text_result"] == {"text": "正文", "group_id": "target"}
    assert [item["file"] for item in result["file_results"]] == ["a.pdf", "b.pdf"]
    assert calls == [("a.pdf", "附件 1/2：a.pdf"), ("b.pdf", "附件 2/2：b.pdf")]
    assert result["failed_files"] == []


def test_create_topic_records_failed_file(monkeypatch, tmp_path: Path) -> None:
    ok_file = tmp_path / "ok.pdf"
    bad_file = tmp_path / "bad.pdf"

    monkeypatch.setattr(forwarder, "_create_text_topic", lambda **_: {"ok": True})
    monkeypatch.setattr(forwarder, "_ensure_zsxq_cli_authenticated", lambda zsxq_cli: None)

    def fake_upload(*, file_path, **_):
        if file_path.name == "bad.pdf":
            raise RuntimeError("missing upload_token")
        return {"ok": True}

    monkeypatch.setattr(forwarder, "_upload_file_topic_with_retry", fake_upload)

    result = forwarder.create_topic(
        text="正文",
        file_paths=[ok_file, bad_file],
        target_group_id="target",
        zsxq_cli="/bin/zsxq-cli",
    )

    assert [item["file"] for item in result["file_results"]] == ["ok.pdf"]
    assert result["failed_files"] == [{"file": "bad.pdf", "error": "missing upload_token"}]


def test_create_topic_preflights_cli_auth_before_text_post(monkeypatch, tmp_path: Path) -> None:
    text_calls: list[str] = []

    def fail_auth(zsxq_cli):
        raise RuntimeError("zsxq-cli is not authenticated")

    def fake_text_topic(**_):
        text_calls.append("called")
        return {"ok": True}

    monkeypatch.setattr(forwarder, "_ensure_zsxq_cli_authenticated", fail_auth)
    monkeypatch.setattr(forwarder, "_create_text_topic", fake_text_topic)

    try:
        forwarder.create_topic(
            text="正文",
            file_paths=[tmp_path / "report.pdf"],
            target_group_id="target",
            zsxq_cli="/bin/zsxq-cli",
        )
    except RuntimeError as exc:
        assert "not authenticated" in str(exc)
    else:
        raise AssertionError("create_topic should fail when zsxq-cli is not authenticated")

    assert text_calls == []
