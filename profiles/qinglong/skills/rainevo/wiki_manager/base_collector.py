#!/usr/bin/env python3
"""Shared collector primitives for Rainevo wiki raw-source ingestion."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from skills.rainevo.wiki_manager.quality import markdown_quality_report_dict

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent.parent

QualityReport = Dict[str, Any]


@dataclass
class SourceItem:
    """A source file discovered by a collector scan."""

    path: Path
    raw_content: str
    frontmatter: Dict[str, Any]
    source_id: str
    content_hash: str


@dataclass
class RawItem:
    """A raw wiki file ready to be written."""

    source_id: str
    content_hash: str
    output_path: Path
    content: str
    source_path: Optional[Path] = None
    state_payload: Dict[str, Any] = field(default_factory=dict)


class BaseCollector(ABC):
    """Base class for wiki source collectors.

    Subclasses keep domain-specific discovery/build logic while this class owns
    state loading, glob scanning, deduplication, quality checks and atomic writes.
    """

    domain: str = ""
    raw_root: Path
    state_file: Path
    source_globs: List[str] = []
    ordered_fm_keys: List[str] = []
    skip_generated_by: Optional[str | Sequence[str]] = None
    skip_doc_types: Sequence[str] = ("compiled",)

    def __init__(self, *, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.state: Dict[str, Any] = {}

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def content_hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def strip_frontmatter(markdown: str) -> str:
        if not markdown.startswith("---\n"):
            return markdown
        lines = markdown.splitlines(keepends=True)
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                return "".join(lines[idx + 1:])
        return markdown

    @staticmethod
    def parse_source_frontmatter(markdown: str) -> Dict[str, Any]:
        if not markdown.startswith("---\n"):
            return {}
        lines = markdown.splitlines(keepends=True)
        end_idx: Optional[int] = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is None:
            return {}

        parsed: Dict[str, Any] = {}
        for raw_line in "".join(lines[1:end_idx]).splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                continue
            key, raw_value = line.split(":", 1)
            parsed[key.strip()] = raw_value.strip().strip('"').strip("'")
        return parsed

    @staticmethod
    def yaml_quote(value: Any) -> str:
        s = "" if value is None else str(value)
        s = s.replace("\\", "\\\\").replace('"', '\\"')
        s = s.replace("\r", "\\r").replace("\n", "\\n")
        return f'"{s}"'

    @staticmethod
    def _as_lower_set(values: Iterable[Any]) -> set[str]:
        return {str(value or "").strip().lower() for value in values if str(value or "").strip()}

    @classmethod
    def slugify(cls, text: str) -> str:
        s = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
        s = s.replace(".", "-")
        s = re.sub(r"[\\/:*?\"<>|]", " ", s)
        s = re.sub(r"\s+", "-", s)
        s = re.sub(r"[^0-9a-zA-Z_\-\u4e00-\u9fff]+", "-", s)
        s = re.sub(r"-+", "-", s).strip("-_.")
        return s or "untitled"

    def render_frontmatter(self, fm: Dict[str, Any]) -> str:
        lines = ["---"]
        for key in self.ordered_fm_keys:
            if key in fm:
                self._append_frontmatter_value(lines, key, fm[key])
        for key in sorted(fm.keys()):
            if key not in self.ordered_fm_keys:
                self._append_frontmatter_value(lines, key, fm[key])
        lines.extend(["---", ""])
        return "\n".join(lines)

    def _append_frontmatter_value(self, lines: List[str], key: str, value: Any) -> None:
        if isinstance(value, dict):
            lines.append(f"{key}:")
            for vk, vv in value.items():
                lines.append(f"  {vk}: {self.yaml_quote(vv)}")
        elif isinstance(value, list):
            if value:
                lines.append(f"{key}:")
                for v in value:
                    lines.append(f"  - {self.yaml_quote(v)}")
            else:
                lines.append(f"{key}: []")
        else:
            lines.append(f"{key}: {self.yaml_quote(value)}")

    def load_state(self) -> Dict[str, Any]:
        if not self.state_file.exists():
            return {}
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _state_content_hash(self, source_id: str) -> str:
        """Return content hash from current or legacy state payloads."""
        entry = self.state.get(source_id)
        if isinstance(entry, dict):
            return str(entry.get("content_hash") or "")
        if isinstance(entry, str) and re.fullmatch(r"[0-9a-fA-F]{64}", entry):
            return entry
        return ""

    def save_state(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.state_file)

    def should_skip_source(self, path: Path, frontmatter: Dict[str, Any]) -> bool:
        """Return whether a scanned file is already a compiled/generated wiki page."""
        doc_type = str(frontmatter.get("type") or frontmatter.get("doc_type") or "").strip().lower()
        if doc_type and doc_type in self._as_lower_set(self.skip_doc_types):
            return True
        if "compiled" in {part.lower() for part in path.parts}:
            return True

        generated_by = str(frontmatter.get("generated_by") or "").strip().lower()
        if not generated_by or not self.skip_generated_by:
            return False
        if isinstance(self.skip_generated_by, str):
            skip_generators = {self.skip_generated_by.strip().lower()}
        else:
            skip_generators = self._as_lower_set(self.skip_generated_by)
        return generated_by in skip_generators

    def source_id_from_frontmatter(self, frontmatter: Dict[str, Any]) -> str:
        """Honor explicit source ids in frontmatter for newly added source layouts."""
        for key in ("source_memory_id", "memory_id", "source_id"):
            value = str(frontmatter.get(key) or "").strip()
            if value:
                return value
        return ""

    def fallback_source_id(self, path: Path) -> str:
        try:
            rel = path.relative_to(WORKSPACE_ROOT)
        except ValueError:
            rel = path
        return f"{self.domain or 'source'}:{self.slugify(str(rel.with_suffix('')))}"

    def scan(self) -> List[SourceItem]:
        results: List[Path] = []
        for glob_pattern in self.source_globs:
            full_pattern = WORKSPACE_ROOT / glob_pattern
            if "*" in glob_pattern:
                parts = Path(glob_pattern).parts
                try:
                    first_wildcard_idx = next(i for i, p in enumerate(parts) if "*" in p)
                except StopIteration:
                    first_wildcard_idx = len(parts) - 1
                base_parts = parts[:first_wildcard_idx]
                pattern_parts = parts[first_wildcard_idx:]
                base = WORKSPACE_ROOT.joinpath(*base_parts) if base_parts else WORKSPACE_ROOT
                pattern = str(Path(*pattern_parts))
                results.extend(path for path in sorted(base.rglob(pattern)) if path.is_file())
            elif full_pattern.is_file():
                results.append(full_pattern)

        sources: List[SourceItem] = []
        for idx, path in enumerate(results):
            try:
                raw = path.read_text(encoding="utf-8")
            except Exception as exc:
                print(f"[WARN] Failed to read source {path}: {exc}", file=sys.stderr)
                continue

            fm = self.parse_source_frontmatter(raw)
            if self.should_skip_source(path, fm):
                print(f"[SKIP] Excluding compiled wiki page from raw sources: {path}", file=sys.stderr)
                continue

            try:
                source_id = self.source_id_from_frontmatter(fm) or self.derive_source_id(path, idx)
            except Exception as exc:
                source_id = self.fallback_source_id(path)
                print(f"[WARN] Failed to derive source id for {path}; using {source_id}: {exc}", file=sys.stderr)
            sources.append(
                SourceItem(
                    path=path,
                    raw_content=raw,
                    frontmatter=fm,
                    source_id=source_id,
                    content_hash=self.content_hash(raw),
                )
            )
        return sources

    def dedup(self, sources: List[SourceItem]) -> List[SourceItem]:
        return [
            item
            for item in sources
            if item.content_hash != self._state_content_hash(item.source_id)
        ]

    def write_raw(self, item: RawItem) -> Path:
        item.output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = item.output_path.with_suffix(".tmp")
        tmp.write_text(item.content, encoding="utf-8")
        os.replace(tmp, item.output_path)
        return item.output_path

    def quality_check(self, content: str) -> QualityReport:
        return markdown_quality_report_dict(content)

    def update_state(self, item: RawItem) -> None:
        payload = {
            "content_hash": item.content_hash,
            "collected_at": self.now_iso(),
            "output_file": str(item.output_path),
        }
        if item.source_path is not None:
            payload["source_file"] = str(item.source_path)
        payload.update(item.state_payload)
        self.state[item.source_id] = payload

    def run(self) -> Dict[str, Any]:
        """Execute scan -> dedup -> collect -> quality -> write."""
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self.state = self.load_state()

        sources = self.scan()
        pending_sources = self.dedup(sources)
        skipped = len(sources) - len(pending_sources)
        raw_items = self.collect(pending_sources)

        collected = 0
        actions: List[tuple[str, str]] = []
        quality_reports: List[Dict[str, Any]] = []

        for item in raw_items:
            if self.dry_run:
                print(f"[DRY] Would collect: {item.source_path.name if item.source_path else item.source_id} -> {item.output_path.name}")
                actions.append(("collect", str(item.output_path)))
                collected += 1
                continue

            quality_report = self.quality_check(item.content)
            quality_reports.append({"file": str(item.output_path), **quality_report})
            if not quality_report["passed"]:
                print(
                    f"[COLLECT] WARN: quality check failed for {item.output_path.name} "
                    f"score={quality_report['score']}",
                    file=sys.stderr,
                )

            self.write_raw(item)
            self.update_state(item)
            actions.append(("collect", str(item.output_path)))
            collected += 1
            if item.source_path is not None:
                print(f"[COLLECT] {item.output_path.name} <- {item.source_path.name}")
            else:
                print(f"[COLLECT] {item.output_path.name}")

        if not self.dry_run:
            self.save_state()

        return {
            "wiki": self.domain,
            "sources_scanned": len(sources),
            "collected": collected,
            "skipped_unchanged": skipped,
            "actions": actions,
            "quality": quality_reports,
        }

    @abstractmethod
    def derive_source_id(self, source_path: Path, idx: int) -> str:
        """Return the stable source id for a source path."""

    @abstractmethod
    def collect(self, sources: List[SourceItem]) -> List[RawItem]:
        """Build raw wiki items from already-scanned and deduplicated sources."""
