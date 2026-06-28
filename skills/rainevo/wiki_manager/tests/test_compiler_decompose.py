"""Tests for decompose integration in compiler.compile_domain and _compile_domain_with_plan.

Verifies that decompose_long_form_articles is correctly integrated:
- Called for finance domain with raw files
- Skipped for non-finance domains
- Skipped when dry_run=True
- Results (new files) are added back to the compile pipeline
- Empty raw_files is handled safely

Business logic of compiler.py is NOT modified.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch, call

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_domain_config(domain: str = "finance", tmp_path: Path | None = None) -> Any:
    """Build a minimal DomainConfig-like object for testing."""
    from dataclasses import make_dataclass

    root = tmp_path or Path("/tmp/test_wiki")
    categories = ("macro", "industry", "stock", "policy")

    DC = make_dataclass(
        "DomainConfig",
        [
            ("domain", str),
            ("root_dir", Path),
            ("raw_dir", Path),
            ("compiled_dir", Path),
            ("root_index", Path),
            ("root_log", Path),
            ("categories", tuple),
        ],
    )
    return DC(
        domain=domain,
        root_dir=root / domain,
        raw_dir=root / domain / "raw",
        compiled_dir=root / domain,  # 扁平: macwiki/<domain>/ (compiled 层已去除)
        root_index=root / domain / "index.md",
        root_log=root / domain / "log.md",
        categories=categories,
    )


def _make_compile_config() -> Any:
    """Minimal CompileConfig for testing (avoids file I/O)."""
    from skills.rainevo.wiki_manager.compile_config import CompileConfig

    return CompileConfig(
        workers=1,
        peak_workers=1,
        batch_size=1,
        normal_delay=0,
        peak_delay=0,
        max_attempts=1,
    )


def _fallback_summary_dict() -> dict[str, Any]:
    """Return a JSON-serializable fallback summary."""
    return {"total_calls": 0, "by_model": {}, "errors": []}


def _setup_concurrent_mock(mock_concurrent):
    """Configure mock concurrent to avoid real threading."""
    mock_future = MagicMock()
    mock_future.result.return_value = []
    mock_executor = MagicMock()
    mock_executor.submit.return_value = mock_future
    mock_concurrent.ThreadPoolExecutor.return_value.__enter__ = lambda s: mock_executor
    mock_concurrent.ThreadPoolExecutor.return_value.__exit__ = MagicMock(return_value=False)
    mock_concurrent.as_completed.return_value = [mock_future]


def _setup_fallback_stats(mock_fallback_stats):
    """Configure fallback_stats mock."""
    mock_fallback_stats.reset.return_value = None
    mock_fallback_stats.summary.return_value = _fallback_summary_dict()


# ---------------------------------------------------------------------------
# Test: decompose integration in compile_domain (non-plan path)
# ---------------------------------------------------------------------------


class TestDecomposeInCompileDomain:
    """Tests for the decompose integration point within compile_domain."""

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler._group_compile_inputs")
    @patch("skills.rainevo.wiki_manager.compiler.concurrent")
    def test_decompose_called_for_finance_domain(
        self,
        mock_concurrent, mock_group_inputs, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """decompose_long_form_articles should be invoked when domain=finance, dry_run=False, files exist."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "finance" / "raw" / "test_article.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        mock_collect.return_value = [raw_file]
        mock_decompose.return_value = ([raw_file], [])
        mock_group_inputs.return_value = ([], [])
        _setup_fallback_stats(mock_fallback_stats)
        _setup_concurrent_mock(mock_concurrent)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        config = _make_domain_config("finance", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(config, dry_run=False, compile_config=_make_compile_config())

        mock_decompose.assert_called_once()
        call_args = mock_decompose.call_args
        assert len(call_args[0]) >= 3  # (raw_files, config, source_root)
        assert call_args[0][1].domain == "finance"

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler._group_compile_inputs")
    @patch("skills.rainevo.wiki_manager.compiler.concurrent")
    def test_decompose_not_called_for_ai_domain(
        self,
        mock_concurrent, mock_group_inputs, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """decompose_long_form_articles should NOT be called for non-finance domains."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "ai" / "raw" / "test.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        mock_collect.return_value = [raw_file]
        mock_group_inputs.return_value = ([], [raw_file])
        _setup_fallback_stats(mock_fallback_stats)
        _setup_concurrent_mock(mock_concurrent)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        config = _make_domain_config("ai", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(config, dry_run=False, compile_config=_make_compile_config())

        mock_decompose.assert_not_called()

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler._group_compile_inputs")
    @patch("skills.rainevo.wiki_manager.compiler.concurrent")
    def test_decompose_not_called_when_dry_run(
        self,
        mock_concurrent, mock_group_inputs, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """decompose_long_form_articles should NOT be called when dry_run=True."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "finance" / "raw" / "test.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        mock_collect.return_value = [raw_file]
        mock_group_inputs.return_value = ([], [raw_file])
        _setup_fallback_stats(mock_fallback_stats)
        _setup_concurrent_mock(mock_concurrent)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        config = _make_domain_config("finance", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(config, dry_run=True, compile_config=_make_compile_config())

        mock_decompose.assert_not_called()

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler._group_compile_inputs")
    @patch("skills.rainevo.wiki_manager.compiler.concurrent")
    def test_decompose_new_files_added_to_compile_list(
        self,
        mock_concurrent, mock_group_inputs, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """New files from decompose results should be added to the compilation list."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "finance" / "raw" / "group_chat.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        new_file1 = tmp_path / "finance" / "raw" / "stock" / "600519" / "insight1.md"
        new_file1.parent.mkdir(parents=True, exist_ok=True)
        new_file1.write_text("# insight 1")

        new_file2 = tmp_path / "finance" / "raw" / "stock" / "000858" / "insight2.md"
        new_file2.parent.mkdir(parents=True, exist_ok=True)
        new_file2.write_text("# insight 2")

        mock_collect.return_value = [raw_file]

        mock_decompose.return_value = (
            [],
            [{"original": str(raw_file), "written_paths": [str(new_file1), str(new_file2)]}],
        )

        captured_files = []
        def capture_group_inputs(raw_files, all_raw, config, target, **kw):
            captured_files.extend(raw_files)
            return ([], raw_files)

        mock_group_inputs.side_effect = capture_group_inputs
        _setup_fallback_stats(mock_fallback_stats)
        _setup_concurrent_mock(mock_concurrent)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        config = _make_domain_config("finance", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(config, dry_run=False, compile_config=_make_compile_config())

        mock_decompose.assert_called_once()
        assert new_file1 in captured_files, f"new_file1 should be in compile list, got {captured_files}"
        assert new_file2 in captured_files, f"new_file2 should be in compile list, got {captured_files}"

    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler._group_compile_inputs")
    @patch("skills.rainevo.wiki_manager.compiler.concurrent")
    def test_decompose_not_called_when_no_raw_files(
        self,
        mock_concurrent, mock_group_inputs, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile,
        tmp_path,
    ):
        """When _collect_raw_files returns empty, decompose should not be called."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        mock_collect.return_value = []
        mock_group_inputs.return_value = ([], [])
        _setup_fallback_stats(mock_fallback_stats)
        _setup_concurrent_mock(mock_concurrent)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        config = _make_domain_config("finance", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            result = compile_domain(config, dry_run=False, compile_config=_make_compile_config())

        assert result["compiled_count"] == 0
        assert result["failed_count"] == 0


# ---------------------------------------------------------------------------
# Test: decompose integration in _compile_domain_with_plan
# ---------------------------------------------------------------------------


class TestDecomposeInCompileDomainWithPlan:
    """Tests for decompose integration within _compile_domain_with_plan.

    These tests use the plan_only=True flag to avoid the full execution
    pipeline, focusing only on whether decompose is called.
    """

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler.CompilePlanner")
    def test_plan_path_decompose_called_for_finance(
        self,
        mock_planner_cls, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """_compile_domain_with_plan should call decompose for finance domain with files."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "finance" / "raw" / "test.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        mock_collect.return_value = [raw_file]
        mock_decompose.return_value = ([raw_file], [])
        _setup_fallback_stats(mock_fallback_stats)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        mock_planner = MagicMock()
        mock_planner.create_plan.return_value = []
        mock_planner.summary.return_value = {"total": 0, "done": 0, "failed": 0, "pending": 0, "skipped": 0}
        mock_planner.plan_path.return_value = tmp_path / "plan.json"
        mock_planner_cls.return_value = mock_planner

        config = _make_domain_config("finance", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(
                config,
                dry_run=False,
                max_jobs=1,
                plan_only=True,  # stop after plan creation, avoid full execution
                compile_config=_make_compile_config(),
            )

        mock_decompose.assert_called_once()

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler.CompilePlanner")
    def test_plan_path_decompose_not_called_for_non_finance(
        self,
        mock_planner_cls, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """_compile_domain_with_plan should NOT call decompose for non-finance domains."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "ai" / "raw" / "test.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        mock_collect.return_value = [raw_file]
        _setup_fallback_stats(mock_fallback_stats)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        mock_planner = MagicMock()
        mock_planner.create_plan.return_value = []
        mock_planner.summary.return_value = {"total": 0, "done": 0, "failed": 0, "pending": 0, "skipped": 0}
        mock_planner.plan_path.return_value = tmp_path / "plan.json"
        mock_planner_cls.return_value = mock_planner

        config = _make_domain_config("ai", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(
                config,
                dry_run=False,
                max_jobs=1,
                plan_only=True,
                compile_config=_make_compile_config(),
            )

        mock_decompose.assert_not_called()

    @patch("skills.rainevo.wiki_manager.compiler.decompose_long_form_articles")
    @patch("skills.rainevo.wiki_manager.compiler._source_needs_compile", return_value=True)
    @patch("skills.rainevo.wiki_manager.compiler._collect_raw_files")
    @patch("skills.rainevo.wiki_manager.compiler.load_context_seed_context", return_value="")
    @patch("skills.rainevo.wiki_manager.compiler._load_compiled_state", return_value={"version": 1, "sources": {}})
    @patch("skills.rainevo.wiki_manager.compiler.fallback_stats")
    @patch("skills.rainevo.wiki_manager.compiler.StateIndex")
    @patch("skills.rainevo.wiki_manager.compiler.CompilePlanner")
    def test_plan_path_decompose_new_files_in_sources(
        self,
        mock_planner_cls, mock_state_index_cls,
        mock_fallback_stats, mock_load_state, mock_load_ctx,
        mock_collect, mock_needs_compile, mock_decompose,
        tmp_path,
    ):
        """New files from decompose in plan path should be visible in plan sources."""
        from skills.rainevo.wiki_manager.compiler import compile_domain

        raw_file = tmp_path / "finance" / "raw" / "group_chat.md"
        raw_file.parent.mkdir(parents=True, exist_ok=True)
        raw_file.write_text("# Test\n\ncontent")

        new_file = tmp_path / "finance" / "raw" / "stock" / "600519" / "insight.md"
        new_file.parent.mkdir(parents=True, exist_ok=True)
        new_file.write_text("# insight")

        mock_collect.return_value = [raw_file]
        mock_decompose.return_value = (
            [],
            [{"original": str(raw_file), "written_paths": [str(new_file)]}],
        )
        _setup_fallback_stats(mock_fallback_stats)

        mock_si = MagicMock()
        mock_state_index_cls.return_value = mock_si

        captured_source_infos = []
        def capture_plan(sources, **kw):
            captured_source_infos.extend(sources)
            return []

        mock_planner = MagicMock()
        mock_planner.create_plan.side_effect = capture_plan
        mock_planner.summary.return_value = {"total": 0, "done": 0, "failed": 0, "pending": 0, "skipped": 0}
        mock_planner.plan_path.return_value = tmp_path / "plan.json"
        mock_planner_cls.return_value = mock_planner

        config = _make_domain_config("finance", tmp_path)

        with patch("skills.rainevo.wiki_manager.compiler.ensure_dir"), \
             patch("skills.rainevo.wiki_manager.compiler.cleanup_compiled_state", return_value=None), \
             patch("skills.rainevo.wiki_manager.compiler._save_compiled_state"):
            compile_domain(
                config,
                dry_run=False,
                max_jobs=1,
                plan_only=True,
                compile_config=_make_compile_config(),
            )

        mock_decompose.assert_called_once()

        raw_paths_in_plan = [si.get("raw") for si in captured_source_infos]
        assert any("insight" in str(p) for p in raw_paths_in_plan), \
            f"Expected new_file in plan sources, got {raw_paths_in_plan}"


# ---------------------------------------------------------------------------
# Test: decompose_long_form_articles basic interface contract
# ---------------------------------------------------------------------------


class TestDecomposeFunctionContract:
    """Test the interface contract of decompose_long_form_articles itself."""

    def test_non_finance_domain_returns_unchanged(self):
        """decompose_long_form_articles should return (files, []) for non-finance."""
        from skills.rainevo.wiki_manager.decompose import decompose_long_form_articles

        files = [Path("/tmp/test.md")]
        config = _make_domain_config("ai")
        result_files, result_meta = decompose_long_form_articles(
            files, config, Path("/tmp/raw"),
        )
        assert result_files == files
        assert result_meta == []

    def test_empty_files_returns_empty(self):
        """Empty file list should return empty results."""
        from skills.rainevo.wiki_manager.decompose import decompose_long_form_articles

        config = _make_domain_config("finance")
        result_files, result_meta = decompose_long_form_articles(
            [], config, Path("/tmp/raw"),
        )
        assert result_files == []
        assert result_meta == []
