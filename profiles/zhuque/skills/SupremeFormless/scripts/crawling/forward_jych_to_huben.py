#!/usr/bin/env python3
"""Compatibility wrapper for the unified ZSXQ/Jiuyan Huben forwarder."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from skills.SupremeFormless.scripts.crawling.forward_zsjx_to_huben import (
    _is_audio_file,
    _redact_sensitive,
    _upload_image_with_retry,
    _zsxq_cli_auth_available,
    create_topic_mcp,
    main,
)


def _create_text_topic(*, text: str, target_group_id: str) -> dict[str, Any]:
    return create_topic_mcp(text=text, target_group_id=target_group_id)


def _ensure_zsxq_cli_authenticated(zsxq_cli: str) -> None:
    if not _zsxq_cli_auth_available(zsxq_cli):
        raise RuntimeError("zsxq-cli is not authenticated")


def _upload_file_topic_with_retry(
    *,
    file_path: Path,
    target_group_id: str,
    zsxq_cli: str,
    text: str,
    max_retries: int,
    timeout: int,
) -> dict[str, Any]:
    return _upload_image_with_retry(
        image_path=file_path,
        target_group_id=target_group_id,
        zsxq_cli=zsxq_cli,
        text=text,
        max_retries=max_retries,
        timeout=timeout,
    )


def create_topic(
    *,
    text: str,
    file_paths: list[Path],
    target_group_id: str,
    zsxq_cli: str,
    upload_retries: int = 3,
    upload_timeout: int = 120,
) -> dict[str, Any]:
    if file_paths:
        _ensure_zsxq_cli_authenticated(zsxq_cli)

    text_result = _create_text_topic(text=text, target_group_id=target_group_id)
    file_results: list[dict[str, Any]] = []
    failed_files: list[dict[str, str]] = []
    total = len(file_paths)
    for index, file_path in enumerate(file_paths, start=1):
        try:
            result = _upload_file_topic_with_retry(
                file_path=file_path,
                target_group_id=target_group_id,
                zsxq_cli=zsxq_cli,
                text=f"附件 {index}/{total}：{file_path.name}",
                max_retries=max(1, upload_retries),
                timeout=upload_timeout,
            )
            file_results.append({"file": file_path.name, "result": result})
        except Exception as exc:
            failed_files.append({"file": file_path.name, "error": _redact_sensitive(exc)})
    return {
        "text_result": text_result,
        "file_results": file_results,
        "failed_files": failed_files,
    }


__all__ = [
    "_create_text_topic",
    "_ensure_zsxq_cli_authenticated",
    "_is_audio_file",
    "_upload_file_topic_with_retry",
    "create_topic",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
