"""Tests for unified concept skeleton frontmatter builder (P2#10)."""

import sys
from datetime import date

import pytest

# Ensure the skill package is importable (also alias "skills" for llm_adapter imports)
sys.path.insert(0, "/Users/loyuruan/.hermes/skills")
import types
# 仅当真模块尚未注册时才注入别名，避免覆盖真实 skills 包污染后续测试的 monkeypatch。
if "skills" not in sys.modules:
    skills_mod = types.ModuleType("skills")
    skills_mod.__path__ = ["/Users/loyuruan/.hermes/skills"]
    sys.modules["skills"] = skills_mod
from rainevo.wiki_manager.batch import (
    CONCEPT_SKELETON_TAGS,
    _build_concept_skeleton_fm,
    _ensure_concept_skeleton_page,
)


class TestBuildConceptSkeletonFm:
    """Tests for _build_concept_skeleton_fm helper."""

    def test_minimal_fields(self):
        """Required fields are always present."""
        fm = _build_concept_skeleton_fm("新能源", "概念题材")
        assert fm["title"] == "新能源"
        assert fm["type"] == "concept"
        assert fm["domain"] == "finance"
        assert fm["category"] == "概念题材"
        assert fm["created"] == date.today().isoformat()
        assert fm["tags"] == CONCEPT_SKELETON_TAGS
        # Optional fields should NOT be present
        assert "concept_code" not in fm
        assert "stock_count" not in fm

    def test_with_concept_code(self):
        """concept_code is included when provided."""
        fm = _build_concept_skeleton_fm("AI芯片", "概念题材", concept_code="BK0800")
        assert fm["concept_code"] == "BK0800"
        assert "stock_count" not in fm

    def test_with_stock_count(self):
        """stock_count is included when provided."""
        fm = _build_concept_skeleton_fm("锂电池", "概念题材", stock_count=42)
        assert fm["stock_count"] == 42
        assert "concept_code" not in fm

    def test_with_both_optional(self):
        """Both optional fields when provided."""
        fm = _build_concept_skeleton_fm(
            "量子计算", "概念题材",
            concept_code="BK0999",
            stock_count=15,
        )
        assert fm["concept_code"] == "BK0999"
        assert fm["stock_count"] == 15

    def test_concept_code_falsy_empty_string_excluded(self):
        """Empty string concept_code should be excluded."""
        fm = _build_concept_skeleton_fm("X", "Y", concept_code="")
        assert "concept_code" not in fm

    def test_stock_count_zero_included(self):
        """stock_count=0 is a valid value and should be included."""
        fm = _build_concept_skeleton_fm("X", "Y", stock_count=0)
        assert fm["stock_count"] == 0

    def test_custom_created(self):
        """Custom created date overrides default."""
        fm = _build_concept_skeleton_fm("X", "Y", created="2025-01-01")
        assert fm["created"] == "2025-01-01"

    def test_tags_is_copy(self):
        """Tags list is a copy, not a reference to the constant."""
        fm = _build_concept_skeleton_fm("X", "Y")
        fm["tags"].append("extra")
        assert "extra" not in CONCEPT_SKELETON_TAGS


class TestEnsureConceptSkeletonPageUsesHelper:
    """Integration: _ensure_concept_skeleton_page uses the unified helper."""

    @pytest.fixture(autouse=True)
    def _patch_allow_list(self, monkeypatch):
        """Patch _assert_category_allowed to accept any finance category."""
        from rainevo.wiki_manager.batch import _ensure_concept_skeleton_page as _mod
        monkeypatch.setattr(
            "rainevo.wiki_manager.normalizers._assert_category_allowed",
            lambda *a, **kw: None,
        )

    def test_skeleton_frontmatter_consistency(self, tmp_path):
        """Skeleton page created by _ensure_concept_skeleton_page has
        the same required fields as _build_concept_skeleton_fm."""
        target = tmp_path / "概念题材" / "新能源.md"
        result = _ensure_concept_skeleton_page(
            target_path=target,
            category="概念题材",
            concept_name="新能源",
            domain="finance",
            dry_run=False,
        )
        assert result is True
        assert target.exists()

        content = target.read_text(encoding="utf-8")
        # Parse frontmatter
        fm_lines = content.split("---\n")[1].strip().split("\n")
        fm = {}
        for line in fm_lines:
            if ":" in line:
                k, v = line.split(":", 1)
                fm[k.strip()] = v.strip()

        expected = _build_concept_skeleton_fm("新能源", "概念题材")
        assert fm.get("title").strip("'\"") == expected["title"]
        assert fm.get("type").strip("'\"") == "concept"
        assert fm.get("domain").strip("'\"") == "finance"
        assert fm.get("category").strip("'\"") == "概念题材"
        assert "concept_code" not in content
        assert "stock_count" not in content

    def test_skeleton_not_overwritten(self, tmp_path):
        """Existing page is not overwritten."""
        target = tmp_path / "概念题材" / "存量.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# already exists", encoding="utf-8")

        result = _ensure_concept_skeleton_page(
            target_path=target,
            category="概念题材",
            concept_name="存量",
            domain="finance",
            dry_run=False,
        )
        assert result is False
        assert target.read_text(encoding="utf-8") == "# already exists"
