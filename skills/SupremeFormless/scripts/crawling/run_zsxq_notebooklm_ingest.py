#!/usr/bin/env python3
"""Prepare and ingest ZSXQ attachments through Google NotebookLM.

This script unifies the old document attachment and MP3 follow-up jobs into one
queue. The reliable path is:

1. scan recent ZSXQ rows in news_data;
2. ensure PDF/DOC/DOCX/TXT/audio attachments are downloaded locally;
3. create a NotebookLM job bundle with source files and a fixed prompt;
4. ingest a returned Markdown result into news_data and Finance Wiki raw.

The browser worker is intentionally isolated and best-effort because the
consumer NotebookLM UI is not a stable API surface.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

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
    ALLOWED_EXTENSIONS,
    AUDIO_EXTENSIONS,
    CACHE_DIR,
    ZsxqAttachmentExtractor,
)


DEFAULT_GROUPS = [
    ("15285211418852", "基业长青"),
    ("28851184124151", "金斧头"),
]
JOB_ROOT = Path(os.environ.get("ZSXQ_NOTEBOOKLM_JOB_ROOT", CACHE_DIR.parent / "zsxq_notebooklm_jobs"))
WIKI_RAW_BASE = (
    WORKSPACE_ROOT
    / "skills"
    / "rainevo"
    / "memory"
    / "MacClaw"
    / "finance"
    / "raw"
)
FINANCE_RAW_CATEGORIES = {
    "AI算力",
    "个股分析",
    "交易规则",
    "周期行业",
    "宏观分析",
    "宏观研究",
    "小作文",
    "市场热点",
    "投资复盘",
    "政策",
    "新能源",
    "方法论",
    "方法论_知识",
    "每日信息汇总",
    "消费医药",
    "金融地产",
    "高端制造",
}
NOTEBOOKLM_URL = "https://notebooklm.google.com/"


PROMPT_TEMPLATE = """请基于当前 NotebookLM sources 生成一份可直接进入 Obsidian/Wiki raw 的 Markdown 笔记。

硬性要求：
1. 只使用 sources 中明确出现的信息，不要补充外部知识。
2. 使用中文，保留关键数字、时间、公司名、股票代码、行业链条和因果关系。
3. 关键结论后标注来源文件名；不确定内容放到“待复核”。
4. 不要写宣传文，不要夸大确定性。
5. 输出纯 Markdown，不要包裹在代码块里。

建议结构：
---
title: <标题>
source: zsxq-notebooklm
generated_by: notebooklm
---

# <标题>

## 来源
- <文件名 1>

## 摘要

## 核心观点

## 重要细节

## 投资/研究线索

## 风险与反证

## 待复核
"""


@dataclass(frozen=True)
class Group:
    id: str
    name: str


@dataclass
class PendingAttachment:
    msg_id: str
    title: str
    group_id: str
    group_name: str
    pub_date: str
    source_url: str
    attachment_index: int
    attachment: dict[str, Any]
    local_path: Path


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _parse_groups(raw: str | None) -> list[Group]:
    if not raw:
        return [Group(gid, name) for gid, name in DEFAULT_GROUPS]
    groups: list[Group] = []
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        if ":" in item:
            gid, name = item.split(":", 1)
        else:
            gid, name = item, f"group_{item}"
        groups.append(Group(gid.strip(), name.strip() or f"group_{gid.strip()}"))
    return groups


def _safe_slug(text: str, *, limit: int = 80) -> str:
    normalized = re.sub(r"[\\/:*?\"<>|#%{}~&]", "-", text.strip())
    normalized = re.sub(r"\s+", "-", normalized)
    normalized = re.sub(r"-+", "-", normalized).strip("-.")
    return (normalized or "untitled")[:limit]


def _short_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def _load_jsonish(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            loaded = json.loads(value)
            return loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _supported_ext(name: str, attachment: dict[str, Any]) -> str:
    ext = str(attachment.get("ext") or Path(name).suffix).lower()
    if not ext and str(attachment.get("mime") or "").startswith("audio/"):
        return ".mp3"
    return ext


def _notebooklm_done(attachment: dict[str, Any]) -> bool:
    data = attachment.get("notebooklm")
    return isinstance(data, dict) and data.get("status") == "ingested"


def _ensure_attachment_file(
    extractor: ZsxqAttachmentExtractor,
    attachment: dict[str, Any],
    ext: str,
) -> Path | None:
    raw_path = str(attachment.get("cache_path") or "")
    if raw_path:
        path = Path(raw_path).expanduser()
        if path.is_file():
            return path.resolve()

    file_id = str(attachment.get("file_id") or "")
    url = str(attachment.get("url") or "")
    if not url and file_id:
        url = extractor._resolve_download_url(file_id)
    if not url:
        return None

    name = str(attachment.get("name") or f"{file_id or _short_hash(url)}{ext}")
    cache_key = extractor._cache_key(file_id, url)
    target = CACHE_DIR / f"{cache_key}{ext}"
    if not target.exists():
        extractor._download_file(url, target, name)
    attachment["cache_path"] = str(target)
    return target.resolve()


def _query_recent_rows(groups: list[Group], scan_limit: int) -> list[dict[str, Any]]:
    patterns = [f"zsxq:{group.id}:%" for group in groups]
    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT msg_id, title, content, group_name, pub_date, source_url, url, extended_fields
                FROM news_data
                WHERE msg_id LIKE ANY(%s)
                  AND extended_fields ? 'zsxq'
                ORDER BY COALESCE(pub_date, created_at, updated_at) DESC NULLS LAST, updated_at DESC
                LIMIT %s
                """,
                (patterns, scan_limit),
            )
            rows = []
            for msg_id, title, content, group_name, pub_date, source_url, url, extended_fields in cur.fetchall():
                rows.append(
                    {
                        "msg_id": str(msg_id),
                        "title": str(title or ""),
                        "content": str(content or ""),
                        "group_name": str(group_name or ""),
                        "pub_date": str(pub_date or ""),
                        "source_url": str(source_url or url or ""),
                        "extended_fields": _load_jsonish(extended_fields),
                    }
                )
            return rows


def collect_pending(groups: list[Group], scan_limit: int, per_run_limit: int) -> list[PendingAttachment]:
    extractor = ZsxqAttachmentExtractor()
    group_by_id = {group.id: group for group in groups}
    pending: list[PendingAttachment] = []
    touched: dict[str, dict[str, Any]] = {}

    for row in _query_recent_rows(groups, scan_limit):
        msg_id = row["msg_id"]
        group_id = msg_id.split(":")[1] if msg_id.count(":") >= 2 else ""
        zsxq = row["extended_fields"].get("zsxq")
        if not isinstance(zsxq, dict):
            continue
        attachments = zsxq.get("attachments")
        if not isinstance(attachments, list):
            continue

        for index, attachment in enumerate(attachments):
            if not isinstance(attachment, dict) or _notebooklm_done(attachment):
                continue
            name = str(attachment.get("name") or "")
            ext = _supported_ext(name, attachment)
            if ext not in ALLOWED_EXTENSIONS and ext not in AUDIO_EXTENSIONS:
                continue
            local_path = _ensure_attachment_file(extractor, attachment, ext)
            if local_path is None:
                continue
            touched[msg_id] = row["extended_fields"]
            pending.append(
                PendingAttachment(
                    msg_id=msg_id,
                    title=row["title"],
                    group_id=group_id,
                    group_name=row["group_name"] or group_by_id.get(group_id, Group(group_id, "")).name,
                    pub_date=row["pub_date"],
                    source_url=row["source_url"],
                    attachment_index=index,
                    attachment=attachment,
                    local_path=local_path,
                )
            )
            if len(pending) >= per_run_limit:
                _persist_extended_fields(touched)
                return pending

    _persist_extended_fields(touched)
    return pending


def _persist_extended_fields(fields_by_msg_id: dict[str, dict[str, Any]]) -> None:
    if not fields_by_msg_id:
        return
    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            for msg_id, fields in fields_by_msg_id.items():
                cur.execute(
                    "UPDATE news_data SET extended_fields = %s, updated_at = now() WHERE msg_id = %s",
                    (Jsonb(fields), msg_id),
                )
        conn.commit()


def _group_by_message(pending: Iterable[PendingAttachment]) -> dict[str, list[PendingAttachment]]:
    grouped: dict[str, list[PendingAttachment]] = {}
    for item in pending:
        grouped.setdefault(item.msg_id, []).append(item)
    return grouped


def prepare_jobs(groups: list[Group], scan_limit: int, per_run_limit: int) -> list[dict[str, Any]]:
    JOB_ROOT.mkdir(parents=True, exist_ok=True)
    prepared: list[dict[str, Any]] = []
    for msg_id, items in _group_by_message(collect_pending(groups, scan_limit, per_run_limit)).items():
        first = items[0]
        title = first.title or "知识星球附件"
        job_id = f"{msg_id.replace(':', '-')}-{_short_hash('|'.join(str(i.local_path) for i in items))}"
        job_dir = JOB_ROOT / job_id
        sources_dir = job_dir / "sources"
        sources_dir.mkdir(parents=True, exist_ok=True)

        copied_sources = []
        for item in items:
            target_name = f"{item.attachment_index:02d}-{_safe_slug(item.attachment.get('name') or item.local_path.name, limit=96)}{item.local_path.suffix}"
            target = sources_dir / target_name
            if not target.exists():
                shutil.copy2(item.local_path, target)
            copied_sources.append(
                {
                    "attachment_index": item.attachment_index,
                    "name": str(item.attachment.get("name") or item.local_path.name),
                    "path": str(target),
                    "original_path": str(item.local_path),
                    "file_id": str(item.attachment.get("file_id") or ""),
                }
            )

        prompt = PROMPT_TEMPLATE.replace("<标题>", title)
        (job_dir / "prompt.md").write_text(prompt, encoding="utf-8")
        manifest = {
            "schema_version": 1,
            "job_id": job_id,
            "status": "prepared",
            "created_at": _now_iso(),
            "msg_id": msg_id,
            "title": title,
            "group_id": first.group_id,
            "group_name": first.group_name,
            "pub_date": first.pub_date,
            "source_url": first.source_url,
            "notebooklm_url": NOTEBOOKLM_URL,
            "sources": copied_sources,
            "prompt_path": str(job_dir / "prompt.md"),
            "result_path": str(job_dir / "result.md"),
        }
        _write_manifest(job_dir, manifest)
        prepared.append(manifest)
    return prepared


def _write_manifest(job_dir: Path, manifest: dict[str, Any]) -> None:
    (job_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _load_manifest(job_dir: Path) -> dict[str, Any]:
    return json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))


def _path_is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _cleanup_uploaded_source_files(job_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Remove local source/cache files after NotebookLM has accepted them."""
    allowed_roots = [job_dir / "sources", CACHE_DIR]
    uploaded_paths = {
        str(item.get("path") or "")
        for item in manifest.get("notebooklm_sources", [])
        if item.get("source_id")
    }
    removed: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen: set[str] = set()

    for source in manifest.get("sources", []):
        if str(source.get("path") or "") not in uploaded_paths:
            continue
        for key in ("path", "original_path"):
            raw_path = str(source.get(key) or "")
            if not raw_path or raw_path in seen:
                continue
            seen.add(raw_path)
            path = Path(raw_path).expanduser()
            try:
                resolved = path.resolve()
                if not any(_path_is_under(resolved, root) for root in allowed_roots):
                    errors.append({"path": raw_path, "error": "outside cleanup roots"})
                    continue
                size = resolved.stat().st_size
                resolved.unlink()
                removed.append({"path": str(resolved), "bytes": size})
            except FileNotFoundError:
                continue
            except OSError as exc:
                errors.append({"path": raw_path, "error": str(exc)})

    cleanup = {
        "cleaned_at": _now_iso(),
        "removed": removed,
        "errors": errors,
        "bytes_removed": sum(item["bytes"] for item in removed),
    }
    if removed or errors:
        manifest["source_cleanup"] = cleanup
    return cleanup


def iter_jobs(statuses: set[str] | None = None) -> Iterable[tuple[Path, dict[str, Any]]]:
    if not JOB_ROOT.exists():
        return
    for manifest_path in sorted(JOB_ROOT.glob("*/manifest.json")):
        job_dir = manifest_path.parent
        manifest = _load_manifest(job_dir)
        if statuses is None or str(manifest.get("status") or "") in statuses:
            yield job_dir, manifest


def _notebooklm_cli_cmd(args: list[str], timeout: int = 900) -> dict[str, Any]:
    profile = os.environ.get("NOTEBOOKLM_PY_PROFILE", "hermes").strip()
    cmd = [sys.executable, "-m", "notebooklm", "--quiet"]
    if profile:
        cmd.extend(["--profile", profile])
    cmd.extend(args)
    proc = subprocess.run(
        cmd,
        cwd=str(WORKSPACE_ROOT),
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "notebooklm CLI failed "
            f"rc={proc.returncode} stdout={proc.stdout[-2000:]} stderr={proc.stderr[-2000:]}"
        )
    return _extract_json(proc.stdout)


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if not text:
        return {}
    try:
        loaded = json.loads(text)
        return loaded if isinstance(loaded, dict) else {"value": loaded}
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            loaded = json.loads(text[start : end + 1])
            return loaded if isinstance(loaded, dict) else {"value": loaded}
        raise


def _find_nested_value(value: Any, keys: set[str]) -> Any:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in keys and item:
                return item
        for item in value.values():
            found = _find_nested_value(item, keys)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = _find_nested_value(item, keys)
            if found:
                return found
    return None


def _run_notebooklm_cli_worker(limit: int) -> list[dict[str, Any]]:
    processed: list[dict[str, Any]] = []
    statuses = {
        "prepared",
        "browser_error",
        "capture_rejected",
        "prompted",
        "notebooklm_cli_error",
        "source_error",
        "notebook_created",
        "sources_added",
    }
    wait_timeout = int(os.environ.get("NOTEBOOKLM_SOURCE_WAIT_SECONDS", "300"))
    ask_timeout = int(os.environ.get("NOTEBOOKLM_ASK_TIMEOUT_SECONDS", "900"))

    for job_dir, manifest in iter_jobs(statuses):
        if len(processed) >= limit:
            break
        try:
            notebook_id = str(manifest.get("notebook_id") or "").strip()
            if not notebook_id:
                created = _notebooklm_cli_cmd(
                    ["create", str(manifest.get("title") or manifest["job_id"]), "--json"],
                    timeout=120,
                )
                notebook_id = str(_find_nested_value(created, {"id", "notebook_id"}) or "")
                if not notebook_id:
                    raise RuntimeError(f"notebook id missing from create response: {created}")
                manifest["notebook_id"] = notebook_id
                manifest["notebooklm_backend"] = "notebooklm-py"
                manifest["notebooklm_create_response"] = created
                manifest["status"] = "notebook_created"
                manifest["notebook_created_at"] = _now_iso()
                _write_manifest(job_dir, manifest)

            uploaded = manifest.setdefault("notebooklm_sources", [])
            uploaded_paths = {str(item.get("path") or "") for item in uploaded if item.get("source_id")}
            for source in manifest.get("sources", []):
                source_path = str(source["path"])
                if source_path in uploaded_paths:
                    continue
                added = _notebooklm_cli_cmd(
                    [
                        "source",
                        "add",
                        source_path,
                        "--notebook",
                        notebook_id,
                        "--type",
                        "file",
                        "--title",
                        str(source.get("name") or Path(source_path).name),
                        "--json",
                    ],
                    timeout=900,
                )
                source_id = str(_find_nested_value(added, {"source_id", "id"}) or "")
                uploaded_item = {
                    "path": source_path,
                    "name": str(source.get("name") or Path(source_path).name),
                    "source_id": source_id,
                    "response": added,
                    "uploaded_at": _now_iso(),
                }
                uploaded.append(uploaded_item)
                _write_manifest(job_dir, manifest)
                if source_id:
                    _notebooklm_cli_cmd(
                        [
                            "source",
                            "wait",
                            source_id,
                            "--notebook",
                            notebook_id,
                            "--timeout",
                            str(wait_timeout),
                            "--json",
                        ],
                        timeout=wait_timeout + 60,
                    )
                    _cleanup_uploaded_source_files(job_dir, manifest)
                    _write_manifest(job_dir, manifest)

            manifest["status"] = "sources_added"
            manifest["sources_added_at"] = _now_iso()
            _cleanup_uploaded_source_files(job_dir, manifest)
            _write_manifest(job_dir, manifest)

            asked = _notebooklm_cli_cmd(
                [
                    "ask",
                    "--notebook",
                    notebook_id,
                    "--prompt-file",
                    str(manifest["prompt_path"]),
                    "--new",
                    "--yes",
                    "--timeout",
                    str(ask_timeout),
                    "--json",
                ],
                timeout=ask_timeout + 60,
            )
            answer = str(_find_nested_value(asked, {"answer", "text", "content"}) or "").strip()
            manifest["prompted_at"] = _now_iso()
            manifest["notebooklm_ask_response"] = asked
            if answer and _looks_like_notebooklm_markdown(answer):
                _result_markdown_path(job_dir, manifest).write_text(answer, encoding="utf-8")
                manifest["status"] = "result_ready"
                manifest["result_ready_at"] = _now_iso()
                manifest["note"] = "NotebookLM Markdown-like answer captured via notebooklm-py."
            else:
                (job_dir / "result.rejected.md").write_text(answer or json.dumps(asked, ensure_ascii=False, indent=2), encoding="utf-8")
                manifest["status"] = "capture_rejected"
                manifest["note"] = "NotebookLM CLI answer did not look like expected Markdown."
            _write_manifest(job_dir, manifest)
            processed.append({"job_id": manifest["job_id"], "status": manifest["status"]})
        except Exception as exc:
            manifest["status"] = "notebooklm_cli_error"
            manifest["error"] = str(exc)
            manifest["error_at"] = _now_iso()
            _write_manifest(job_dir, manifest)
            processed.append({"job_id": manifest.get("job_id"), "status": "notebooklm_cli_error", "error": str(exc)})
    return processed


def run_browser_worker(limit: int) -> list[dict[str, Any]]:
    backend = os.environ.get("NOTEBOOKLM_BACKEND", "cli").strip().lower()
    if backend in {"ui", "browser", "playwright"}:
        return run_browser_ui_worker(limit)
    if backend in {"cli", "notebooklm-py", "notebooklm_py"}:
        return _run_notebooklm_cli_worker(limit)
    return [{"status": "notebooklm_cli_error", "error": f"unknown NOTEBOOKLM_BACKEND={backend!r}"}]


def run_browser_ui_worker(limit: int) -> list[dict[str, Any]]:
    """Best-effort NotebookLM UI automation.

    Consumer NotebookLM has no stable API. Prepared jobs create a notebook,
    upload sources, and submit the fixed Markdown prompt. Prompted jobs reopen
    the stored notebook URL and only try to capture the finished answer.
    """

    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(f"Playwright unavailable: {exc}") from exc

    cdp_url = os.environ.get("NOTEBOOKLM_CDP_URL", "http://127.0.0.1:9222")
    processed: list[dict[str, Any]] = []
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(cdp_url)
        except Exception as exc:  # pragma: no cover - depends on local Chrome state
            return [{"status": "browser_unavailable", "cdp_url": cdp_url, "error": str(exc)}]
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        for job_dir, manifest in iter_jobs({"prepared", "browser_error", "capture_rejected", "prompted"}):
            if len(processed) >= limit:
                break
            page = context.new_page()
            try:
                if manifest.get("status") == "prompted" and manifest.get("notebook_url"):
                    page.goto(str(manifest["notebook_url"]), wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(5000)
                else:
                    page.goto(NOTEBOOKLM_URL, wait_until="domcontentloaded", timeout=60000)
                    _click_first(page, [r"Create", r"New notebook", r"新建", r"创建"], timeout=20000)
                    page.wait_for_timeout(5000)
                    manifest["notebook_url"] = page.url

                    source_paths = [source["path"] for source in manifest.get("sources", [])]
                    _open_source_upload(page)
                    file_input = page.locator("input[type='file']").first
                    file_input.set_input_files(source_paths, timeout=60000)
                    _wait_for_sources_ready(page)

                    prompt = Path(manifest["prompt_path"]).read_text(encoding="utf-8")
                    _fill_prompt(page, prompt)
                    manifest["status"] = "prompted"
                    manifest["prompted_at"] = _now_iso()

                captured = _capture_response_markdown(page)
                if captured:
                    _result_markdown_path(job_dir, manifest).write_text(captured, encoding="utf-8")
                    manifest["status"] = "result_ready"
                    manifest["result_ready_at"] = _now_iso()
                    manifest["note"] = "NotebookLM Markdown-like answer captured."
                else:
                    manifest["status"] = "prompted"
                    manifest["note"] = "NotebookLM prompt submitted; finalize run should capture result.md later."
                _write_manifest(job_dir, manifest)
                processed.append({"job_id": manifest["job_id"], "status": manifest["status"]})
            except PlaywrightTimeoutError as exc:
                manifest["status"] = "browser_error"
                manifest["error"] = f"timeout: {exc}"
                _write_manifest(job_dir, manifest)
                processed.append({"job_id": manifest["job_id"], "status": "browser_error", "error": str(exc)})
            except Exception as exc:  # pragma: no cover - UI dependent
                manifest["status"] = "browser_error"
                manifest["error"] = str(exc)
                _write_manifest(job_dir, manifest)
                processed.append({"job_id": manifest["job_id"], "status": "browser_error", "error": str(exc)})
            finally:
                page.close()
        browser.close()
    return processed

def _click_first(page: Any, labels: list[str], timeout: int) -> None:
    last_error: Exception | None = None
    for label in labels:
        try:
            page.get_by_role("button", name=re.compile(label, re.I)).first.click(timeout=timeout)
            return
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"NotebookLM create button not found: {last_error}")


def _open_source_upload(page: Any) -> None:
    if page.locator("input[type='file']").count() > 0:
        return
    _click_first(page, [r"Add source", r"Add sources", r"添加来源", r"上传"], timeout=30000)
    page.wait_for_timeout(3000)


def _wait_for_sources_ready(page: Any) -> None:
    wait_ms = int(os.environ.get("NOTEBOOKLM_SOURCE_WAIT_MS", "180000"))
    page.wait_for_timeout(wait_ms)


def _fill_prompt(page: Any, prompt: str) -> None:
    selectors = [
        "textarea",
        "[contenteditable='true']",
        "div[role='textbox']",
    ]
    for selector in selectors:
        locator = page.locator(selector).last
        try:
            locator.fill(prompt, timeout=10000)
            page.keyboard.press("Enter")
            return
        except Exception:
            continue
    raise RuntimeError("NotebookLM prompt input not found")


def _capture_response_markdown(page: Any) -> str:
    wait_ms = int(os.environ.get("NOTEBOOKLM_RESPONSE_WAIT_MS", "120000"))
    if wait_ms <= 0:
        return ""
    page.wait_for_timeout(wait_ms)
    selectors = [
        "[data-testid*='chat']",
        "[class*='chat']",
        "[role='main']",
        "main",
        "body",
    ]
    candidates: list[str] = []
    for selector in selectors:
        try:
            for text in page.locator(selector).all_text_contents():
                normalized = _normalize_captured_text(text)
                if _looks_like_notebooklm_markdown(normalized):
                    candidates.append(normalized)
        except Exception:
            continue
    if not candidates:
        return ""
    return max(candidates, key=len)


def _normalize_captured_text(text: str) -> str:
    lines = [line.strip() for line in text.replace("\r\n", "\n").splitlines()]
    lines = [line for line in lines if line]
    compact = "\n".join(lines)
    for marker in ("---\ntitle:", "## 来源", "## 摘要", "摘要", "# "):
        index = compact.find(marker)
        if index >= 0:
            compact = compact[index:]
            break
    return compact.strip()


def _looks_like_notebooklm_markdown(text: str) -> bool:
    if len(text) < 240:
        return False
    reject_markers = ["我暂时无法回答", "refresh", "重试", "keyboard_arrow_down", "欢迎试用"]
    if any(marker in text for marker in reject_markers):
        return False
    markers = ["摘要", "核心观点", "来源", "重要细节", "待复核", "风险"]
    return sum(1 for marker in markers if marker in text) >= 3


def _result_markdown_path(job_dir: Path, manifest: dict[str, Any]) -> Path:
    raw = str(manifest.get("result_path") or job_dir / "result.md")
    return Path(raw)


def ingest_results(limit: int, write_wiki_raw: bool) -> list[dict[str, Any]]:
    ingested: list[dict[str, Any]] = []
    for job_dir, manifest in iter_jobs(None):
        if len(ingested) >= limit:
            break
        if str(manifest.get("status")) == "ingested":
            continue
        result_path = _result_markdown_path(job_dir, manifest)
        if not result_path.is_file():
            continue
        markdown = result_path.read_text(encoding="utf-8").strip()
        if not markdown:
            continue

        wiki_raw_path = _write_wiki_raw(manifest, markdown) if write_wiki_raw else None
        _mark_news_row_ingested(manifest, markdown, wiki_raw_path)
        manifest["status"] = "ingested"
        manifest["ingested_at"] = _now_iso()
        manifest["wiki_raw_path"] = str(wiki_raw_path) if wiki_raw_path else ""
        _write_manifest(job_dir, manifest)
        ingested.append(
            {
                "job_id": manifest["job_id"],
                "msg_id": manifest["msg_id"],
                "wiki_raw_path": str(wiki_raw_path) if wiki_raw_path else None,
            }
        )
    return ingested


def _write_wiki_raw(manifest: dict[str, Any], markdown: str) -> Path:
    category = _classify_finance_raw_category(manifest, markdown)
    raw_root = WIKI_RAW_BASE / category
    raw_root.mkdir(parents=True, exist_ok=True)
    date_prefix = str(manifest.get("pub_date") or datetime.now().date().isoformat())[:10]
    title = _safe_slug(str(manifest.get("title") or "知识星球-NotebookLM"), limit=90)
    path = raw_root / f"zsxq-notebooklm-{date_prefix}-{title}-{_short_hash(manifest['job_id'])}.md"
    source_lines = "\n".join(f"- `{Path(source['path']).name}`" for source in manifest.get("sources", []))
    content = (
        "---\n"
        f"title: {manifest.get('title') or '知识星球 NotebookLM'}\n"
        f"category: {category}\n"
        "source: zsxq-notebooklm\n"
        "generated_by: notebooklm\n"
        f"created: {_now_iso()}\n"
        f"msg_id: {manifest.get('msg_id')}\n"
        f"group_name: {manifest.get('group_name')}\n"
        "---\n\n"
        "## 来源文件\n\n"
        f"{source_lines}\n\n"
        f"{markdown}\n"
    )
    path.write_text(content, encoding="utf-8")
    return path


def _classify_finance_raw_category(manifest: dict[str, Any], markdown: str) -> str:
    text = f"{manifest.get('title') or ''}\n{markdown}".lower()
    rules: list[tuple[str, list[str]]] = [
        ("交易规则", ["交易规则", "买入规则", "卖出规则", "止损", "仓位", "回撤控制", "风控"]),
        ("投资复盘", ["复盘", "交易复盘", "投资复盘", "错因", "反思"]),
        ("方法论", ["方法论", "框架", "体系", "原则", "选股方法", "研究方法"]),
        ("政策", ["政策", "监管", "国常会", "发改委", "财政部", "央行", "证监会"]),
        ("宏观分析", ["宏观", "经济", "通胀", "利率", "汇率", "社融", "pmi", "gdp", "美联储"]),
        ("AI算力", ["ai算力", "算力", "gpu", "hbm", "服务器", "数据中心", "光模块", "液冷", "英伟达", "英伟达", "nvidia"]),
        ("新能源", ["新能源", "光伏", "风电", "储能", "锂电", "电池", "逆变器", "充电桩", "新能源车"]),
        ("金融地产", ["银行", "保险", "券商", "地产", "房地产", "央企红利", "红利", "高股息", "中特估"]),
        ("消费医药", ["消费", "白酒", "食品饮料", "医药", "医疗", "创新药", "cxo", "中药"]),
        ("周期行业", ["煤炭", "钢铁", "有色", "铜", "铝", "化工", "原油", "航运", "周期"]),
        ("高端制造", ["机器人", "军工", "航天", "航空", "半导体设备", "工业母机", "智能制造", "工程机械"]),
        ("个股分析", ["股票代码", "公司", "估值", "业绩", "营收", "利润", "pe", "pb", ".sh", ".sz", ".bj"]),
        ("市场热点", ["市场热点", "热点", "板块", "主题", "行情", "指数", "风格", "避风港"]),
        ("每日信息汇总", ["每日信息", "早报", "日报", "资讯汇总", "新闻汇总"]),
    ]
    scored: list[tuple[int, str]] = []
    for category, keywords in rules:
        score = sum(1 for keyword in keywords if keyword.lower() in text)
        if score:
            scored.append((score, category))
    if scored:
        scored.sort(key=lambda item: (-item[0], item[1]))
        return scored[0][1]
    fallback = os.environ.get("ZSXQ_NOTEBOOKLM_FALLBACK_CATEGORY", "市场热点").strip()
    return fallback if fallback in FINANCE_RAW_CATEGORIES else "市场热点"


def _mark_news_row_ingested(manifest: dict[str, Any], markdown: str, wiki_raw_path: Path | None) -> None:
    msg_id = str(manifest["msg_id"])
    with psycopg.connect(**DB_CONFIG) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT content, extended_fields FROM news_data WHERE msg_id = %s", (msg_id,))
            row = cur.fetchone()
            if row is None:
                return
            content, extended_fields = row
            data = _load_jsonish(extended_fields)
            zsxq = data.setdefault("zsxq", {})
            if isinstance(zsxq, dict):
                zsxq["notebooklm"] = {
                    "status": "ingested",
                    "job_id": manifest["job_id"],
                    "ingested_at": _now_iso(),
                    "result_path": str(manifest.get("result_path") or ""),
                    "wiki_raw_path": str(wiki_raw_path) if wiki_raw_path else "",
                }
                attachments = zsxq.get("attachments")
                if isinstance(attachments, list):
                    for source in manifest.get("sources", []):
                        index = source.get("attachment_index")
                        if isinstance(index, int) and 0 <= index < len(attachments) and isinstance(attachments[index], dict):
                            attachments[index]["notebooklm"] = zsxq["notebooklm"]

            new_content = (
                f"{content or ''}\n\n"
                f"[NotebookLM 提取内容]\n"
                f"{markdown}\n"
            ).strip()
            cur.execute(
                """
                UPDATE news_data
                SET content = %s,
                    extended_fields = %s,
                    updated_at = now()
                WHERE msg_id = %s
                """,
                (new_content, Jsonb(data), msg_id),
            )
        conn.commit()


def run_compile() -> dict[str, Any]:
    cmd = [
        sys.executable,
        str(WORKSPACE_ROOT / "scripts" / "wiki_compile_router.py"),
        "--domains",
        "finance",
        "--tiers",
        "all",
        "--json",
    ]
    proc = subprocess.run(cmd, cwd=str(WORKSPACE_ROOT), text=True, capture_output=True, timeout=7200)
    return {
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-2000:],
        "stderr_tail": proc.stderr[-2000:],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="统一处理知识星球文件/MP3 -> NotebookLM -> Markdown/Wiki raw")
    parser.add_argument(
        "--mode",
        choices=("prepare", "browser", "ingest", "upload", "finalize", "run"),
        default="run",
        help="prepare=生成任务；browser=NotebookLM UI 自动化；ingest=导入 result.md；upload=prepare+browser；finalize=browser+ingest；run=prepare+browser+ingest",
    )
    parser.add_argument(
        "--groups",
        default=os.environ.get("ZSXQ_NOTEBOOKLM_GROUPS"),
        help="逗号分隔 group_id:name；默认基业长青+金斧头",
    )
    parser.add_argument("--scan-limit", type=int, default=int(os.environ.get("ZSXQ_NOTEBOOKLM_SCAN_LIMIT", "80")))
    parser.add_argument("--limit", type=int, default=int(os.environ.get("ZSXQ_NOTEBOOKLM_LIMIT", "6")))
    parser.add_argument("--no-wiki-raw", action="store_true", help="只更新 DB，不写 Wiki raw")
    parser.add_argument("--compile", action="store_true", help="ingest 后运行 finance Wiki 编译路由")
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    groups = _parse_groups(args.groups)
    result: dict[str, Any] = {
        "status": "success",
        "mode": args.mode,
        "groups": [{"id": group.id, "name": group.name} for group in groups],
        "job_root": str(JOB_ROOT),
    }

    if args.mode in {"prepare", "upload", "run"}:
        result["prepared"] = prepare_jobs(groups, args.scan_limit, args.limit)

    if args.mode in {"browser", "upload", "finalize", "run"}:
        result["browser"] = run_browser_worker(args.limit)
        if any(
            str(item.get("status") or "") in {"browser_unavailable", "browser_error"}
            or str(item.get("status") or "").endswith("_error")
            for item in result["browser"]
        ):
            result["status"] = "browser_error"

    if args.mode in {"ingest", "finalize", "run"}:
        result["ingested"] = ingest_results(args.limit, write_wiki_raw=not args.no_wiki_raw)

    if args.compile and result.get("ingested"):
        result["compile"] = run_compile()
        if result["compile"]["returncode"] != 0:
            result["status"] = "compile_error"

    print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
