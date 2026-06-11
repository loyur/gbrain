#!/usr/bin/env python3
"""Enrich brokerage reports in news_data with full text.

Derive 东方财富 PDF URLs from infoCode/attachUrl/encodeUrl/raw fields,
download PDFs, extract text with pdfminer.six, and update news_data.content.

When PDF extraction yields too little text (< min_content_chars),
fall back to the web HTML version at
https://data.eastmoney.com/report/info/{infoCode}.html and extract
the ``.ctx-content`` block or ``zwinfo.notice_content`` field.

The script is intentionally conservative: it only updates rows whose extracted
full text is longer than the configured threshold, and it records run statistics
under state/rainevo/.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import logging
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote, urljoin

import psycopg
import requests
from bs4 import BeautifulSoup
from pdfminer.high_level import extract_text as pdf_extract_text
from pathlib import Path

from skills.SupremeFormless.data.crawlers.zsxq_attachment_extractor import CACHE_DIR
from psycopg.rows import dict_row
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

WORKSPACE = Path(__file__).resolve().parents[1]
DB_URL = "postgresql://postgres@127.0.0.1:5432/supremeformless"
RAINEVO_DIR = WORKSPACE / "state/rainevo"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json,application/pdf,*/*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

WHITESPACE_RE = re.compile(r"\s+")
HTML_TAG_RE = re.compile(r"<[^>]+>")
NOTICE_CONTENT_RE = re.compile(r'"notice_content"\s*:\s*"((?:[^"\\]|\\.)*)"')
logger = logging.getLogger("report_fulltext_enricher")


@dataclass(slots=True)
class RunStats:
    eastmoney_checked: int = 0
    eastmoney_updated: int = 0
    eastmoney_failed: int = 0
    eastmoney_html_fallback: int = 0
    errors: list[str] = field(default_factory=list)
    eastmoney_updates: list[dict[str, Any]] = field(default_factory=list)


class ReportFulltextEnricher:
    def __init__(
        self,
        db_url: str = DB_URL,
        eastmoney_limit: int = 20,
        min_content_chars: int = 500,
        dry_run: bool = False,
    ) -> None:
        self.db_url = db_url
        self.eastmoney_limit = eastmoney_limit
        self.min_content_chars = min_content_chars
        self.dry_run = dry_run
        self.session = self._new_session()
        self.stats = RunStats()

    @staticmethod
    def _new_session() -> requests.Session:
        session = requests.Session()
        session.headers.update(HEADERS)
        retry = Retry(
            total=2,
            connect=2,
            read=2,
            backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET", "POST"]),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    @staticmethod
    def clean_text(value: str) -> str:
        value = html.unescape(value or "")
        value = HTML_TAG_RE.sub(" ", value)
        value = value.replace("\u3000", " ")
        value = WHITESPACE_RE.sub(" ", value)
        return value.strip()

    def connect(self):
        return psycopg.connect(self.db_url, row_factory=dict_row)

    def update_news_content(self, row_id: int, content: str, extra_patch: dict[str, Any]) -> None:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE news_data
                    SET content = %s,
                        content_hash = %s,
                        extended_fields = coalesce(extended_fields, '{}'::jsonb) || %s::jsonb,
                        fetched_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (
                        content,
                        hashlib.sha256(content.encode("utf-8")).hexdigest(),
                        json.dumps(extra_patch, ensure_ascii=False),
                        row_id,
                    ),
                )
            conn.commit()

    def fetch_eastmoney_rows(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, msg_id, title, content, source_url, url, extended_fields
                    FROM news_data
                    WHERE source = '东方财富研报'
                      AND length(coalesce(content, '')) < %s
                    ORDER BY fetched_at DESC NULLS LAST, id DESC
                    LIMIT %s
                    """,
                    (self.min_content_chars, self.eastmoney_limit),
                )
                return list(cur.fetchall())

    @staticmethod
    def flatten_values(value: Any) -> Iterable[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            out: list[str] = []
            for nested in value.values():
                out.extend(ReportFulltextEnricher.flatten_values(nested))
            return out
        if isinstance(value, list):
            out = []
            for nested in value:
                out.extend(ReportFulltextEnricher.flatten_values(nested))
            return out
        return [str(value)]

    def eastmoney_pdf_candidates(self, row: dict[str, Any]) -> list[str]:
        fields = row.get("extended_fields") or {}
        raw = fields.get("raw") if isinstance(fields, dict) else {}
        values = list(self.flatten_values(fields))
        candidates: list[str] = []
        for value in values:
            value = str(value).strip()
            if not value:
                continue
            if ".pdf" in value.lower() and value.startswith("http"):
                candidates.append(value)
            if "AP" in value:
                for info_code in re.findall(r"AP\d{12,24}", value):
                    candidates.extend(self.make_eastmoney_pdf_urls(info_code))
        for key in ("infoCode", "INFOCODE", "info_code"):
            info_code = None
            if isinstance(raw, dict):
                info_code = raw.get(key)
            if not info_code and isinstance(fields, dict):
                info_code = fields.get(key) or fields.get("info_code")
            if info_code:
                candidates.extend(self.make_eastmoney_pdf_urls(str(info_code)))
        # Some detail URLs include infoCode directly.
        for value in (row.get("url"), row.get("source_url")):
            if value:
                for info_code in re.findall(r"AP\d{12,24}", str(value)):
                    candidates.extend(self.make_eastmoney_pdf_urls(info_code))
        deduped: list[str] = []
        seen: set[str] = set()
        for url in candidates:
            if url not in seen:
                seen.add(url)
                deduped.append(url)
        return deduped

    @staticmethod
    def _extract_info_code(row: dict[str, Any]) -> str | None:
        """Extract infoCode from row fields. Priority: extended_fields.info_code > raw.infoCode > URL regex."""
        fields = row.get("extended_fields") or {}
        # Direct field
        for key in ("info_code", "infoCode", "INFOCODE"):
            val = fields.get(key)
            if val:
                return str(val).strip()
        # Inside raw dict
        raw = fields.get("raw")
        if isinstance(raw, dict):
            for key in ("infoCode", "INFOCODE", "info_code"):
                val = raw.get(key)
                if val:
                    return str(val).strip()
        # From URL
        for value in (row.get("url"), row.get("source_url")):
            if value:
                m = re.search(r"AP\d{12,24}", str(value))
                if m:
                    return m.group(0)
        return None

    @staticmethod
    def make_eastmoney_pdf_urls(info_code: str) -> list[str]:
        info_code = info_code.strip()
        if not info_code:
            return []
        prefixed = info_code if info_code.startswith("H3_") else f"H3_{info_code}"
        # The query timestamp is not validated by dfcfw for current research PDFs;
        # keeping multiple shapes makes the fetcher robust to historical rows.
        now_ms = int(time.time() * 1000)
        return [
            f"https://pdf.dfcfw.com/pdf/{prefixed}_1.pdf?{now_ms}.pdf",
            f"https://pdf.dfcfw.com/pdf/{prefixed}_1.pdf",
            f"https://pdf.dfcfw.com/pdf/{prefixed}.pdf?{now_ms}.pdf",
            f"https://pdf.dfcfw.com/pdf/{prefixed}.pdf",
        ]

    def fetch_pdf_text(self, url: str) -> str:
        resp = self.session.get(url, headers={"Referer": "https://data.eastmoney.com/report/"}, timeout=35)
        if resp.status_code != 200 or not resp.content.startswith(b"%PDF"):
            return ""
        text = pdf_extract_text(io.BytesIO(resp.content))
        return self.clean_text(text)

    def fetch_eastmoney_html_text(self, info_code: str) -> str:
        """Fetch the web HTML version of the report as a fallback when PDF extraction fails.

        Strategy:
        1. Try to extract ``zwinfo.notice_content`` from the JS variable block (contains full text).
        2. Fall back to CSS selector ``.ctx-content`` inner text.

        Returns cleaned text or empty string on failure.
        """
        info_code = info_code.strip()
        if not info_code:
            return ""

        url = f"https://data.eastmoney.com/report/info/{info_code}.html"
        try:
            resp = self.session.get(url, timeout=20)
            if resp.status_code != 200:
                logger.debug("eastmoney HTML fallback status=%d for %s", resp.status_code, info_code)
                return ""
            raw_html = resp.text

            # Strategy 1: Extract notice_content from zwinfo JSON block
            m = NOTICE_CONTENT_RE.search(raw_html)
            if m:
                text = html.unescape(m.group(1))
                # Unescape common JSON escape sequences that survive html.unescape
                text = text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
                text = text.replace("\\u3000", " ")
                text = self.clean_text(text)
                if len(text) >= 100:
                    logger.info("eastmoney HTML fallback via notice_content: %s len=%d", info_code, len(text))
                    return text

            # Strategy 2: CSS selector .ctx-content
            soup = BeautifulSoup(raw_html, "lxml")
            ctx_el = soup.select_one(".ctx-content")
            if ctx_el:
                text = self.clean_text(ctx_el.get_text())
                if len(text) >= 100:
                    logger.info("eastmoney HTML fallback via .ctx-content: %s len=%d", info_code, len(text))
                    return text

            logger.debug("eastmoney HTML fallback found no useful text for %s", info_code)
            return ""
        except Exception as exc:
            logger.debug("eastmoney HTML fallback exception for %s: %s", info_code, exc)
            return ""

    def enrich_eastmoney(self) -> None:
        rows = self.fetch_eastmoney_rows()
        self.stats.eastmoney_checked = len(rows)
        logger.info("eastmoney rows to check: %d", len(rows))
        for row in rows:
            try:
                candidates = self.eastmoney_pdf_candidates(row)
                content = ""
                hit_url = ""
                provider = ""

                # --- Phase 1: Try PDF extraction ---
                for url in candidates:
                    try:
                        content = self.fetch_pdf_text(url)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("eastmoney pdf failed %s: %s", url, exc)
                        content = ""
                    if len(content) >= self.min_content_chars:
                        hit_url = url
                        provider = "eastmoney_pdf"
                        break

                # --- Phase 2: HTML fallback when PDF too short ---
                if not hit_url:
                    info_code = self._extract_info_code(row)
                    if info_code:
                        html_text = self.fetch_eastmoney_html_text(info_code)
                        if len(html_text) >= self.min_content_chars:
                            content = html_text
                            provider = "eastmoney_html_fallback"
                            hit_url = f"https://data.eastmoney.com/report/info/{info_code}.html"
                            self.stats.eastmoney_html_fallback += 1
                            logger.info(
                                "eastmoney HTML fallback success id=%s infoCode=%s len=%d",
                                row["id"], info_code, len(content),
                            )

                if not hit_url:
                    self.stats.eastmoney_failed += 1
                    continue

                patch = {
                    "fulltext_provider": provider,
                    "fulltext_fetched_at": datetime.now().isoformat(timespec="seconds"),
                }
                if provider == "eastmoney_pdf":
                    patch["pdf_url"] = hit_url
                else:
                    patch["html_fallback_url"] = hit_url

                if not self.dry_run:
                    self.update_news_content(int(row["id"]), content, patch)
                self.stats.eastmoney_updated += 1
                self.stats.eastmoney_updates.append(
                    {
                        "id": row["id"],
                        "title": row["title"],
                        "provider": provider,
                        "url": hit_url,
                        "contentLength": len(content),
                    }
                )
                logger.info("eastmoney updated id=%s provider=%s len=%d", row["id"], provider, len(content))
                if self.stats.eastmoney_updated >= self.eastmoney_limit:
                    break
            except Exception as exc:  # noqa: BLE001
                self.stats.eastmoney_failed += 1
                msg = f"eastmoney id={row.get('id')} failed: {exc}"
                logger.warning(msg)
                self.stats.errors.append(msg)

    def write_stats(self) -> Path:
        RAINEVO_DIR.mkdir(parents=True, exist_ok=True)
        path = RAINEVO_DIR / f"report_fulltext_enricher_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        payload = {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "dry_run": self.dry_run,
            "stats": {
                "eastmoney_checked": self.stats.eastmoney_checked,
                "eastmoney_updated": self.stats.eastmoney_updated,
                "eastmoney_failed": self.stats.eastmoney_failed,
                "eastmoney_html_fallback": self.stats.eastmoney_html_fallback,
                "errors": self.stats.errors,
            },
            "eastmoney_updates": self.stats.eastmoney_updates,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    @staticmethod
    def extract_pdf_text_from_path(path: str) -> str:
        """Extract text from a PDF file at the given path.

        Tries PyMuPDF (fitz) first, falls back to pdfminer.six.
        Returns cleaned text or empty string on failure.
        """
        # PyMuPDF / fitz first (fast, reliable)
        try:
            import fitz  # noqa: F811  # PyMuPDF
            doc = fitz.open(path)
            text = "".join(page.get_text() for page in doc)
            doc.close()
            text = ReportFulltextEnricher.clean_text(text)
            if len(text.strip()) >= 100:
                return text
        except Exception:
            pass

        # pdfminer fallback
        try:
            with open(path, "rb") as f:
                text = pdf_extract_text(f)
            text = ReportFulltextEnricher.clean_text(text)
            if len(text.strip()) >= 100:
                return text
        except Exception:
            pass

        return ""

    def _cleanup_extracted_pdf(self, cache_path_str: str) -> bool:
        """Safely delete an extracted PDF from CACHE_DIR.

        Safety checks:
        1. Path resolves under CACHE_DIR
        2. Filename starts with "emr_"
        3. File is a regular .pdf file
        """
        try:
            p = Path(cache_path_str).resolve()
        except Exception:
            logger.warning("Invalid PDF cache path: %s", cache_path_str)
            return False

        if not CACHE_DIR.exists():
            logger.warning("CACHE_DIR does not exist: %s", CACHE_DIR)
            return False

        cache_root = CACHE_DIR.resolve()
        if cache_root not in p.parents and p != cache_root:
            logger.warning("PDF path %s is outside CACHE_DIR %s — skipping deletion", p, cache_root)
            return False

        if not p.name.startswith("emr_"):
            logger.warning("PDF path %s does not start with emr_ — skipping deletion", p)
            return False

        if not p.is_file() or p.suffix.lower() != ".pdf":
            return False

        try:
            size = p.stat().st_size
            p.unlink()
            logger.info("Cleaned up extracted PDF: %s (%d bytes)", p, size)
            return True
        except Exception as exc:
            logger.warning("Failed to clean up PDF %s: %s", p, exc)
            return False

    def enrich_eastmoney_cached_pdfs(self) -> None:
        """Enrich eastmoney reports that have PDFs cached by the crawler.

        Flow:
        1. Query DB for rows with source='东方财富研报' AND pdf_pending='true'
        2. For each row:
           a. Try to extract text from cached PDF at pdf_cache_path
           b. If PDF text is sufficient → update content, mark pdf_pending=false, delete PDF
           c. If PDF text too short or file missing → try HTML fallback via info_code
           d. If HTML fallback sufficient → update content, mark pdf_pending=false, delete PDF
           e. If both fail → keep pdf_pending=true, increment retry count
        """
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, msg_id, title, content, extended_fields
                    FROM news_data
                    WHERE source = %s
                      AND extended_fields ->> 'pdf_pending' = %s
                    ORDER BY id
                    LIMIT %s
                    """,
                    ("东方财富研报", "true", self.eastmoney_limit),
                )
                rows = list(cur.fetchall())

        self.stats.eastmoney_checked = len(rows)
        logger.info("eastmoney cached PDF rows to enrich: %d", len(rows))

        for row in rows:
            try:
                row_id = int(row["id"])
                fields = row.get("extended_fields") or {}
                pdf_cache_path = str(fields.get("pdf_cache_path") or "").strip()
                info_code = str(
                    fields.get("info_code")
                    or fields.get("infoCode")
                    or fields.get("INFOCODE")
                    or ""
                ).strip()
                content = ""
                provider = ""
                extract_ok = False

                # Phase 1: Extract from cached PDF (with path safety check)
                pdf_path_valid = False
                pdf_path = None
                if pdf_cache_path:
                    try:
                        pdf_path = Path(pdf_cache_path).resolve()
                        cache_root = CACHE_DIR.resolve()
                        if cache_root in pdf_path.parents and pdf_path.name.startswith("emr_") and pdf_path.suffix.lower() == ".pdf" and pdf_path.is_file():
                            pdf_path_valid = True
                    except Exception:
                        pass

                if pdf_path_valid:
                    pdf_text = self.extract_pdf_text_from_path(str(pdf_path))
                    if len(pdf_text) >= self.min_content_chars:
                        content = pdf_text
                        provider = "eastmoney_cached_pdf"
                        extract_ok = True
                        logger.info(
                            "eastmoney cached PDF extract success id=%s path=%s len=%d",
                            row_id, pdf_cache_path, len(content),
                        )

                # Phase 2: HTML fallback if PDF extraction failed or too short
                if not extract_ok and info_code:
                    html_text = self.fetch_eastmoney_html_text(info_code)
                    if len(html_text) >= self.min_content_chars:
                        content = html_text
                        provider = "eastmoney_html_fallback"
                        extract_ok = True
                        self.stats.eastmoney_html_fallback += 1
                        logger.info(
                            "eastmoney HTML fallback success id=%s infoCode=%s len=%d",
                            row_id, info_code, len(content),
                        )

                if extract_ok and content:
                    patch = {
                        "fulltext_provider": provider,
                        "pdf_pending": False,
                        "fulltext_fetched_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    if provider == "eastmoney_cached_pdf":
                        patch["pdf_source"] = "cached_pdf"
                    else:
                        patch["pdf_source"] = "html_fallback"

                    if not self.dry_run:
                        self.update_news_content(row_id, content, patch)
                        # Clean up the cached PDF after successful extraction
                        if pdf_cache_path:
                            self._cleanup_extracted_pdf(pdf_cache_path)

                    self.stats.eastmoney_updated += 1
                    self.stats.eastmoney_updates.append({
                        "id": row_id,
                        "title": row["title"],
                        "provider": provider,
                        "contentLength": len(content),
                    })
                else:
                    # Both PDF and HTML fallback failed
                    retry_count = int(fields.get("pdf_retry_count") or 0) + 1
                    fail_patch = {
                        "pdf_extract_failed_at": datetime.now().isoformat(timespec="seconds"),
                        "pdf_retry_count": retry_count,
                    }
                    # Keep pdf_pending=true so it can be retried later
                    # Do NOT delete the PDF
                    logger.warning(
                        "eastmoney cached PDF enrich failed id=%s infoCode=%s retry=%d",
                        row_id, info_code, retry_count,
                    )
                    if not self.dry_run:
                        with self.connect() as conn2:
                            with conn2.cursor() as cur2:
                                cur2.execute(
                                    """
                                    UPDATE news_data
                                    SET extended_fields = coalesce(extended_fields, '{}'::jsonb) || %s::jsonb,
                                        updated_at = NOW()
                                    WHERE id = %s
                                    """,
                                    (json.dumps(fail_patch, ensure_ascii=False), row_id),
                                )
                            conn2.commit()
                    self.stats.eastmoney_failed += 1

                if self.stats.eastmoney_updated >= self.eastmoney_limit:
                    break

            except Exception as exc:
                self.stats.eastmoney_failed += 1
                msg = f"eastmoney cached PDF enrich failed id={row.get('id')}: {exc}"
                logger.warning(msg, exc_info=True)
                self.stats.errors.append(msg)

    def run(self) -> dict[str, Any]:
        self.enrich_eastmoney()
        stats_path = self.write_stats()
        return {
            "status": "ok",
            "stats_path": str(stats_path),
            "eastmoney_updated": self.stats.eastmoney_updated,
            "eastmoney_html_fallback": self.stats.eastmoney_html_fallback,
            "errors": self.stats.errors,
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Enrich report full text into dxwx.news_data")
    parser.add_argument("--db-url", default=DB_URL)
    parser.add_argument("--eastmoney-limit", type=int, default=20)
    parser.add_argument("--min-content-chars", type=int, default=500)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--mode",
        choices=("enricher", "cached"),
        default="enricher",
        help="enricher (default): online download+extract; cached: use crawler-downloaded cache",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    enricher = ReportFulltextEnricher(
        db_url=args.db_url,
        eastmoney_limit=args.eastmoney_limit,
        min_content_chars=args.min_content_chars,
        dry_run=args.dry_run,
    )
    try:
        if args.mode == "cached":
            enricher.enrich_eastmoney_cached_pdfs()
        else:
            enricher.enrich_eastmoney()
        stats_path = enricher.write_stats()
        result = {
            "status": "ok",
            "mode": args.mode,
            "stats_path": str(stats_path),
            "eastmoney_checked": enricher.stats.eastmoney_checked,
            "eastmoney_updated": enricher.stats.eastmoney_updated,
            "eastmoney_failed": enricher.stats.eastmoney_failed,
            "eastmoney_html_fallback": enricher.stats.eastmoney_html_fallback,
            "errors": enricher.stats.errors,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("report fulltext enrichment failed")
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
