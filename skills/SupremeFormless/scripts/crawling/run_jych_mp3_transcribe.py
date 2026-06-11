#!/usr/bin/env python3
"""Transcribe deferred 基业长青 MP3 attachments with local models only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb


WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, load_project_env

ensure_project_paths()
load_project_env()

from skills.SupremeFormless.data.crawlers.zsxq_api_crawler import DB_CONFIG
from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import (
    AUDIO_EXTENSIONS,
    CACHE_DIR,
    ZsxqAttachmentExtractor,
)


_DEFAULT_GROUP_ID = "15285211418852"
TRANSCRIPT_DIR = CACHE_DIR.parent / "zsxq_audio_transcripts"

# Groups for which MP3 transcription should be skipped.
# 金斧头 (28851184124151) has large volumes of MP3 daily summaries that
# the owner does not want transcribed.
SKIP_MP3_TRANSCRIBE_GROUP_IDS: set[str] = {"28851184124151"}


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="本地转写知识星球已延后的 MP3 附件（通用）")
    parser.add_argument("--group-id", type=str, default=_DEFAULT_GROUP_ID, help=f"知识星球 group_id（默认: {_DEFAULT_GROUP_ID} = 基业长青）")
    parser.add_argument("--limit", type=_positive_int, default=1)
    parser.add_argument("--keep-files", action="store_true", help="转写入库成功后仍保留 MP3 缓存")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def _is_safe_cache_path(path_raw: str) -> Path | None:
    if not path_raw:
        return None
    try:
        path = Path(path_raw).resolve()
        cache_root = CACHE_DIR.resolve()
    except Exception:
        return None
    if cache_root not in path.parents:
        return None
    if not path.exists() or path.suffix.lower() not in AUDIO_EXTENSIONS:
        return None
    return path


def _load_targets(group_id: str, limit: int) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    mapped_paths: set[Path] = set()
    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT msg_id, content, extended_fields
                  FROM news_data
                 WHERE msg_id LIKE %s
                   AND extended_fields ? 'zsxq'
                   AND extended_fields::text LIKE '%%.mp3%%'
                 ORDER BY COALESCE(updated_at, created_at) ASC
                """,
                (f"zsxq:{group_id}:%",),
            )
            for msg_id, content, extended_fields in cur.fetchall():
                data = extended_fields if isinstance(extended_fields, dict) else json.loads(extended_fields or "{}")
                attachments = data.get("zsxq", {}).get("attachments", [])
                if not isinstance(attachments, list):
                    continue
                for index, attachment in enumerate(attachments):
                    if not isinstance(attachment, dict):
                        continue
                    name = str(attachment.get("name") or "")
                    ext = str(attachment.get("ext") or Path(name).suffix).lower()
                    if ext not in AUDIO_EXTENSIONS and not name.lower().endswith(".mp3"):
                        continue
                    if int(attachment.get("char_count") or 0) > 0:
                        continue
                    cache_path = _is_safe_cache_path(str(attachment.get("cache_path") or ""))
                    if not cache_path:
                        continue
                    mapped_paths.add(cache_path)
                    targets.append(
                        {
                            "msg_id": msg_id,
                            "content": content or "",
                            "extended_fields": data,
                            "attachment_index": index,
                            "attachment_name": name or cache_path.name,
                            "cache_path": cache_path,
                        }
                    )
                    if len(targets) >= limit:
                        return targets

    if len(targets) >= limit:
        return targets

    for path in sorted(CACHE_DIR.iterdir() if CACHE_DIR.exists() else []):
        if len(targets) >= limit:
            break
        if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        resolved = path.resolve()
        if resolved in mapped_paths:
            continue
        targets.append(
            {
                "orphan": True,
                "attachment_name": path.name,
                "cache_path": resolved,
            }
        )
    return targets


def main() -> int:
    args = parse_args()

    # Skip MP3 transcription for groups in the skip list (e.g. 金斧头).
    if args.group_id in SKIP_MP3_TRANSCRIBE_GROUP_IDS:
        result = {
            "status": "skipped",
            "group_id": args.group_id,
            "count": 0,
            "processed": [],
            "note": f"group_id {args.group_id} in SKIP_MP3_TRANSCRIBE_GROUP_IDS, MP3 transcription skipped",
        }
        print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
        return 0

    extractor = ZsxqAttachmentExtractor(cleanup_after_extract=False)
    processed: list[dict[str, Any]] = []

    with psycopg.connect(**DB_CONFIG) as conn:
        for target in _load_targets(args.group_id, args.limit):
            cache_path: Path = target["cache_path"]
            text = extractor._extract_audio(cache_path) or ""
            if not text.strip():
                processed.append({"path": str(cache_path), "status": "failed", "char_count": 0})
                continue

            if target.get("orphan"):
                TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
                transcript_path = TRANSCRIPT_DIR / f"{cache_path.stem}.txt"
                meta_path = TRANSCRIPT_DIR / f"{cache_path.stem}.json"
                transcript_path.write_text(text.strip() + "\n", encoding="utf-8")
                meta_path.write_text(
                    json.dumps(
                        {
                            "source_path": str(cache_path),
                            "name": target["attachment_name"],
                            "char_count": len(text),
                            "status": "orphan_transcribed",
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                processed.append(
                    {
                        "name": target["attachment_name"],
                        "path": str(cache_path),
                        "status": "orphan_transcribed",
                        "char_count": len(text),
                        "transcript_path": str(transcript_path),
                        "removed": False,
                    }
                )
                continue

            data = target["extended_fields"]
            attachments = data.get("zsxq", {}).get("attachments", [])
            attachment = attachments[target["attachment_index"]]
            attachment["char_count"] = len(text)
            attachment["audio_deferred"] = False
            attachment["cleaned_up"] = False

            new_content = (
                f"{target['content'].rstrip()}\n\n"
                f"[附件内容：{target['attachment_name']}]\n"
                f"{text.strip()}"
            ).strip()

            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE news_data
                       SET content = %s,
                           extended_fields = %s,
                           updated_at = now()
                     WHERE msg_id = %s
                    """,
                    (new_content, Jsonb(data), target["msg_id"]),
                )
            conn.commit()

            removed = False
            if not args.keep_files:
                cache_path.unlink(missing_ok=True)
                attachment["cache_path"] = ""
                attachment["cleaned_up"] = True
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE news_data SET extended_fields = %s, updated_at = now() WHERE msg_id = %s",
                        (Jsonb(data), target["msg_id"]),
                    )
                conn.commit()
                removed = True
            processed.append(
                {
                    "msg_id": target["msg_id"],
                    "name": target["attachment_name"],
                    "path": str(cache_path),
                    "status": "success",
                    "char_count": len(text),
                    "removed": removed,
                }
            )

    result = {"status": "success", "processed": processed, "count": len(processed)}
    print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
