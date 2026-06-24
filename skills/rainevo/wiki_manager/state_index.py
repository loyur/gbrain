from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable

from ._shared import WIKI_ROOT, WORKSPACE_ROOT, ensure_dir, load_markdown


EXCLUDED_COMPILED_NAMES = {"index.md", "log.md", "README.md", "_index.md"}
WIKI_DOMAINS = {"ai", "finance", "reading"}


class StateIndex:
    """Maintain raw_key -> compiled_path and compiled_name -> path indexes."""

    manifest_name = "wiki_state_manifest.json"

    def __init__(
        self,
        state_dir: Path,
        compiled_roots: Iterable[Path] | None = None,
        *,
        autosave: bool = True,
    ) -> None:
        self.raw_to_compiled: dict[str, list[str]] = {}
        self.compiled_index: dict[str, str] = {}
        self.compiled_roots = (
            [Path(item) for item in compiled_roots]
            if compiled_roots
            else self._default_compiled_roots()
        )
        self.autosave = autosave
        self._load_or_build(Path(state_dir))

    def _load_or_build(self, state_dir: Path, *, rebuild: bool = False) -> None:
        """Load the manifest or build it with a single compiled-tree scan.

        If *rebuild* is True, always rebuild from disk (ignoring existing manifest).
        Rebuild also filters out deprecated deep concept compiled paths.
        """
        manifest_path = state_dir / self.manifest_name
        if not rebuild and manifest_path.exists():
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
            self.raw_to_compiled = self._coerce_raw_index(data.get("raw_to_compiled"))
            self.compiled_index = self._coerce_compiled_index(data.get("compiled_index"))
            return

        self._rebuild_from_disk(state_dir)
        if self.autosave:
            self.save(state_dir)

    def _rebuild_from_disk(self, _state_dir: Path) -> None:
        """Scan compiled roots once and rebuild the indexes."""
        self.raw_to_compiled = {}
        self.compiled_index = {}
        pruned_deep = 0
        for root in self.compiled_roots:
            if not root.exists():
                continue
            for path in sorted(root.rglob("*.md")):
                if not path.is_file() or path.name in EXCLUDED_COMPILED_NAMES:
                    continue
                stored_path = self._manifest_path(path)
                # Skip deprecated deep concept compiled paths during rebuild
                if self._is_deep_finance_concept_path(stored_path):
                    pruned_deep += 1
                    continue
                self._index_compiled_path(stored_path)
                for raw_key in self._raw_keys_from_compiled(path):
                    self._add_raw_mapping(raw_key, stored_path)
        self._pruned_deep = pruned_deep

    def save(self, state_dir: Path) -> None:
        """Persist the manifest to state/wiki_state_manifest.json."""
        ensure_dir(state_dir)
        manifest_path = state_dir / self.manifest_name
        payload = {
            "version": 1,
            "raw_to_compiled": {
                key: sorted(dict.fromkeys(paths))
                for key, paths in sorted(self.raw_to_compiled.items())
            },
            "compiled_index": dict(sorted(self.compiled_index.items())),
        }
        tmp = manifest_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, manifest_path)

    def get_compiled_for_raw(self, raw_key: str) -> list[str]:
        """Return compiled paths for a raw key in O(1)."""
        matches: list[str] = []
        for key in self._key_variants(raw_key):
            for item in self.raw_to_compiled.get(key, []):
                if item not in matches:
                    matches.append(item)
        return matches

    def update(self, raw_key: str, compiled_paths: list[str]) -> None:
        """Update raw and compiled indexes after a successful compile."""
        stored_paths = [
            self._normalize_manifest_path(item)
            for item in compiled_paths
            if str(item).strip()
        ]
        stored_paths = list(dict.fromkeys(stored_paths))
        for key in self._key_variants(raw_key):
            if stored_paths:
                self.raw_to_compiled[key] = stored_paths
            else:
                self.raw_to_compiled.pop(key, None)
        for path_text in stored_paths:
            self._index_compiled_path(path_text)

    def resolve_path(self, path_text: str) -> Path:
        """Resolve a stored manifest path into a filesystem path."""
        path = Path(path_text)
        if path.is_absolute():
            return path
        candidates = [WORKSPACE_ROOT / path, WIKI_ROOT / path]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        if path.parts and path.parts[0] in WIKI_DOMAINS:
            return WIKI_ROOT / path
        return WORKSPACE_ROOT / path

    @staticmethod
    def _default_compiled_roots() -> list[Path]:
        return [WIKI_ROOT / domain / "compiled" for domain in sorted(WIKI_DOMAINS)]

    @staticmethod
    def _coerce_raw_index(value: Any) -> dict[str, list[str]]:
        if not isinstance(value, dict):
            return {}
        result: dict[str, list[str]] = {}
        for key, paths in value.items():
            if not isinstance(key, str):
                continue
            if isinstance(paths, list):
                result[key] = [str(item) for item in paths if str(item).strip()]
            elif isinstance(paths, str) and paths.strip():
                result[key] = [paths.strip()]
        return result

    @staticmethod
    def _coerce_compiled_index(value: Any) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {
            str(key): str(path)
            for key, path in value.items()
            if str(key).strip() and str(path).strip()
        }

    @staticmethod
    def _key_variants(raw_key: str) -> list[str]:
        text = str(raw_key).replace("\\", "/").strip()
        if not text:
            return []
        path = Path(text)
        variants = [text]
        if path.name:
            variants.append(path.name)
        if path.stem:
            variants.append(path.stem)
        if text.endswith(".md"):
            variants.append(text[:-3])
        return list(dict.fromkeys(item for item in variants if item))

    @classmethod
    def _manifest_path(cls, path: Path) -> str:
        return cls._path_relative_to_workspace(path)

    @classmethod
    def _normalize_manifest_path(cls, path_text: str) -> str:
        text = str(path_text).replace("\\", "/").strip()
        path = Path(text)
        if path.is_absolute():
            return cls._manifest_path(path)
        if text.startswith("skills/"):
            return text
        if path.parts and path.parts[0] in WIKI_DOMAINS:
            return cls._manifest_path(WIKI_ROOT / path)
        return text

    @staticmethod
    def _path_relative_to_workspace(path: Path) -> str:
        resolved = path.resolve()
        try:
            return resolved.relative_to(WORKSPACE_ROOT).as_posix()
        except ValueError:
            return resolved.as_posix()

    # --- Deep compiled-path filter for concept flatten migration ---
    # Expected compiled structure: compiled/<category>/<file>.md  (depth 2)
    # Deep (deprecated) structure: <category>/<subcategory>/<file>.md under finance (depth 3)
    # New layout (2026-06-23): no compiled/ layer — finance/<category>/<file>.md is normal;
    # finance/<category>/<subcategory>/<file>.md is the deprecated deep structure.
    # Exceptions: 个股分析/<market>/ is expected (港股, 北交所, 美股和其他, 台湾股)
    _FINANCE_STOCK_MARKET_SUBDIRS = frozenset({"港股", "北交所", "美股和其他", "台湾股"})

    @staticmethod
    def _is_deep_finance_concept_path(path_text: str) -> bool:
        """Return True if the path is a deprecated deep concept compiled path
        (finance/<category>/<subcategory>/<file> with depth >= 3 and NOT 个股分析/<market>).
        Supports both legacy (finance/compiled/...) and new (finance/...) layouts."""
        p = Path(str(path_text).replace("\\", "/"))
        parts = list(p.parts)
        # Find 'finance' in path as anchor
        idx = None
        for i, part in enumerate(parts):
            if part == "finance":
                idx = i
                break
        if idx is None:
            return False
        # Skip optional 'compiled' segment (legacy layout)
        base = idx + 1
        if base < len(parts) and parts[base] == "compiled":
            base += 1
        # Need at least category + subcategory + file (3 parts after finance[/compiled])
        if base + 3 > len(parts):
            return False
        category = parts[base]
        # 个股分析/<market>/ is expected, not a deep bug
        if category == "个股分析":
            return False
        # depth >= 3 after finance[/compiled] means subcategory dir exists
        file_part = parts[base + 2] if base + 2 < len(parts) else None
        if file_part and file_part.endswith(".md"):
            return True
        return False

    def _filter_deep_compiled_paths(self, path_text: str) -> bool:
        """Return True if path should be KEPT (i.e., NOT a deprecated deep path)."""
        return not self._is_deep_finance_concept_path(path_text)

    # --- end deep filter ---

    def _index_compiled_path(self, path_text: str) -> None:
        stem = Path(path_text).stem
        if stem:
            self.compiled_index[stem] = path_text

    def _add_raw_mapping(self, raw_key: str, path_text: str) -> None:
        for key in self._key_variants(raw_key):
            values = self.raw_to_compiled.setdefault(key, [])
            if path_text not in values:
                values.append(path_text)

    def _raw_keys_from_compiled(self, path: Path) -> set[str]:
        keys = {path.name, path.stem}
        try:
            frontmatter, _ = load_markdown(path)
        except Exception:
            return keys

        keys.update(self._coerce_str_list(frontmatter.get("sources")))
        provenance = frontmatter.get("provenance")
        if isinstance(provenance, dict):
            keys.update(self._coerce_str_list(provenance.get("raw_file")))
            keys.update(self._coerce_str_list(provenance.get("raw_files")))
            source_hashes = provenance.get("source_hashes")
            if isinstance(source_hashes, dict):
                keys.update(str(key) for key in source_hashes if str(key).strip())
        return {key for key in keys if key}

    @staticmethod
    def _coerce_str_list(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value.strip() else []
        if isinstance(value, (list, tuple, set)):
            return [str(item) for item in value if str(item).strip()]
        return [str(value)] if str(value).strip() else []
