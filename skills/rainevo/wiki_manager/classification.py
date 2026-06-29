from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None


def _discover_workspace_root(start: Path | None = None) -> Path:
    env_root = os.environ.get("WORKSPACE_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if candidate.exists():
            return candidate

    current = (start or Path(__file__)).resolve()
    if current.is_file():
        current = current.parent
    for candidate in [current, *current.parents]:
        has_workspace_markers = (candidate / "AGENTS.md").exists() and (candidate / "rules").is_dir()
        has_git_here_or_parent = (candidate / ".git").exists() or (candidate.parent / ".git").exists()
        has_hermes_parent = (candidate.parent / "config.yaml").exists() and candidate.parent.name == ".hermes"
        if has_workspace_markers and (has_git_here_or_parent or has_hermes_parent):
            return candidate
    raise RuntimeError("Unable to discover workspace root")


def _coerce_keyword_map(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, tuple[str, ...]] = {}
    for key, raw_keywords in value.items():
        label = str(key).strip()
        if not label:
            continue
        if isinstance(raw_keywords, (list, tuple, set)):
            keywords = tuple(str(item).strip() for item in raw_keywords if str(item).strip())
        elif raw_keywords is None:
            keywords = ()
        else:
            keywords = (str(raw_keywords).strip(),)
        result[label] = keywords
    return result


def _coerce_str_map(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key).strip(): str(raw_value).strip()
        for key, raw_value in value.items()
        if str(key).strip() and str(raw_value).strip()
    }


def _coerce_str_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    text = str(value).strip()
    return [text] if text else []


def _coerce_concept_map(value: Any) -> dict[str, dict[str, dict[str, str]]]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, dict[str, dict[str, str]]] = {}
    for source, raw_mapping in value.items():
        source_name = str(source).strip()
        if not source_name or not isinstance(raw_mapping, dict):
            continue
        source_mapping: dict[str, dict[str, str]] = {}
        for external_name, raw_target in raw_mapping.items():
            name = str(external_name).strip()
            if not name or not isinstance(raw_target, dict):
                continue
            category = str(raw_target.get("category") or "").strip()
            concept = str(raw_target.get("concept") or "").strip()
            if category and concept:
                source_mapping[name] = {"category": category, "concept": concept}
        if source_mapping:
            result[source_name] = source_mapping
    return result


def _first_keyword_match(mapping: dict[str, tuple[str, ...]], text: str) -> str:
    haystack = text.lower()
    for label, keywords in mapping.items():
        if any(keyword.lower() in haystack for keyword in keywords):
            return label
    return ""


class ClassificationRules:
    """Hot-reloadable wiki classification rules backed by YAML."""

    def __init__(self, path: str | Path | None = None):
        workspace = _discover_workspace_root()
        self.path = Path(path).expanduser() if path else workspace / "config" / "wiki_classification.yaml"
        if not self.path.is_absolute():
            self.path = workspace / self.path
        self._lock = threading.RLock()
        self._mtime_ns: int | None = None
        self._data: dict[str, Any] = {}
        self.reload(force=True)

    def reload(self, *, force: bool = False) -> bool:
        with self._lock:
            try:
                stat = self.path.stat()
            except FileNotFoundError:
                if force or self._data:
                    self._data = {}
                    self._mtime_ns = None
                    return True
                return False
            if not force and self._mtime_ns == stat.st_mtime_ns:
                return False
            if yaml is None:
                raise RuntimeError("PyYAML is required to load wiki classification rules")
            loaded = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            if not isinstance(loaded, dict):
                raise ValueError(f"classification config must be a mapping: {self.path}")
            self._data = loaded
            self._mtime_ns = stat.st_mtime_ns
            return True

    def _rules(self) -> dict[str, Any]:
        self.reload()
        return self._data

    def sectors(self) -> dict[str, tuple[str, ...]]:
        return _coerce_keyword_map(self._rules().get("sectors"))

    def categories(self) -> dict[str, tuple[str, ...]]:
        return _coerce_keyword_map(self._rules().get("categories"))

    def category_rules(self, domain: str) -> list[tuple[str, tuple[str, ...]]]:
        rules = self._rules().get("category_rules")
        if not isinstance(rules, dict):
            return []
        return list(_coerce_keyword_map(rules.get(domain)).items())

    def domain_categories(self, domain: str) -> list[str]:
        categories = self._rules().get("domain_categories")
        if not isinstance(categories, dict):
            return []
        return _coerce_str_list(categories.get(domain))

    def fallback_sector(self) -> str:
        return str(self._rules().get("fallback_sector") or "其他").strip() or "其他"

    def fallback_category(self, domain: str) -> str:
        fallback = self._rules().get("fallback_category")
        if isinstance(fallback, dict):
            return str(fallback.get(domain) or "").strip()
        return str(fallback or "").strip()

    def classify(self, text: str) -> tuple[str, str]:
        sector = _first_keyword_match(self.sectors(), text) or self.fallback_sector()
        if "个股" in text:
            return sector, "个股分析"
        category = _first_keyword_match(self.categories(), text)
        return sector, category

    def infer_category(self, domain: str, path: Path, title: str, body: str) -> str:
        stem = path.stem.lower()
        title_lower = title.lower()
        for rule in self._stem_rules(domain):
            category = str(rule.get("category") or "").strip()
            if category and self._stem_rule_matches(rule, stem, title_lower):
                return category

        haystack = f"{path.name} {title} {body[:1600]}"
        for category, keywords in self.category_rules(domain):
            if any(keyword.lower() in haystack.lower() for keyword in keywords):
                return category
        return self.fallback_category(domain)

    def finance_source_category_map(self) -> dict[str, str]:
        finance = self._finance()
        return _coerce_str_map(finance.get("source_category_map"))

    def domain_source_category_map(self, domain: str) -> dict[str, str]:
        """Read source_category_map for any domain (ai/finance/reading) from a
        domain-keyed top-level section (e.g. ``ai:``). Falls back to the
        finance-specific accessor for the finance domain for backward compat.
        """
        domain = (domain or "").strip().lower()
        if domain == "finance":
            return self.finance_source_category_map()
        section = self._rules().get(domain)
        if not isinstance(section, dict):
            return {}
        return _coerce_str_map(section.get("source_category_map"))

    def finance_source_special(self) -> dict[str, dict[str, Any]]:
        finance = self._finance()
        special = finance.get("source_special")
        if not isinstance(special, dict):
            return {}
        return {
            str(key).strip(): value
            for key, value in special.items()
            if str(key).strip() and isinstance(value, dict)
        }

    def finance_category_aliases(self) -> dict[str, str]:
        finance = self._finance()
        return _coerce_str_map(finance.get("category_aliases"))

    def domain_category_aliases(self, domain: str) -> dict[str, str]:
        """Read category_aliases for any domain (ai/finance/reading) from a
        domain-keyed top-level section. Falls back to finance-specific accessor.
        """
        domain = (domain or "").strip().lower()
        if domain == "finance":
            return self.finance_category_aliases()
        section = self._rules().get(domain)
        if not isinstance(section, dict):
            return {}
        return _coerce_str_map(section.get("category_aliases"))

    def finance_subcategories(self) -> dict[str, list[str]]:
        finance = self._finance()
        raw = finance.get("concept_wikis")
        if not isinstance(raw, dict):
            raw = finance.get("subcategories")
        if not isinstance(raw, dict):
            return {}
        return {str(key).strip(): _coerce_str_list(value) for key, value in raw.items() if str(key).strip()}

    def finance_concept_map(self) -> dict[str, dict[str, dict[str, str]]]:
        return _coerce_concept_map(self._finance().get("concept_map"))

    def finance_concept_for_external(self, source: str, concept_name: str) -> dict[str, str] | None:
        mapping = self.finance_concept_map()
        name = str(concept_name).strip()
        if not name:
            return None
        for source_name in (str(source).strip(), "aliases"):
            if source_name and name in mapping.get(source_name, {}):
                return mapping[source_name][name]
        return None

    def finance_pending_concept_policy(self) -> dict[str, str]:
        return _coerce_str_map(self._finance().get("pending_concept_policy"))

    def finance_sector_display_names(self) -> dict[str, str]:
        finance = self._finance()
        return _coerce_str_map(finance.get("sector_display_names"))

    def collector_source_subdirs(self, domain: str) -> dict[str, str]:
        collector = self._collector(domain)
        return _coerce_str_map(collector.get("source_subdirs"))

    def collector_folder_subdirs(self, domain: str) -> dict[str, str]:
        collector = self._collector(domain)
        return _coerce_str_map(collector.get("folder_subdirs"))

    def collector_default_subdir(self, domain: str) -> str:
        collector = self._collector(domain)
        return str(collector.get("default_subdir") or "").strip()

    def _finance(self) -> dict[str, Any]:
        finance = self._rules().get("finance")
        return finance if isinstance(finance, dict) else {}

    def _collector(self, domain: str) -> dict[str, Any]:
        collectors = self._rules().get("collectors")
        if not isinstance(collectors, dict):
            return {}
        collector = collectors.get(domain)
        return collector if isinstance(collector, dict) else {}

    def _stem_rules(self, domain: str) -> list[dict[str, Any]]:
        stem_rules = self._rules().get("stem_rules")
        if not isinstance(stem_rules, dict):
            return []
        rules = stem_rules.get(domain)
        if not isinstance(rules, list):
            return []
        return [rule for rule in rules if isinstance(rule, dict)]

    @staticmethod
    def _stem_rule_matches(rule: dict[str, Any], stem: str, title_lower: str) -> bool:
        checks: list[bool] = []
        startswith_values = _coerce_str_list(rule.get("stem_startswith"))
        if startswith_values:
            checks.append(stem.startswith(tuple(value.lower() for value in startswith_values)))
        contains_values = _coerce_str_list(rule.get("stem_contains"))
        if contains_values:
            checks.append(any(value.lower() in stem for value in contains_values))
        title_values = _coerce_str_list(rule.get("title_contains"))
        if title_values:
            checks.append(any(value.lower() in title_lower for value in title_values))
        if not checks:
            return False
        match_mode = str(rule.get("match") or "all").strip().lower()
        return any(checks) if match_mode == "any" else all(checks)


_DEFAULT_RULES: ClassificationRules | None = None
_DEFAULT_RULES_LOCK = threading.Lock()


def get_classification_rules(path: str | Path | None = None) -> ClassificationRules:
    global _DEFAULT_RULES
    if path is not None:
        return ClassificationRules(path)
    with _DEFAULT_RULES_LOCK:
        if _DEFAULT_RULES is None:
            _DEFAULT_RULES = ClassificationRules()
        return _DEFAULT_RULES
