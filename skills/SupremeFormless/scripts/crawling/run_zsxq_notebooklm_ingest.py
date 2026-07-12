"""Prepare and ingest ZSXQ attachments through local tooling + LLM summarization.

This script unifies the old NotebookLM upload/follow-up jobs into one local
pipeline. The reliable path is:

1. scan recent ZSXQ rows in news_data;
2. ensure PDF/DOC/DOCX/TXT/audio attachments are downloaded locally;
3. extract text locally (pymupdf/python-docx/faster-whisper) per source;
4. summarize the combined text into structured Markdown via the shared LLM
   caller (deepseek by default, no Google dependency);
5. ingest the Markdown into news_data and Finance Wiki raw.

Originally this delegated conversion to Google NotebookLM. Since 2026-06-23 the
flow runs fully on local tools plus an OpenAI-compatible LLM, so NotebookLM and
Google models are no longer involved.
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
from concurrent.futures import ThreadPoolExecutor, as_completed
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

from skills.SupremeFormless.core.llm import call_llm_str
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
# 铁律：源文档只进 macraw。raw 根对齐 rainevo wiki_manager 的 RAW_ROOT（memory/macraw）。
WIKI_RAW_BASE = (
    WORKSPACE_ROOT
    / "skills"
    / "rainevo"
    / "memory"
    / "macraw"
    / "finance"
    / "raw"
)
# 板块白名单权威基准：macraw/finance/index.md。不得额外新增。
FINANCE_RAW_CATEGORIES = {
    "AI算力",
    "个股分析",
    "交易规则",
    "周期行业",
    "宏观研究",
    "政策",
    "散户情绪",
    "新能源",
    "方法论",
    "每日信息汇总",
    "每日简报",
    "消费医药",
    "金融地产",
    "高端制造",
}

# Parallel audio transcription workers. Default 2 (faster-whisper tiny ~150MB each).
# Set ZSXQ_AUDIO_PARALLEL=1 to disable parallelism (serial fallback, used by cron
# wrapper to avoid CPU contention with jetsam-prone long runs).
AUDIO_PARALLEL_WORKERS = max(1, int(os.environ.get("ZSXQ_AUDIO_PARALLEL", "2")))

# ── Runtime memory guard for audio parallel workers ─────────────────────
import platform

_PAGE_SIZE: int | None = None

def _macos_page_size() -> int:
    global _PAGE_SIZE
    if _PAGE_SIZE is None:
        try:
            _PAGE_SIZE = int(
                subprocess.run(
                    ["sysctl", "-n", "hw.pagesize"],
                    capture_output=True, text=True, timeout=5,
                ).stdout.strip()
            )
        except Exception:
            _PAGE_SIZE = 16384
    return _PAGE_SIZE


def _get_available_memory_mb() -> float | None:
    """Return available (free + inactive) memory in MB, or None if unknown."""
    if sys.platform != "darwin":
        return None
    try:
        result = subprocess.run(
            ["sysctl", "-n", "vm.page_free_count", "vm.page_speculative_count",
             "vm.page_inactive_count"],
            capture_output=True, text=True, timeout=5,
        )
        parts = result.stdout.strip().splitlines()
        if len(parts) >= 3:
            page_size = _macos_page_size()
            free = int(parts[0].strip())
            spec = int(parts[1].strip())
            inactive = int(parts[2].strip())
            total_pages = free + spec + inactive
            return (total_pages * page_size) / (1024 * 1024)
        free_result = subprocess.run(
            ["sysctl", "-n", "vm.page_free_count"],
            capture_output=True, text=True, timeout=5,
        )
        free = int(free_result.stdout.strip())
        return (free * _macos_page_size()) / (1024 * 1024)
    except Exception:
        return None


def _compute_audio_parallel_workers(mem_available_mb: float | None, audio_file_count: int) -> int:
    """Dynamically cap audio parallel workers based on available memory."""
    env_val = os.environ.get("ZSXQ_AUDIO_PARALLEL", "")
    if env_val and env_val.strip():
        return AUDIO_PARALLEL_WORKERS

    if audio_file_count <= 1:
        return 1

    if mem_available_mb is None:
        return AUDIO_PARALLEL_WORKERS

    RESERVED_SYSTEM_MB = float(os.environ.get("ZSXQ_MEM_RESERVED_MB", "1500"))
    PER_WORKER_BUDGET_MB = float(os.environ.get("ZSXQ_WHISPER_WORKER_MB", "800"))
    MEM_HARD_FLOOR_MB = float(os.environ.get("ZSXQ_MEM_FLOOR_MB", "2000"))

    usable = mem_available_mb - RESERVED_SYSTEM_MB
    if usable <= MEM_HARD_FLOOR_MB:
        return 1

    max_workers = int(usable / PER_WORKER_BUDGET_MB)
    return max(1, min(AUDIO_PARALLEL_WORKERS, max_workers))


LLM_SUMMARY_MAX_TOKENS = int(os.environ.get("ZSXQ_SUMMARY_MAX_TOKENS", "4096"))
LLM_SUMMARY_TEMPERATURE = float(os.environ.get("ZSXQ_SUMMARY_TEMPERATURE", "0.2"))
LLM_SUMMARY_MODEL = os.environ.get("ZSXQ_SUMMARY_MODEL", "").strip() or None
# Hard cap on extracted text fed to the LLM (characters). Longer docs are truncated.
LLM_INPUT_CHAR_LIMIT = int(os.environ.get("ZSXQ_SUMMARY_INPUT_CHAR_LIMIT", "60000"))


PROMPT_TEMPLATE = """请基于当前 sources 生成一份可直接进入 Obsidian/Wiki raw 的 Markdown 笔记。

硬性要求：
1. 只使用 sources 中明确出现的信息，不要补充外部知识。
2. 使用中文，保留关键数字、时间、公司名、股票代码、行业链条和因果关系。
3. 关键结论后标注来源文件名；不确定内容放到“待复核”。
4. 不要写宣传文，不要夸大确定性。
5. 输出纯 Markdown，不要包裹在代码块里。

建议结构：
---
title: <标题>
source: zsxq-local
generated_by: local-llm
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


def _ingested_done(attachment: dict[str, Any]) -> bool:
    """True when an attachment has already been turned into Markdown locally.

    Kept under the historical ``notebooklm`` key so rows processed by the old
    NotebookLM pipeline are not reprocessed.
    """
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
            if not isinstance(attachment, dict) or _ingested_done(attachment):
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
            "schema_version": 2,
            "job_id": job_id,
            "status": "prepared",
            "created_at": _now_iso(),
            "msg_id": msg_id,
            "title": title,
            "group_id": first.group_id,
            "group_name": first.group_name,
            "pub_date": first.pub_date,
            "source_url": first.source_url,
            "pipeline": "local-extract-llm",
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


# ── Local text extraction ─────────────────────────────────────────────────────


def _transcribe_audio(path: Path) -> str:
    """Transcribe audio locally using faster-whisper.

    Tuned for long research-podcast audio on Apple Silicon CPU (no CUDA/Metal):
    - tiny model (39M) ~3-4x faster than small; adequate for zh summaries
    - explicit cpu_threads to saturate cores (ctranslate2 has no Metal here)
    - per-file timeout scales with audio size so long files aren't误杀
    """
    fw_script = r"""
import os, sys
from faster_whisper import WhisperModel
model_name = os.environ.get("ZSXQ_FASTER_WHISPER_MODEL", "tiny")
language = os.environ.get("ZSXQ_AUDIO_LANGUAGE", "zh") or None
cpu_threads = int(os.environ.get("ZSXQ_WHISPER_CPU_THREADS", "0")) or None
model = WhisperModel(model_name, device="auto", compute_type="int8",
                     cpu_threads=cpu_threads, num_workers=1)
segments, info = model.transcribe(sys.argv[1], language=language, vad_filter=True)
print("\n".join(segment.text.strip() for segment in segments if segment.text and segment.text.strip()))
"""
    fw_env = os.environ.copy()
    fw_env["ZSXQ_FASTER_WHISPER_MODEL"] = "tiny"
    fw_env["ZSXQ_AUDIO_LANGUAGE"] = "zh"
    # Use all physical cores; ctranslate2 default already does but be explicit
    # so parallel=1 runs still saturate the CPU for a single file.
    _cpu_threads = os.environ.get("ZSXQ_WHISPER_CPU_THREADS")
    if not _cpu_threads:
        _cpu_threads = str(os.cpu_count() or 8)
    fw_env["ZSXQ_WHISPER_CPU_THREADS"] = _cpu_threads
    # Scale per-file timeout by audio size: ~1MB/min voice mp3 → 120s per MB,
    # floor 600s (tiny model should be faster), cap 2400s (40min hard ceiling).
    try:
        _size_mb = path.stat().st_size / (1024 * 1024)
    except OSError:
        _size_mb = 8.0
    _timeout = max(600, min(2400, int(120 * _size_mb)))
    fw_proc = subprocess.run(
        [sys.executable, "-c", fw_script, str(path)],
        capture_output=True,
        text=True,
        timeout=_timeout,
        env=fw_env,
        check=False,
    )
    if fw_proc.returncode != 0:
        raise RuntimeError(
            f"faster-whisper failed rc={fw_proc.returncode} stderr={fw_proc.stderr[-1500:]}"
        )
    out = (fw_proc.stdout or "").strip()
    if not out:
        raise RuntimeError("faster-whisper returned empty transcription")
    return out


def _extract_text(path: Path, ext: str, extractor: ZsxqAttachmentExtractor) -> str:
    """Extract plain text from a local attachment file.

    PDF: try pymupdf (fitz) first — fast, memory-safe, handles most PDFs including
    tall single-page layouts that make pdfminer/docling OOM. Fall back to the shared
    extractor (pdfminer → docling). Scanned/image-only PDFs fall back to tesseract OCR
    with adaptive DPI to avoid jetsam on oversized pages.
    """
    ext = ext.lower()
    if ext in AUDIO_EXTENSIONS:
        try:
            text = _transcribe_audio(path)
            if text:
                return text
        except Exception as exc:
            print(f"[extract] faster-whisper failed {path.name}: {exc}", file=sys.stderr)
        # fallback: extractor's own audio pipeline (SenseVoice / faster-whisper)
        text = extractor._extract_text(path, ext) or ""
        return text

    # PDF: try fitz first (memory-safe), then the shared extractor
    if ext == ".pdf":
        text = _extract_pdf_with_fitz(path)
        if text and len(text.strip()) >= 100:
            return text
        # fitz failed or too little text — try the shared extractor (pdfminer/docling)
        text = extractor._extract_text(path, ext) or ""
    else:
        text = extractor._extract_text(path, ext) or ""

    # PDF: if still empty/gibberish after fitz + extractor, try OCR
    if ext == ".pdf" and len(text.strip()) < 100:
        ocr_text = _ocr_pdf_safe(path)
        if ocr_text and len(ocr_text.strip()) > len(text.strip()):
            print(f"[extract] OCR recovered {len(ocr_text)} chars from {path.name}", file=sys.stderr)
            return ocr_text
    return text


def _extract_pdf_with_fitz(path: Path) -> str:
    """Fast PDF text extraction via pymupdf (fitz). Returns empty string on failure."""
    try:
        import fitz  # pymupdf
        doc = fitz.open(path)
        parts: list[str] = []
        for page in doc:
            t = page.get_text().strip()
            if t:
                parts.append(t)
        doc.close()
        return "\n\n".join(parts)
    except Exception:
        return ""


# Max rendered pixels per page before downscaling DPI (50M px = ~150MB RGB at 300DPI A4)
_OCR_MAX_PIXELS = 50_000_000
_OCR_DPI_FLOOR = 72  # never go below 72 DPI — lower is useless for OCR


def _ocr_pdf_safe(path: Path) -> str:
    """OCR a PDF page-by-page with adaptive DPI to prevent jetsam on oversized pages.

    Each page's pixmap/PIL image is freed immediately after tesseract processes it,
    so multi-page PDFs don't accumulate memory.
    """
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = "/opt/homebrew/bin/tesseract"
        import fitz  # pymupdf
        import PIL.Image, io

        doc = fitz.open(path)
        ocr_parts: list[str] = []
        for page_num, page in enumerate(doc):
            # Adaptive DPI: scale down if page is very large (e.g. 504×14228pt long-image)
            # page dimensions in points; at dpi, pixels = pts * dpi / 72
            w_pt, h_pt = page.rect.width, page.rect.height
            for dpi in (300, 200, 150, 100, _OCR_DPI_FLOOR):
                w_px = int(w_pt * dpi / 72)
                h_px = int(h_pt * dpi / 72)
                if w_px * h_px <= _OCR_MAX_PIXELS:
                    break
            else:
                # Even at floor DPI the page is too large — skip it
                print(f"[extract] OCR skip page {page_num + 1}: too large "
                      f"({w_pt:.0f}×{h_pt:.0f}pt) even at {_OCR_DPI_FLOOR} DPI", file=sys.stderr)
                continue

            pix = page.get_pixmap(dpi=dpi)
            img_bytes = pix.tobytes("png")
            pil_img = PIL.Image.open(io.BytesIO(img_bytes))
            page_text = pytesseract.image_to_string(pil_img, lang="chi_sim+eng")
            pil_img.close()
            del pix, img_bytes, pil_img
            if page_text.strip():
                ocr_parts.append(f"--- 第{page_num + 1}页 ---\n{page_text.strip()}")
        doc.close()
        return "\n\n".join(ocr_parts)
    except Exception as exc:
        print(f"[extract] OCR fallback failed for {path.name}: {exc}", file=sys.stderr)
        return ""


# ── LLM summarization ─────────────────────────────────────────────────────────


def _summarize_with_llm(title: str, combined_text: str, prompt_template: str) -> str:
    """Turn extracted source text into structured Markdown via the shared LLM caller."""
    truncated = combined_text[:LLM_INPUT_CHAR_LIMIT]
    if len(combined_text) > LLM_INPUT_CHAR_LIMIT:
        truncated += f"\n\n[... 原文已截断，完整长度 {len(combined_text)} 字符 ...]"

    prompt = prompt_template.replace("<标题>", title)
    user_prompt = f"{prompt}\n\n## 以下是提取出的来源文本\n\n{truncated}"
    kwargs: dict[str, Any] = {
        "max_tokens": LLM_SUMMARY_MAX_TOKENS,
        "temperature": LLM_SUMMARY_TEMPERATURE,
    }
    if LLM_SUMMARY_MODEL:
        kwargs["model"] = LLM_SUMMARY_MODEL
    return call_llm_str(
        user_prompt,
        system_prompt="你是严谨的A股研究助理，只输出结构化中文 Markdown 笔记，不要包裹在代码块里。",
        **kwargs,
    )


# ── Local pipeline worker ─────────────────────────────────────────────────────


def run_local_worker(limit: int) -> list[dict[str, Any]]:
    """Extract text locally and summarize each prepared job in one pass."""
    extractor = ZsxqAttachmentExtractor()
    processed: list[dict[str, Any]] = []
    statuses = {"prepared", "extract_error", "summary_error"}

    for job_dir, manifest in iter_jobs(statuses):
        if len(processed) >= limit:
            break
        try:
            sources = manifest.get("sources", [])
            if not sources:
                manifest["status"] = "extract_error"
                manifest["error"] = "no sources to extract"
                manifest["error_at"] = _now_iso()
                _write_manifest(job_dir, manifest)
                processed.append({"job_id": manifest.get("job_id"), "status": "extract_error"})
                continue

            combined_parts: list[str] = []

            # Partition sources into audio vs non-audio for parallel transcription
            audio_sources: list[tuple[int, dict]] = []
            non_audio_sources: list[tuple[int, dict]] = []
            for idx, source in enumerate(sources):
                src_path = Path(str(source.get("path") or ""))
                ext = src_path.suffix.lower() if src_path.is_file() else ""
                if ext in AUDIO_EXTENSIONS:
                    audio_sources.append((idx, source))
                else:
                    non_audio_sources.append((idx, source))

            # Process non-audio sources serially (PDF, DOCX, etc.)
            non_audio_results: dict[int, str] = {}
            for idx, source in non_audio_sources:
                src_path = Path(str(source.get("path") or ""))
                src_name = str(source.get("name") or src_path.name)
                if not src_path.is_file():
                    non_audio_results[idx] = f"[来源 {src_name} 文件缺失，跳过]"
                    source["extracted_chars"] = 0
                    continue
                text = _extract_text(src_path, src_path.suffix.lower(), extractor)
                if text:
                    non_audio_results[idx] = f"### 来源：{src_name}\n\n{text}"
                    source["extracted_chars"] = len(text)
                else:
                    non_audio_results[idx] = f"[来源 {src_name} 未能提取出文本]"
                    source["extracted_chars"] = 0

            # Process audio sources in parallel (faster-whisper tiny ~75MB × N workers)
            audio_results: dict[int, str] = {}
            if audio_sources:
                mem_mb = _get_available_memory_mb()
                effective_workers = _compute_audio_parallel_workers(mem_mb, len(audio_sources))
                print(
                    f"[transcribe] mem_available={mem_mb:.0f}MB "
                    f"parallel={effective_workers} (configured={AUDIO_PARALLEL_WORKERS}) "
                    f"for {len(audio_sources)} audio files",
                    file=sys.stderr,
                )
                if effective_workers <= 1 or len(audio_sources) == 1:
                    # Serial fallback when parallel=1 or only 1 audio file
                    for idx, source in audio_sources:
                        src_path = Path(str(source.get("path") or ""))
                        src_name = str(source.get("name") or src_path.name)
                        if not src_path.is_file():
                            audio_results[idx] = f"[来源 {src_name} 文件缺失，跳过]"
                            source["extracted_chars"] = 0
                            continue
                        text = _extract_text(src_path, src_path.suffix.lower(), extractor)
                        if text:
                            audio_results[idx] = f"### 来源：{src_name}\n\n{text}"
                            source["extracted_chars"] = len(text)
                        else:
                            audio_results[idx] = f"[来源 {src_name} 未能提取出文本]"
                            source["extracted_chars"] = 0
                else:
                    def _extract_one(idx: int, source: dict) -> tuple[int, str]:
                        src_path = Path(str(source.get("path") or ""))
                        src_name = str(source.get("name") or src_path.name)
                        if not src_path.is_file():
                            return idx, f"[来源 {src_name} 文件缺失，跳过]"
                        text = _extract_text(src_path, src_path.suffix.lower(), extractor)
                        if text:
                            source["extracted_chars"] = len(text)
                            return idx, f"### 来源：{src_name}\n\n{text}"
                        source["extracted_chars"] = 0
                        return idx, f"[来源 {src_name} 未能提取出文本]"

                    with ThreadPoolExecutor(max_workers=effective_workers) as pool:
                        futures = {
                            pool.submit(_extract_one, idx, src): (idx, src)
                            for idx, src in audio_sources
                        }
                        for future in as_completed(futures):
                            try:
                                idx, result = future.result()
                                audio_results[idx] = result
                            except Exception as exc:
                                f_idx, f_src = futures[future]
                                f_name = str(f_src.get("name") or "unknown")
                                print(f"[transcribe] audio error for {f_name}: {exc}", file=sys.stderr)
                                audio_results[f_idx] = f"[来源 {f_name} 转写失败: {exc}]"
                                f_src["extracted_chars"] = 0

            # Reassemble in original source order
            all_results = {**non_audio_results, **audio_results}
            for idx in range(len(sources)):
                combined_parts.append(all_results.get(idx, ""))

            combined_text = "\n\n".join(combined_parts).strip()
            manifest["combined_chars"] = len(combined_text)
            manifest["status"] = "extracted"
            manifest["extracted_at"] = _now_iso()
            _write_manifest(job_dir, manifest)

            if not combined_text or len(combined_text) < 40:
                manifest["status"] = "extract_error"
                manifest["error"] = "extracted text too short or empty"
                manifest["error_at"] = _now_iso()
                _write_manifest(job_dir, manifest)
                processed.append({"job_id": manifest.get("job_id"), "status": "extract_error"})
                continue

            prompt_template = Path(manifest["prompt_path"]).read_text(encoding="utf-8")
            markdown = _summarize_with_llm(
                str(manifest.get("title") or manifest["job_id"]),
                combined_text,
                prompt_template,
            )
            markdown = (markdown or "").strip()
            manifest["summarized_at"] = _now_iso()
            if markdown:
                _result_markdown_path(job_dir, manifest).write_text(markdown, encoding="utf-8")
                manifest["status"] = "result_ready"
                manifest["result_ready_at"] = _now_iso()
            else:
                manifest["status"] = "summary_error"
                manifest["error"] = "LLM returned empty summary"
                manifest["error_at"] = _now_iso()
            _write_manifest(job_dir, manifest)
            processed.append({"job_id": manifest.get("job_id"), "status": manifest["status"]})
        except Exception as exc:
            manifest["status"] = "summary_error"
            manifest["error"] = str(exc)
            manifest["error_at"] = _now_iso()
            _write_manifest(job_dir, manifest)
            processed.append(
                {"job_id": manifest.get("job_id"), "status": "summary_error", "error": str(exc)}
            )
    return processed


def iter_jobs(statuses: set[str] | None = None) -> Iterable[tuple[Path, dict[str, Any]]]:
    if not JOB_ROOT.exists():
        return
    for manifest_path in sorted(JOB_ROOT.glob("*/manifest.json")):
        job_dir = manifest_path.parent
        manifest = _load_manifest(job_dir)
        if statuses is None or str(manifest.get("status") or "") in statuses:
            yield job_dir, manifest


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
    title = _safe_slug(str(manifest.get("title") or "知识星球-本地提取"), limit=90)
    path = raw_root / f"zsxq-local-{date_prefix}-{title}-{_short_hash(manifest['job_id'])}.md"
    source_lines = "\n".join(f"- `{Path(source['path']).name}`" for source in manifest.get("sources", []))
    content = (
        "---\n"
        f"title: {manifest.get('title') or '知识星球 本地提取'}\n"
        f"category: {category}\n"
        "source: zsxq-local\n"
        "generated_by: local-llm\n"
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
        ("方法论", ["方法论", "框架", "体系", "原则", "选股方法", "研究方法", "复盘", "交易复盘", "投资复盘", "错因", "反思"]),
        ("政策", ["政策", "监管", "国常会", "发改委", "财政部", "央行", "证监会"]),
        ("宏观研究", ["宏观", "经济", "通胀", "利率", "汇率", "社融", "pmi", "gdp", "美联储"]),
        ("AI算力", ["ai算力", "算力", "gpu", "hbm", "服务器", "数据中心", "光模块", "液冷", "英伟达", "英伟达", "nvidia"]),
        ("新能源", ["新能源", "光伏", "风电", "储能", "锂电", "电池", "逆变器", "充电桩", "新能源车"]),
        ("金融地产", ["银行", "保险", "券商", "地产", "房地产", "央企红利", "红利", "高股息", "中特估"]),
        ("消费医药", ["消费", "白酒", "食品饮料", "医药", "医疗", "创新药", "cxo", "中药"]),
        ("周期行业", ["煤炭", "钢铁", "有色", "铜", "铝", "化工", "原油", "航运", "周期"]),
        ("高端制造", ["机器人", "军工", "航天", "航空", "半导体设备", "工业母机", "智能制造", "工程机械"]),
        ("个股分析", ["股票代码", "公司", "估值", "业绩", "营收", "利润", "pe", "pb", ".sh", ".sz", ".bj"]),
        ("散户情绪", ["市场热点", "热点", "板块", "主题", "行情", "指数", "风格", "避风港", "情绪", "游资", "打板"]),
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
    fallback = os.environ.get("ZSXQ_NOTEBOOKLM_FALLBACK_CATEGORY", "散户情绪").strip()
    return fallback if fallback in FINANCE_RAW_CATEGORIES else "散户情绪"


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
                # Kept under the historical ``notebooklm`` key for backward compatibility
                # with rows processed by the old pipeline.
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
                f"[本地提取摘要]\n"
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
        str(WORKSPACE_ROOT / "skills" / "rainevo" / "scripts" / "wiki_compile_router.py"),
        "--domains",
        "finance",
        "--tiers",
        "all",
        "--json",
    ]
    proc = subprocess.run(cmd, cwd=str(WORKSPACE_ROOT), text=True, capture_output=True, timeout=3600)
    return {
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-2000:],
        "stderr_tail": proc.stderr[-2000:],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="统一处理知识星球文件/MP3 -> 本地提取 -> LLM 摘要 -> Markdown/Wiki raw")
    parser.add_argument(
        "--mode",
        choices=("prepare", "convert", "ingest", "run"),
        default="run",
        help="prepare=生成任务；convert=本地提取+LLM摘要；ingest=导入 result.md；run=prepare+convert+ingest",
    )
    parser.add_argument(
        "--groups",
        default=os.environ.get("ZSXQ_NOTEBOOKLM_GROUPS"),
        help="逗号分隔 group_id:name；默认基业长青+金斧头",
    )
    parser.add_argument("--scan-limit", type=int, default=int(os.environ.get("ZSXQ_NOTEBOOKLM_SCAN_LIMIT", "80")))
    parser.add_argument("--limit", type=int, default=int(os.environ.get("ZSXQ_NOTEBOOKLM_LIMIT", "999")))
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

    if args.mode in {"prepare", "run"}:
        result["prepared"] = prepare_jobs(groups, args.scan_limit, args.limit)

    if args.mode in {"convert", "run"}:
        result["converted"] = run_local_worker(args.limit)
        if any(
            str(item.get("status") or "").endswith("_error")
            for item in result["converted"]
        ):
            result["status"] = "convert_error"

    if args.mode in {"ingest", "run"}:
        result["ingested"] = ingest_results(args.limit, write_wiki_raw=not args.no_wiki_raw)

    if args.compile and result.get("ingested"):
        result["compile"] = run_compile()
        if result["compile"]["returncode"] != 0:
            result["status"] = "compile_error"

    print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
