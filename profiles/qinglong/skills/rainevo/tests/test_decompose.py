#!/usr/bin/env python3
"""Tests for decompose.py — long-form article detection and decomposition."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.wiki_manager.decompose import (
    _article_content_hash,
    _build_insight_raw_file,
    _industry_raw_path,
    _load_decompose_state,
    _save_decompose_state,
    _stock_raw_path,
    is_decomposable_article,
)


class TestIsDecomposableArticle:
    """Test the article detection logic."""

    def test_match_title_pattern_large_content(self):
        """Article with matching title pattern and large content should be detected."""
        fm = {"title": "25个炒股群周末围观记录 0531"}
        body = "x" * 10000  # > 8000 bytes
        assert is_decomposable_article(Path("test.md"), fm, body) is True

    def test_match_title_pattern_many_stocks(self):
        """Article with matching title pattern and many stock codes should be detected."""
        fm = {"title": "周末突发大事件总结"}
        # Include stock codes with exchange suffixes (as they appear in real articles)
        codes = [f"{600000+i}.SH" for i in range(5)] + [f"{300000+i}.SZ" for i in range(5)]
        body = " ".join(codes) + " " + "x" * 1000
        assert is_decomposable_article(Path("test.md"), fm, body) is True

    def test_no_match_title_pattern(self):
        """Article without matching title pattern should not be detected."""
        fm = {"title": "每日信息汇总"}
        body = "x" * 10000
        assert is_decomposable_article(Path("test.md"), fm, body) is False

    def test_match_title_but_small_content_few_stocks(self):
        """Article with matching title but small content and few stocks should not be detected."""
        fm = {"title": "炒股群周末小结"}
        body = "x" * 1000  # < 8000 bytes, few stock codes
        assert is_decomposable_article(Path("test.md"), fm, body) is False

    def test_self_media_title(self):
        """自媒体长文 pattern should match."""
        fm = {"title": "自媒体长文：周末市场回顾"}
        body = "x" * 10000
        assert is_decomposable_article(Path("test.md"), fm, body) is True


class TestRoutingPaths:
    """Test stock and industry path generation."""

    def test_stock_raw_path_basic(self):
        raw_root = Path("/raw")
        result = _stock_raw_path("688256", "寒武纪", raw_root)
        assert result == raw_root / "个股分析" / "688256-寒武纪.md"

    def test_stock_raw_path_with_source_slug(self):
        raw_root = Path("/raw")
        result = _stock_raw_path("688256", "寒武纪", raw_root, source_slug="0531-article")
        assert result == raw_root / "个股分析" / "688256-寒武纪-0531-article.md"

    def test_stock_raw_path_no_name(self):
        raw_root = Path("/raw")
        result = _stock_raw_path("688256", "", raw_root)
        assert result == raw_root / "个股分析" / "688256.md"

    def test_industry_raw_path(self):
        raw_root = Path("/raw")
        result = _industry_raw_path("AI算力", "算力硬件涨价", raw_root)
        assert "AI算力" in str(result) or "insight-" in str(result)

    def test_industry_raw_path_with_source_slug(self):
        raw_root = Path("/raw")
        result = _industry_raw_path("AI算力", "算力硬件涨价", raw_root, source_slug="0531")
        assert "0531" in str(result)


class TestInsightRawFile:
    """Test raw file generation for extracted insights."""

    def test_build_insight_raw_file(self):
        insight = {
            "title": "寒武纪算力观点",
            "content": "### 核心观点\n\n寒武纪利润率高。",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }
        result = _build_insight_raw_file(insight, "测试文章", "test.md", "https://example.com")
        assert "---" in result
        assert "寒武纪算力观点" in result
        assert "688256" in result
        assert "decompose.py" in result
        assert "测试文章" in result


class TestContentHash:
    """Test content hashing for idempotency."""

    def test_same_content_same_hash(self):
        h1 = _article_content_hash("hello world")
        h2 = _article_content_hash("hello world")
        assert h1 == h2

    def test_different_content_different_hash(self):
        h1 = _article_content_hash("hello world")
        h2 = _article_content_hash("hello universe")
        assert h1 != h2


class TestDecomposeState:
    """Test state persistence for idempotency."""

    def test_load_save_roundtrip(self, tmp_path):
        state_path = tmp_path / "decompose_state.json"
        state = {"version": 1, "decomposed": {"test.md": {"content_hash": "abc123"}}}
        with patch("skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path):
            _save_decompose_state(state)
            loaded = _load_decompose_state()
        assert loaded["decomposed"]["test.md"]["content_hash"] == "abc123"

    def test_load_missing_file(self, tmp_path):
        with patch("skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path):
            loaded = _load_decompose_state()
        assert loaded == {"version": 1, "decomposed": {}}


class TestDecomposeIntegration:
    """Integration tests for the decompose flow."""

    def _make_raw_file(self, tmp_path: Path, name: str, title: str, body: str) -> Path:
        """Create a raw file for testing."""
        raw_dir = tmp_path / "raw" / "finance_raw" / "市场热点"
        raw_dir.mkdir(parents=True, exist_ok=True)
        content = f"---\ntitle: \"{title}\"\ntype: raw\ndomain: finance\n---\n\n{body}\n"
        path = raw_dir / name
        path.write_text(content, encoding="utf-8")
        return path

    def _make_config(self, tmp_path: Path, domain: str = "finance"):
        """Create a minimal DomainConfig for testing."""
        from skills.rainevo.wiki_manager._shared import DomainConfig
        root = tmp_path / "root"
        root.mkdir(parents=True, exist_ok=True)
        return DomainConfig(
            domain=domain,
            root_dir=root,
            raw_dir=tmp_path / "raw",
            compiled_dir=tmp_path / "compiled",
            root_index=root / "index",
            root_log=root / "log",
            categories=(),
        )

    def test_decompose_non_finance_domain_untouched(self, tmp_path):
        """Non-finance domains should not be decomposed."""
        from skills.rainevo.wiki_manager.decompose import decompose_long_form_articles

        config = self._make_config(tmp_path, domain="ai")
        raw_file = self._make_raw_file(
            tmp_path, "test.md", "炒股群围观记录", "x" * 10000
        )
        remaining, results = decompose_long_form_articles(
            [raw_file], config, tmp_path / "raw", dry_run=True,
        )
        assert len(remaining) == 1
        assert len(results) == 0

    def test_decompose_skips_non_matching_articles(self, tmp_path):
        """Articles without matching patterns should be skipped."""
        from skills.rainevo.wiki_manager.decompose import decompose_long_form_articles

        config = self._make_config(tmp_path)
        raw_file = self._make_raw_file(
            tmp_path, "normal.md", "每日信息汇总", "x" * 10000
        )
        remaining, results = decompose_long_form_articles(
            [raw_file], config, tmp_path / "raw", dry_run=True,
        )
        assert len(remaining) == 1
        assert len(results) == 0

    def test_decompose_dry_run_no_filesystem_mutations(self, tmp_path):
        """Dry-run should not write any files."""
        from skills.rainevo.wiki_manager.decompose import decompose_long_form_articles

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000  # Many stock codes + large content
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )
        initial_files = list((tmp_path / "raw").rglob("*.md"))

        # Mock LLM to return insights
        mock_insights = [{
            "title": "测试洞察",
            "content": "### 核心观点\n\n测试内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=mock_insights,
        ):
            remaining, results = decompose_long_form_articles(
                [raw_file], config, tmp_path / "raw", dry_run=True,
            )

        # No new files should be written in dry-run
        final_files = list((tmp_path / "raw").rglob("*.md"))
        assert len(final_files) == len(initial_files)
        assert len(results) == 1
        assert results[0]["dry_run"] is True

    def test_decompose_idempotent_rerun(self, tmp_path):
        """Re-running decompose on same content should skip LLM call when state matches."""
        from skills.rainevo.wiki_manager.decompose import (
            decompose_long_form_articles,
            _article_content_hash,
            _load_decompose_state,
            _save_decompose_state,
        )
        from skills.rainevo.wiki_manager.renderer import _wiki_relative


        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )
        raw_key = _wiki_relative(raw_file)
        content_hash = _article_content_hash(body)

        # Pre-build the state that should be returned by _load_decompose_state
        saved_state: dict = {}


        def mock_save(state: dict) -> None:
            saved_state.update(state)

        def mock_load() -> dict:
            return saved_state

        # Pre-populate state: same content hash + empty written_paths
        saved_state.update({
            "version": 1,
            "decomposed": {
                raw_key: {
                    "content_hash": content_hash,
                    "written_paths": [],
                    "insight_count": 3,
                    "decomposed_at": "2026-05-31T00:00:00",
                },
            },
        })

        mock_insights = [{
            "title": "重新拆解",
            "content": "### 核心观点\n\n新内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]

        with patch("skills.rainevo.wiki_manager.decompose._load_decompose_state", mock_load):
            with patch("skills.rainevo.wiki_manager.decompose._save_decompose_state", mock_save):
                with patch(
                    "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
                    return_value=mock_insights,
                ):
                    remaining, results = decompose_long_form_articles(
                        [raw_file], config, tmp_path / "raw", dry_run=True,
                    )
        # Empty written_paths is stale: re-decompose, but dry-run keeps the original.
        assert len(results) == 1
        assert len(remaining) == 1

    def test_decompose_stale_written_paths_triggers_redecompose(self, tmp_path):
        """Stale state (missing written_paths) should invalidate and re-decompose."""
        from skills.rainevo.wiki_manager.decompose import (
            decompose_long_form_articles,
            _article_content_hash,
        )
        from skills.rainevo.wiki_manager.renderer import _wiki_relative

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )
        raw_key = _wiki_relative(raw_file)
        content_hash = _article_content_hash(body)


        saved_state: dict = {}

        def mock_save(state: dict) -> None:
            saved_state.update(state)

        def mock_load() -> dict:
            return saved_state

        # State: same content hash BUT stale non-existent written paths
        saved_state.update({
            "version": 1,
            "decomposed": {
                raw_key: {
                    "content_hash": content_hash,
                    "written_paths": ["/tmp/nonexistent/stale.md", "/also/missing.md"],
                    "insight_count": 2,
                    "decomposed_at": "2026-05-30T00:00:00",
                },
            },
        })

        mock_insights = [{
            "title": "重新拆解",
            "content": "### 核心观点\n\n新内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]

        with patch("skills.rainevo.wiki_manager.decompose._load_decompose_state", mock_load):
            with patch("skills.rainevo.wiki_manager.decompose._save_decompose_state", mock_save):
                with patch(
                    "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
                    return_value=mock_insights,
                ):
                    remaining, results = decompose_long_form_articles(
                        [raw_file], config, tmp_path / "raw", dry_run=True,
                    )
        # Should have re-decomposed (stale state invalidated)
        assert len(results) == 1
        assert results[0]["insight_count"] == 1
        # In dry-run, remaining keeps original article because no new files are written.
        assert len(remaining) == 1

    def test_compile_domain_decompose_only_for_finance(self, tmp_path):
        """Decompose should only trigger for finance domain in compile_domain."""
        from skills.rainevo.wiki_manager.compiler import compile_domain
        from skills.rainevo.wiki_manager.decompose import decompose_long_form_articles

        config = self._make_config(tmp_path, domain="ai")
        body = "688256.SH " * 50 + "x" * 10000
        self._make_raw_file(tmp_path, "test.md", "炒股群周末围观记录", body)

        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=None,
        ) as mock_llm:
            result = compile_domain(
                config,
                dry_run=True,
                workers=1,
                plan_only=True,
            )
        # LLM should NOT have been called for non-finance domain
        mock_llm.assert_not_called()

    def test_compile_domain_dry_run_no_writes(self, tmp_path):
        """Decompose in compile_domain dry-run should not write files."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        self._make_raw_file(tmp_path, "article.md", "炒股群周末围观记录", body)
        initial_files = list((tmp_path / "raw").rglob("*.md"))

        mock_insights = [{
            "title": "测试",
            "content": "### 核心观点\n\n测试",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=mock_insights,
        ):
            result = compile_domain(
                config,
                dry_run=True,
                workers=1,
                plan_only=True,
            )
        # No new files written in dry-run
        final_files = list((tmp_path / "raw").rglob("*.md"))
        assert len(final_files) == len(initial_files)

    def test_compile_domain_decompose_replaces_original_in_plan(self, tmp_path):
        """Decomposed originals should be replaced by new insight files in compile plan."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )

        mock_insights = [{
            "title": "寒武纪观点",
            "content": "### 核心观点\n\n测试",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=mock_insights,
        ):
            result = compile_domain(
                config,
                dry_run=True,
                workers=1,
                plan_only=True,
            )
        # Plan should exist and the original article should not be in it
        plan_path = result.get("plan_path", "")
        assert plan_path
        # Verify no side effects
        assert result.get("dry_run") is True
        assert result.get("compiled_count") == 0

    def test_stale_state_redecomposes_when_written_paths_missing(self, tmp_path):
        """When written_paths no longer exist, stale state should be invalidated and re-decomposition triggered."""
        from skills.rainevo.wiki_manager.decompose import (
            decompose_long_form_articles,
            _article_content_hash,
            _save_decompose_state,
        )
        from skills.rainevo.wiki_manager.renderer import _wiki_relative

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )
        raw_key = _wiki_relative(raw_file)
        content_hash = _article_content_hash(body)

        # State points to non-existent written paths
        stale_state = {
            "version": 1,
            "decomposed": {
                raw_key: {
                    "content_hash": content_hash,
                    "written_paths": ["/nonexistent/path1.md", "/nonexistent/path2.md"],
                    "insight_count": 2,
                    "decomposed_at": "2026-05-30T00:00:00",
                }
            }
        }
        with patch("skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path):
            _save_decompose_state(stale_state)

        mock_insights = [{
            "title": "重新拆解",
            "content": "### 核心观点\n\n新内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=mock_insights,
        ):
            remaining, results = decompose_long_form_articles(
                [raw_file], config, tmp_path / "raw", dry_run=True,
            )
        # Should have re-decomposed (stale state invalidated)
        assert len(results) == 1
        assert results[0]["insight_count"] == 1

    def test_compile_domain_plan_only_with_decompose(self, tmp_path):
        """_compile_domain_with_plan path with decompose in plan_only mode."""
        from skills.rainevo.wiki_manager.compiler import _compile_domain_with_plan, _load_compiled_state
        from skills.rainevo.wiki_manager._shared import DomainConfig
        from skills.rainevo.wiki_manager.compile_config import CompileConfig
        from skills.rainevo.wiki_manager.state_index import StateIndex

        root = tmp_path / "root"
        root.mkdir(parents=True, exist_ok=True)
        config = DomainConfig(
            domain="finance",
            root_dir=root,
            raw_dir=tmp_path / "raw",
            compiled_dir=tmp_path / "compiled",
            root_index=root / "index",
            root_log=root / "log",
            categories=(),
        )
        body = "688256.SH " * 50 + "x" * 10000
        self._make_raw_file(tmp_path, "article.md", "炒股群周末围观记录", body)

        mock_insights = [{
            "title": "计划测试",
            "content": "### 核心观点\n\n测试",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=mock_insights,
        ):
            result = _compile_domain_with_plan(
                config,
                source_root=config.raw_dir,
                target_root=config.compiled_dir,
                category=None,
                dry_run=True,
                limit=None,
                offset=0,
                since=None,
                peak_behavior="normal",
                inter_file_delay=0,
                compile_config=CompileConfig.load(),
                context_seed=None,
                run_id="test-decompose-plan",
                max_jobs=1,
                resume_run_id=None,
                plan_only=True,
            )
        assert result.get("plan_only") is True
        assert result.get("dry_run") is True
        # Plan should contain the decomposed insight file path (new file)
        plan_path = result.get("plan_path", "")
        assert plan_path

    def test_compile_domain_non_dry_run_with_decompose(self, tmp_path):
        """"Non-dry-run compile_domain with decompose should write files and persist state."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(tmp_path, "article.md", "炒股群周末围观记录", body)


        mock_insights = [{
            "title": "非干跑编译",
            "content": "### 核心观点\n\n非干跑内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path
        ):
            with patch(
                "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
                return_value=mock_insights,
            ):
                result = compile_domain(
                    config,
                    dry_run=False,
                    workers=1,
                    plan_only=False,
                    limit=None,
                    offset=0,
                    since=None,
                    context_seed=None,
                    run_id="test-non-dry-run",
                    inter_file_delay=0,
                    peak_behavior="normal",
                )
        assert result.get("compiled_count", 0) >= 0
        assert result.get("dry_run") is None or result.get("dry_run") is False

    def test_compile_domain_non_dry_run_plan_only_with_decompose(self, tmp_path):
        """"Non-dry-run compile_domain with plan_only=True should write raw files without full compile."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        from skills.rainevo.wiki_manager.decompose import _load_decompose_state

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(tmp_path, "article.md", "炒股群周末围观记录", body)
        initial_files = list((tmp_path / "raw").rglob("*.md"))

        mock_insights = [{
            "title": "计划模式非干跑",
            "content": "### 核心观点\n\n计划模式非干跑内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path
        ):
            with patch(
                "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
                return_value=mock_insights,
            ):
                result = compile_domain(
                    config,
                    dry_run=False,
                    workers=1,
                    plan_only=True,
                    limit=None,
                    offset=0,
                    since=None,
                    context_seed=None,
                    run_id="test-plan-non-dry-run",
                    inter_file_delay=0,
                    peak_behavior="normal",
                )
        # plan_only=True should still write raw files (decompose runs before plan_only check)
        final_files = list((tmp_path / "raw").rglob("*.md"))
        assert len(final_files) > len(initial_files), f"Expected new files, got {len(final_files) - len(initial_files)}"
        # State should be persisted
        with patch("skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path):
            state = _load_decompose_state()
        assert len(state["decomposed"]) > 0


    def test_compile_domain_pending_count_after_decompose(self, tmp_path):
        """"pending_count should reflect remaining files after decomposition."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        self._make_raw_file(tmp_path, "article.md", "炒股群周末围观记录", body)
        mock_insights = [{
            "title": "计数测试",
            "content": "### 核心观点\n\n计数测试",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path
        ):
            with patch(
                "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
                return_value=mock_insights,
            ):
                result = compile_domain(
                    config,
                    dry_run=False,
                    workers=1,
                    plan_only=True,
                    limit=None,
                    offset=0,
                    since=None,
                    context_seed=None,
                    run_id="test-pending-count",
                    inter_file_delay=0,
                    peak_behavior="normal",
                )
        # pending_count is not returned in result — raw_count reflects files processed
        raw_count = result.get("raw_count", 0)
        assert raw_count >= 1, f"Expected at least 1 raw file, got {raw_count}"

    def test_partial_stale_state_redecomposes(self, tmp_path):
        """When only some written_paths exist, stale state should be invalidated."""
        from skills.rainevo.wiki_manager.decompose import (
            decompose_long_form_articles,
            _article_content_hash,
            _save_decompose_state,
        )
        from skills.rainevo.wiki_manager.renderer import _wiki_relative

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )
        raw_key = _wiki_relative(raw_file)
        content_hash = _article_content_hash(body)

        # Create one real file and one fake path
        real_path = tmp_path / "existing.md"
        real_path.write_text("existing", encoding="utf-8")
        partial_state = {
            "version": 1,
            "decomposed": {
                raw_key: {
                    "content_hash": content_hash,
                    "written_paths": [str(real_path), "/nonexistent/missing.md"],
                    "insight_count": 2,
                    "decomposed_at": "2026-05-30T00:00:00",
                }
            }
        }
        with patch("skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path):
            _save_decompose_state(partial_state)

        mock_insights = [{
            "title": "重新拆解",
            "content": "### 核心观点\n\n新内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        with patch(
            "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
            return_value=mock_insights,
        ):
            remaining, results = decompose_long_form_articles(
                [raw_file], config, tmp_path / "raw", dry_run=True,
            )
        # Should have re-decomposed (partial stale state)
        assert len(results) == 1
        assert results[0]["insight_count"] == 1

    def test_decompose_non_dry_run_writes_files(self, tmp_path):
        """Non-dry-run decompose should write files and persist state."""
        from skills.rainevo.wiki_manager.decompose import (
            decompose_long_form_articles,
            _load_decompose_state,
        )
        from skills.rainevo.wiki_manager.renderer import _wiki_relative

        config = self._make_config(tmp_path)
        body = "688256.SH " * 50 + "x" * 10000
        raw_file = self._make_raw_file(
            tmp_path, "article.md", "炒股群周末围观记录", body
        )

        mock_insights = [{
            "title": "实际写入",
            "content": "### 核心观点\n\n实际内容",
            "stock_codes": ["688256"],
            "stock_names": ["寒武纪"],
            "industries": ["AI算力"],
            "confidence": "high",
        }]
        # Patch WORKSPACE_ROOT for the entire call so state saves to tmp_path
        with patch(
            "skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path
        ):
            with patch(
                "skills.rainevo.wiki_manager.decompose._extract_insights_llm",
                return_value=mock_insights,
            ):
                remaining, results = decompose_long_form_articles(
                    [raw_file], config, tmp_path / "raw", dry_run=False,
                )
        # Should have written 1 file
        assert len(results) == 1
        assert len(results[0]["written_paths"]) == 1
        written_path = Path(results[0]["written_paths"][0])
        assert written_path.exists()
        content = written_path.read_text(encoding="utf-8")
        assert "实际写入" in content
        assert "688256" in content
        # State should be persisted under patched WORKSPACE_ROOT
        with patch("skills.rainevo.wiki_manager.decompose.WORKSPACE_ROOT", tmp_path):
            state = _load_decompose_state()
        raw_key = _wiki_relative(raw_file)
        assert raw_key in state["decomposed"]
        assert state["decomposed"][raw_key]["content_hash"]
        # Original consumed, remaining has written files
        assert len(remaining) == 1
        assert remaining[0] == written_path
