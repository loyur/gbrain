from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ._shared import (
    RAW_ROOT,
    WIKI_ROOT,
    WORKSPACE_ROOT,
    dump_markdown,
    load_markdown,
    markdown_title,
    today_str,
)


STOCK_MERGE_CATEGORY = "个股分析"
STOCK_CODE_REF_RE = re.compile(
    r"(?:(?P<code>\d{5,6})\.(?P<exchange>SZ|SH|BJ|HK)|(?P<prefix>sz|sh|bj|hk)(?P<code2>\d{5,6}))",
    re.IGNORECASE,
)
STOCK_FILENAME_RE = re.compile(
    r"^(?:(?P<code>\d{5,6})\.(?P<exchange>SZ|SH|BJ|HK)|(?P<prefix>sz|sh|bj|hk)(?P<code2>\d{5,6}))-(?P<name>.+?)(?:\.from_sources)?$",
    re.IGNORECASE,
)
EXCLUDED_COMPILED_NAMES = {"index.md", "log.md", "README.md", "_index.md"}


def _wiki_relative(path: Path) -> str:
    # raw 路径优先剥 RAW_ROOT（macraw），compiled 路径剥 WIKI_ROOT（macwiki）
    for root in (RAW_ROOT, WIKI_ROOT):
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            try:
                return path.resolve().relative_to(root).as_posix()
            except ValueError:
                continue
    try:
        return path.resolve().relative_to(WORKSPACE_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _compiled_ref(path: Path) -> str:
    return path.stem


def _coerce_str_list(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        values = value
    else:
        values = [value]
    result: list[str] = []
    for item in values:
        text = str(item).strip().strip('"').strip("'")
        if text:
            result.append(text)
    return result


def _normalize_stock_ref(value: Any) -> str | None:
    match = STOCK_CODE_REF_RE.search(str(value or ""))
    if not match:
        return None
    code = match.group("code") or match.group("code2")
    exchange = match.group("exchange") or match.group("prefix")
    if not code or not exchange:
        return None
    return f"{code}.{exchange.upper()}"


def _stock_identity_from_compiled(path: Path, frontmatter: dict[str, Any]) -> tuple[str, str] | None:
    stock_code = _normalize_stock_ref(frontmatter.get("stock_code"))
    stock_name = str(frontmatter.get("stock_name") or "").strip()
    match = STOCK_FILENAME_RE.match(path.stem)
    if match:
        code = f"{match.group('code')}.{match.group('exchange').upper()}" if match.group("code") else (
            f"{match.group('code2')}.{match.group('prefix').upper()}"
        )
        name = match.group("name").strip().strip(".-_")
        return stock_code or code, stock_name or name
    if stock_code:
        return stock_code, stock_name or path.stem
    return None


def _theme_keys(frontmatter: dict[str, Any], body: str = "") -> set[str]:
    keys: set[str] = set()
    for key in ("theme", "themes", "topic", "topics", "tags", "related_topics", "concepts"):
        keys.update(_coerce_str_list(frontmatter.get(key)))
    for item in list(keys):
        keys.add(item.strip("#[] "))
    return {item for item in keys if item}


def _source_keys(frontmatter: dict[str, Any]) -> set[str]:
    keys = set(_coerce_str_list(frontmatter.get("sources")))
    provenance = frontmatter.get("provenance")
    if isinstance(provenance, dict):
        keys.update(_coerce_str_list(provenance.get("raw_file")))
        keys.update(_coerce_str_list(provenance.get("raw_files")))
        hashes = provenance.get("source_hashes")
        if isinstance(hashes, dict):
            keys.update(str(key) for key in hashes.keys())
    return {item for item in keys if item}


def _explicit_sector_keys(frontmatter: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for key in ("sector", "sectors", "industry", "industries", "board", "plate"):
        keys.update(_coerce_str_list(frontmatter.get(key)))
    category = str(frontmatter.get("category") or "").strip()
    if category and category != STOCK_MERGE_CATEGORY:
        keys.add(category)
    return {item for item in keys if item}


def _stock_keys(frontmatter: dict[str, Any], path: Path) -> set[str]:
    keys: set[str] = set()
    identity = _stock_identity_from_compiled(path, frontmatter)
    if identity:
        keys.add(identity[0])
    for item in _coerce_str_list(frontmatter.get("related_stocks")):
        normalized = _normalize_stock_ref(item)
        if normalized:
            keys.add(normalized)
    return keys


class CrossRefIndex:
    """Inverted index for compiled-page cross references."""

    def __init__(self, state_dir: Path | None = None, domain: str | None = None):
        self.state_dir = Path(state_dir) if state_dir is not None else WORKSPACE_ROOT / "state"
        self.domain = domain
        self.state_path = self.state_dir / "crossref_index.json"
        self.sector_to_pages: dict[str, set[str]] = {}
        self.theme_to_pages: dict[str, set[str]] = {}
        self.stock_to_pages: dict[str, set[str]] = {}
        self.source_to_pages: dict[str, set[str]] = {}
        self.page_to_refs: dict[str, dict[str, Any]] = {}
        self._load_or_build()

    def _load_or_build(self) -> None:
        if not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if self.domain and isinstance(data.get("domains"), dict):
            data = data.get("domains", {}).get(self.domain, {})
        self.sector_to_pages = self._decode_index(data.get("sector_to_pages"))
        self.theme_to_pages = self._decode_index(data.get("theme_to_pages"))
        self.stock_to_pages = self._decode_index(data.get("stock_to_pages"))
        self.source_to_pages = self._decode_index(data.get("source_to_pages"))
        page_to_refs = data.get("page_to_refs")
        if isinstance(page_to_refs, dict):
            self.page_to_refs = {str(key): dict(value) for key, value in page_to_refs.items() if isinstance(value, dict)}

    @staticmethod
    def _decode_index(value: Any) -> dict[str, set[str]]:
        if not isinstance(value, dict):
            return {}
        result: dict[str, set[str]] = {}
        for key, pages in value.items():
            result[str(key)] = {str(page) for page in pages or [] if str(page).strip()}
        return result

    @staticmethod
    def _encode_index(value: dict[str, set[str]]) -> dict[str, list[str]]:
        return {key: sorted(pages) for key, pages in sorted(value.items())}

    def _iter_compiled_paths(self, compiled_root: Path) -> list[Path]:
        if not compiled_root.exists():
            return []
        return sorted(
            path
            for path in compiled_root.rglob("*.md")
            if path.is_file() and path.name not in EXCLUDED_COMPILED_NAMES
        )

    def _resolve_page_path(self, page_ref: str | Path, compiled_root: Path) -> Path:
        path = Path(str(page_ref).strip())
        candidates: list[Path] = []
        if path.is_absolute():
            candidates.append(path)
        else:
            candidates.extend([
                WIKI_ROOT / path,
                RAW_ROOT / path,
                WORKSPACE_ROOT / path,
                compiled_root / path,
                compiled_root.parent / path,
            ])
        for candidate in candidates:
            if candidate.exists() or str(candidate).endswith(str(path)):
                return candidate
        return candidates[0] if candidates else path

    def _page_record(self, path: Path) -> dict[str, Any] | None:
        if not path.exists() or not path.is_file() or path.name in EXCLUDED_COMPILED_NAMES:
            return None
        try:
            frontmatter, body = load_markdown(path)
        except Exception:
            return None
        identity = _stock_identity_from_compiled(path, frontmatter)
        return {
            "ref": _compiled_ref(path),
            "title": markdown_title(frontmatter, body, path.stem),
            "is_stock": bool(identity),
            "stock_identity": list(identity) if identity else None,
            "sectors": sorted(_explicit_sector_keys(frontmatter)),
            "themes": sorted(_theme_keys(frontmatter, body)),
            "sources": sorted(_source_keys(frontmatter)),
            "stocks": sorted(_stock_keys(frontmatter, path)),
            "related_stocks": sorted(
                stock for stock in (_normalize_stock_ref(item) for item in _coerce_str_list(frontmatter.get("related_stocks"))) if stock
            ),
            "category": str(frontmatter.get("category") or "").strip(),
            "mtime": path.stat().st_mtime,
        }

    def _add_to_index(self, index: dict[str, set[str]], keys: list[str] | set[str], page_key: str) -> None:
        for key in keys:
            if key:
                index.setdefault(str(key), set()).add(page_key)

    def _discard_from_index(self, index: dict[str, set[str]], keys: list[str] | set[str], page_key: str) -> None:
        for key in keys:
            pages = index.get(str(key))
            if not pages:
                continue
            pages.discard(page_key)
            if not pages:
                index.pop(str(key), None)

    def _add_page_record(self, page_key: str, record: dict[str, Any]) -> None:
        self.page_to_refs[page_key] = record
        self._add_to_index(self.sector_to_pages, record.get("sectors") or [], page_key)
        self._add_to_index(self.theme_to_pages, record.get("themes") or [], page_key)
        self._add_to_index(self.stock_to_pages, record.get("stocks") or [], page_key)
        self._add_to_index(self.source_to_pages, record.get("sources") or [], page_key)

    def _remove_page_record(self, page_key: str) -> dict[str, Any] | None:
        record = self.page_to_refs.pop(page_key, None)
        if not record:
            return None
        self._discard_from_index(self.sector_to_pages, record.get("sectors") or [], page_key)
        self._discard_from_index(self.theme_to_pages, record.get("themes") or [], page_key)
        self._discard_from_index(self.stock_to_pages, record.get("stocks") or [], page_key)
        self._discard_from_index(self.source_to_pages, record.get("sources") or [], page_key)
        return record

    def rebuild_full(self, compiled_root: Path, *, dry_run: bool = False) -> dict[str, Any]:
        """Fully rebuild the index and refresh all stock cross-reference frontmatter."""
        self.sector_to_pages = {}
        self.theme_to_pages = {}
        self.stock_to_pages = {}
        self.source_to_pages = {}
        self.page_to_refs = {}
        for path in self._iter_compiled_paths(compiled_root):
            record = self._page_record(path)
            if record is not None:
                self._add_page_record(_wiki_relative(path), record)

        stock_pages = [page_key for page_key, record in self.page_to_refs.items() if record.get("is_stock")]
        updated = self._refresh_cross_references(stock_pages, compiled_root, dry_run=dry_run)
        if not dry_run:
            self.save()
        return {
            "checked": len(self.page_to_refs),
            "updated": len(updated),
            "updated_files": updated,
            "dry_run": dry_run,
            "mode": "full",
        }

    def update_incremental(
        self,
        changed_pages: list[str],
        compiled_root: Path,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Update index entries and cross-references for changed and related pages only."""
        if not self.page_to_refs:
            return self.rebuild_full(compiled_root, dry_run=dry_run)

        page_refs = changed_pages or self.detect_changed_pages(compiled_root)
        if not page_refs:
            return {
                "checked": 0,
                "updated": 0,
                "updated_files": [],
                "changed_pages": [],
                "affected_pages": [],
                "dry_run": dry_run,
                "mode": "incremental",
            }

        affected: set[str] = set()
        changed_keys: list[str] = []
        for page_ref in page_refs:
            path = self._resolve_page_path(page_ref, compiled_root)
            page_key = _wiki_relative(path)
            changed_keys.append(page_key)
            affected.add(page_key)
            affected.update(self.get_related_pages(page_key))
            self._remove_page_record(page_key)
            record = self._page_record(path)
            if record is not None:
                self._add_page_record(page_key, record)
                affected.update(self.get_related_pages(page_key))

        for page_key in list(affected):
            affected.update(self.get_related_pages(page_key))

        existing_affected = {
            page_key
            for page_key in affected
            if page_key in self.page_to_refs and self._resolve_page_path(page_key, compiled_root).exists()
        }
        updated = self._refresh_cross_references(sorted(existing_affected), compiled_root, dry_run=dry_run)
        if not dry_run:
            self.save()
        return {
            "checked": len(existing_affected),
            "updated": len(updated),
            "updated_files": updated,
            "changed_pages": sorted(dict.fromkeys(changed_keys)),
            "affected_pages": sorted(existing_affected),
            "dry_run": dry_run,
            "mode": "incremental",
        }

    def detect_changed_pages(self, compiled_root: Path) -> list[str]:
        current: dict[str, float] = {
            _wiki_relative(path): path.stat().st_mtime
            for path in self._iter_compiled_paths(compiled_root)
        }
        changed: list[str] = []
        for page_key, mtime in current.items():
            record = self.page_to_refs.get(page_key)
            if not record or abs(float(record.get("mtime") or 0.0) - mtime) > 0.0001:
                changed.append(page_key)
        for page_key in self.page_to_refs:
            if page_key not in current:
                changed.append(page_key)
        return sorted(dict.fromkeys(changed))

    def get_related_pages(self, page_path: str) -> set[str]:
        """Return pages sharing sector, theme, stock identity, or source keys."""
        record = self.page_to_refs.get(page_path)
        if not record:
            return set()
        related: set[str] = set()
        for key in record.get("sectors") or []:
            related.update(self.sector_to_pages.get(str(key), set()))
        for key in record.get("themes") or []:
            related.update(self.theme_to_pages.get(str(key), set()))
        for key in record.get("stocks") or []:
            related.update(self.stock_to_pages.get(str(key), set()))
        for key in record.get("sources") or []:
            related.update(self.source_to_pages.get(str(key), set()))
        related.discard(page_path)
        return related

    def save(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        domain_payload = {
            "version": 1,
            "domain": self.domain,
            "sector_to_pages": self._encode_index(self.sector_to_pages),
            "theme_to_pages": self._encode_index(self.theme_to_pages),
            "stock_to_pages": self._encode_index(self.stock_to_pages),
            "source_to_pages": self._encode_index(self.source_to_pages),
            "page_to_refs": self.page_to_refs,
        }
        if self.domain:
            payload: dict[str, Any] = {"version": 1, "domains": {}}
            if self.state_path.exists():
                try:
                    existing = json.loads(self.state_path.read_text(encoding="utf-8"))
                    if isinstance(existing, dict):
                        payload = existing
                except Exception:
                    payload = {"version": 1, "domains": {}}
            domains = payload.setdefault("domains", {})
            if not isinstance(domains, dict):
                domains = {}
                payload["domains"] = domains
            domains[self.domain] = domain_payload
        else:
            payload = domain_payload
        tmp_path = self.state_path.with_suffix(f"{self.state_path.suffix}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        tmp_path.replace(self.state_path)

    def _stock_sector_membership(self) -> dict[str, set[str]]:
        sector_by_stock_page: dict[str, set[str]] = {}
        stock_code_to_pages: dict[str, set[str]] = {}
        for page_key, record in self.page_to_refs.items():
            if record.get("is_stock"):
                sector_by_stock_page[page_key] = set(record.get("sectors") or [])
                identity = record.get("stock_identity")
                if isinstance(identity, list) and identity:
                    stock_code_to_pages.setdefault(str(identity[0]), set()).add(page_key)

        for page_key, record in self.page_to_refs.items():
            if record.get("is_stock"):
                continue
            sector_name = str(record.get("category") or record.get("title") or record.get("ref") or "").strip()
            for stock_code in record.get("related_stocks") or []:
                for stock_page in stock_code_to_pages.get(str(stock_code), set()):
                    sector_by_stock_page.setdefault(stock_page, set()).add(sector_name)
                    sector_by_stock_page[stock_page].add(str(record.get("ref") or ""))
        return sector_by_stock_page

    def _refs_for_stock_page(
        self,
        page_key: str,
        sector_by_stock: dict[str, set[str]],
        sector_to_stock_pages: dict[str, set[str]],
        sector_topic_pages: dict[str, set[str]],
    ) -> dict[str, list[str]]:
        record = self.page_to_refs.get(page_key) or {}
        sectors = sector_by_stock.get(page_key, set())
        themes = set(record.get("themes") or [])
        sources = set(record.get("sources") or [])

        same_sector_pages: set[str] = set()
        for sector in sectors:
            same_sector_pages.update(sector_to_stock_pages.get(sector, set()))
        same_sector_pages.discard(page_key)

        same_theme_pages: set[str] = set()
        for theme in themes:
            same_theme_pages.update(self.theme_to_pages.get(theme, set()))
        same_theme_pages.discard(page_key)

        related_topic_pages: set[str] = set()
        for source in sources:
            related_topic_pages.update(self.source_to_pages.get(source, set()))
        for sector in sectors:
            related_topic_pages.update(sector_topic_pages.get(sector, set()))
        related_topic_pages.discard(page_key)

        return {
            "same_sector": self._sorted_refs(same_sector_pages)[:24],
            "same_theme": self._sorted_refs(same_theme_pages)[:24],
            "related_topics": self._sorted_refs(related_topic_pages)[:24],
        }

    def _sorted_refs(self, page_keys: set[str]) -> list[str]:
        refs = [
            str((self.page_to_refs.get(page_key) or {}).get("ref") or Path(page_key).stem)
            for page_key in page_keys
        ]
        return sorted(dict.fromkeys(refs))

    def _sector_lookup_indexes(
        self,
        sector_by_stock: dict[str, set[str]],
    ) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        sector_to_stock_pages: dict[str, set[str]] = {}
        for page_key, sectors in sector_by_stock.items():
            for sector in sectors:
                sector_to_stock_pages.setdefault(sector, set()).add(page_key)

        sector_topic_pages: dict[str, set[str]] = {}
        for page_key, record in self.page_to_refs.items():
            if record.get("is_stock"):
                continue
            names = {str(record.get("title") or ""), str(record.get("ref") or "")}
            names.update(str(item) for item in record.get("sectors") or [])
            for name in names:
                if name:
                    sector_topic_pages.setdefault(name, set()).add(page_key)
        return sector_to_stock_pages, sector_topic_pages

    def _refresh_cross_references(self, page_keys: list[str], compiled_root: Path, *, dry_run: bool) -> list[str]:
        sector_by_stock = self._stock_sector_membership()
        sector_to_stock_pages, sector_topic_pages = self._sector_lookup_indexes(sector_by_stock)
        updated: list[str] = []
        for page_key in page_keys:
            record = self.page_to_refs.get(page_key)
            if not record or not record.get("is_stock"):
                continue
            path = self._resolve_page_path(page_key, compiled_root)
            if not path.exists():
                continue
            refs = self._refs_for_stock_page(page_key, sector_by_stock, sector_to_stock_pages, sector_topic_pages)
            try:
                frontmatter, body = load_markdown(path)
            except Exception:
                continue
            if frontmatter.get("cross_references") == refs:
                continue
            updated.append(page_key)
            if dry_run:
                continue
            frontmatter["cross_references"] = refs
            frontmatter["updated"] = today_str()
            path.write_text(dump_markdown(frontmatter, body), encoding="utf-8")
            refreshed = self._page_record(path)
            if refreshed is not None:
                self._remove_page_record(page_key)
                self._add_page_record(page_key, refreshed)
        return updated
