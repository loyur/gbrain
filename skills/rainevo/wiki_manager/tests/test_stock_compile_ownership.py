"""Tests for stock compile ownership guard in batch.py.

Ensures that finance stock raw files routed through regular compile paths
(_process_raw_file / _process_raw_batch) only update compiled state and
do NOT write markdown to the canonical stock target file.

Business logic of stock_merge.py is NOT modified.
"""
from __future__ import annotations

import threading
from dataclasses import make_dataclass
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_STOCK_MERGE_CATEGORY = "个股分析"


def _mock_stock_helpers(canonical_path: Path | None):
    """Return a mock for _get_stock_merge_helpers that returns (fn, category)."""
    if canonical_path is None:
        return MagicMock(return_value=(MagicMock(return_value=None), _STOCK_MERGE_CATEGORY))
    stock_fn = MagicMock(return_value=canonical_path)
    return MagicMock(return_value=(stock_fn, _STOCK_MERGE_CATEGORY))


def _make_domain_config(domain: str = "finance", tmp_path: Path | None = None) -> Any:
    """Build a minimal DomainConfig-like object for testing."""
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
        compiled_dir=root / domain / "compiled",
        root_index=root / domain / "index.md",
        root_log=root / domain / "log.md",
        categories=categories,
    )


def _make_raw_stock_file(tmp_path: Path, code: str = "300724", name: str = "捷佳伟创") -> Path:
    """Create a raw markdown file identifiable as a stock raw."""
    raw_dir = tmp_path / "finance" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_file = raw_dir / f"{code}.SZ-{name}.md"
    raw_file.write_text(
        f"---\ntitle: {name}\nsources: []\n---\n\n# {code}.SZ-{name}\n\nStock raw content.",
        encoding="utf-8",
    )
    return raw_file


def _make_non_stock_raw_file(tmp_path: Path) -> Path:
    """Create a raw markdown file that is NOT a stock raw."""
    raw_dir = tmp_path / "finance" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_file = raw_dir / "macro_report_2024.md"
    raw_file.write_text(
        "---\ntitle: 宏观经济报告\nsources: []\n---\n\n# 宏观经济报告\n\nMacro content.",
        encoding="utf-8",
    )
    return raw_file


def _make_ai_raw_file(tmp_path: Path) -> Path:
    """Create a raw markdown file in AI domain (non-finance)."""
    raw_dir = tmp_path / "ai" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_file = raw_dir / "ai_trends.md"
    raw_file.write_text(
        "---\ntitle: AI Trends\nsources: []\n---\n\n# AI Trends\n\nAI content.",
        encoding="utf-8",
    )
    return raw_file


# ---------------------------------------------------------------------------
# Test: _process_raw_file ownership guard
# ---------------------------------------------------------------------------


class TestProcessRawFileOwnershipGuard:
    """Tests for _process_raw_file ownership guard for finance stock raws."""

    def test_stock_raw_skips_markdown_write(self, tmp_path):
        """_process_raw_file for a finance stock raw should NOT write markdown, only state."""
        from skills.rainevo.wiki_manager.batch import _process_raw_file

        config = _make_domain_config("finance", tmp_path)
        target_root = tmp_path / "finance"
        raw_file = _make_raw_stock_file(tmp_path, "300724", "捷佳伟创")

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        canonical_path = target_root / "个股分析" / "300724.SZ-捷佳伟创.md"
        canonical_path.parent.mkdir(parents=True, exist_ok=True)

        with patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
            _mock_stock_helpers(canonical_path),
        ), patch(
            "skills.rainevo.wiki_manager.batch.ensure_dir",
        ):
            result = _process_raw_file(
                raw_file, config, tmp_path / "finance" / "raw", target_root,
                None, compile_state, state_lock, dry_run=False,
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        # Verify: result has skip_reason
        assert result is not None
        assert result.get("skipped") is True
        assert result.get("skip_reason") == "canonical_stock_owned_by_stock_merge"

        # Verify: record_compiled_state was called with correct args
        record_compiled_state.assert_called_once()
        call_kwargs = record_compiled_state.call_args
        assert call_kwargs.kwargs.get("category") == "个股分析"
        assert call_kwargs.kwargs.get("domain") == "finance"

    def test_stock_raw_dry_run_does_not_record_state(self, tmp_path):
        """When dry_run=True, _process_raw_file should skip recording state."""
        from skills.rainevo.wiki_manager.batch import _process_raw_file

        config = _make_domain_config("finance", tmp_path)
        target_root = tmp_path / "finance"
        raw_file = _make_raw_stock_file(tmp_path, "300724", "捷佳伟创")

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        canonical_path = target_root / "个股分析" / "300724.SZ-捷佳伟创.md"
        canonical_path.parent.mkdir(parents=True, exist_ok=True)

        with patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
            _mock_stock_helpers(canonical_path),
        ), patch(
            "skills.rainevo.wiki_manager.batch.ensure_dir",
        ):
            result = _process_raw_file(
                raw_file, config, tmp_path / "finance" / "raw", target_root,
                None, compile_state, state_lock, dry_run=True,
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        assert result is not None
        assert result.get("skipped") is True
        assert result.get("skip_reason") == "canonical_stock_owned_by_stock_merge"
        # dry_run=True => record_compiled_state should NOT be called
        record_compiled_state.assert_not_called()

    def test_stock_raw_none_target_falls_through(self, tmp_path):
        """When _stock_merged_compiled_path returns None, normal compile proceeds."""
        from skills.rainevo.wiki_manager.batch import _process_raw_file

        config = _make_domain_config("finance", tmp_path)
        target_root = tmp_path / "finance"
        raw_file = _make_raw_stock_file(tmp_path, "999999", "未知股票")

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        with patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
            _mock_stock_helpers(None),
        ), patch(
            "skills.rainevo.wiki_manager.batch._resolve_category",
            return_value="macro",
        ), patch(
            "skills.rainevo.wiki_manager.batch._infer_subcategory",
            return_value=None,
        ), patch(
            "skills.rainevo.wiki_manager.batch._compiled_target_path",
        ), patch(
            "skills.rainevo.wiki_manager.batch.ensure_dir",
        ), patch(
            "skills.rainevo.wiki_manager.batch.load_markdown",
            return_value=({}, "test body"),
        ), patch(
            "skills.rainevo.wiki_manager.batch.markdown_title",
            return_value="test",
        ), patch(
            "skills.rainevo.wiki_manager.batch.call_with_fallback",
            return_value=("compiled content", "test_provider"),
        ), patch(
            "skills.rainevo.wiki_manager.batch.fallback_stats",
        ), patch(
            "skills.rainevo.wiki_manager.batch._normalize_generated",
            return_value="compiled content",
        ), patch(
            "skills.rainevo.wiki_manager.batch.normalize_frontmatter",
            return_value={},
        ), patch(
            "skills.rainevo.wiki_manager.batch.quality_report_dict",
            return_value={"passed": True, "score": 100},
        ), patch(
            "skills.rainevo.wiki_manager.batch._render_generated",
            return_value="rendered",
        ), patch(
            "skills.rainevo.wiki_manager.batch.dump_markdown",
            return_value="full content",
        ), patch(
            "skills.rainevo.wiki_manager.batch._manual_notes",
            return_value="",
        ):
            result = _process_raw_file(
                raw_file, config, tmp_path / "finance" / "raw", target_root,
                None, compile_state, state_lock, dry_run=False,
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        # Falls through => not skipped
        assert result is not None
        assert result.get("skipped") is not True

    def test_non_finance_domain_no_guard(self, tmp_path):
        """Non-finance domain raw should NOT trigger stock guard."""
        from skills.rainevo.wiki_manager.batch import _process_raw_file

        config = _make_domain_config("ai", tmp_path)
        target_root = tmp_path / "ai"
        raw_file = _make_ai_raw_file(tmp_path)

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        helpers_patch = patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
        )
        resolve_patch = patch(
            "skills.rainevo.wiki_manager.batch._resolve_category",
            return_value="ai",
        )
        infer_patch = patch(
            "skills.rainevo.wiki_manager.batch._infer_subcategory",
            return_value=None,
        )
        target_patch = patch(
            "skills.rainevo.wiki_manager.batch._compiled_target_path",
        )
        ensure_patch = patch("skills.rainevo.wiki_manager.batch.ensure_dir")
        load_patch = patch(
            "skills.rainevo.wiki_manager.batch.load_markdown",
            return_value=({}, "ai body"),
        )
        title_patch = patch(
            "skills.rainevo.wiki_manager.batch.markdown_title",
            return_value="ai title",
        )
        call_patch = patch(
            "skills.rainevo.wiki_manager.batch.call_with_fallback",
            return_value=("ai compiled", "test"),
        )
        stats_patch = patch("skills.rainevo.wiki_manager.batch.fallback_stats")
        norm_gen_patch = patch(
            "skills.rainevo.wiki_manager.batch._normalize_generated",
            return_value="ai compiled",
        )
        norm_fm_patch = patch(
            "skills.rainevo.wiki_manager.batch.normalize_frontmatter",
            return_value={},
        )
        quality_patch = patch(
            "skills.rainevo.wiki_manager.batch.quality_report_dict",
            return_value={"passed": True, "score": 100},
        )
        render_patch = patch(
            "skills.rainevo.wiki_manager.batch._render_generated",
            return_value="rendered",
        )
        dump_patch = patch(
            "skills.rainevo.wiki_manager.batch.dump_markdown",
            return_value="full",
        )
        notes_patch = patch(
            "skills.rainevo.wiki_manager.batch._manual_notes",
            return_value="",
        )

        with helpers_patch, resolve_patch, infer_patch, target_patch, \
             ensure_patch, load_patch, title_patch, call_patch, stats_patch, \
             norm_gen_patch, norm_fm_patch, quality_patch, render_patch, \
             dump_patch, notes_patch:
            result = _process_raw_file(
                raw_file, config, tmp_path / "ai" / "raw", target_root,
                None, compile_state, state_lock, dry_run=False,
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        # Non-finance => stock guard never fires
        assert result is not None
        assert result.get("skipped") is not True


# ---------------------------------------------------------------------------
# Test: _process_raw_batch ownership guard
# ---------------------------------------------------------------------------


class TestProcessRawBatchOwnershipGuard:
    """Tests for _process_raw_batch ownership guard for finance stock raws."""

    def test_batch_stock_raw_skipped_not_in_llm(self, tmp_path):
        """_process_raw_batch should skip stock raws and not include them in LLM batch."""
        from skills.rainevo.wiki_manager.batch import _process_raw_batch

        config = _make_domain_config("finance", tmp_path)
        target_root = tmp_path / "finance"
        raw_file = _make_raw_stock_file(tmp_path, "300724", "捷佳伟创")

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        canonical_path = target_root / "个股分析" / "300724.SZ-捷佳伟创.md"
        canonical_path.parent.mkdir(parents=True, exist_ok=True)

        with patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
            _mock_stock_helpers(canonical_path),
        ), patch(
            "skills.rainevo.wiki_manager.batch.ensure_dir",
        ), patch(
            "skills.rainevo.wiki_manager.batch._resolve_category",
            return_value="个股分析",
        ), patch(
            "skills.rainevo.wiki_manager.batch.call_with_fallback",
        ) as mock_call:
            results = _process_raw_batch(
                [raw_file], config, tmp_path / "finance" / "raw", target_root,
                None, compile_state, state_lock, False,
                0, "",
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        # Stock raw should be skipped — no LLM call
        mock_call.assert_not_called()
        assert len(results) == 1
        assert results[0] is not None
        assert results[0].get("skipped") is True
        assert results[0].get("skip_reason") == "canonical_stock_owned_by_stock_merge"
        record_compiled_state.assert_called_once()

    def test_batch_non_stock_proceeds_normally(self, tmp_path):
        """Non-stock raw in finance batch should proceed normally."""
        from skills.rainevo.wiki_manager.batch import _process_raw_batch

        config = _make_domain_config("finance", tmp_path)
        target_root = tmp_path / "finance"
        raw_file = _make_non_stock_raw_file(tmp_path)

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        # Single file falls back to _process_raw_file
        with patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
            _mock_stock_helpers(None),
        ), patch(
            "skills.rainevo.wiki_manager.batch._resolve_category",
            return_value="宏观研究",
        ), patch(
            "skills.rainevo.wiki_manager.batch._compiled_target_path",
            return_value=target_root / "宏观研究" / (raw_file.stem + ".md"),
        ), patch(
            "skills.rainevo.wiki_manager.batch._process_raw_file",
            return_value={"raw": "x", "compiled": "y", "category": "宏观研究"},
        ) as mock_single:
            results = _process_raw_batch(
                [raw_file], config, tmp_path / "finance" / "raw", target_root,
                None, compile_state, state_lock, False,
                0, "",
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        # Non-stock falls through to _process_raw_file (single-file fallback)
        assert len(results) == 1
        mock_single.assert_called_once()

    def test_mixed_batch_stock_and_non_stock(self, tmp_path):
        """Batch with both stock and non-stock raws: stock skipped, non-stock processed."""
        from skills.rainevo.wiki_manager.batch import _process_raw_batch

        config = _make_domain_config("finance", tmp_path)
        target_root = tmp_path / "finance"
        stock_raw = _make_raw_stock_file(tmp_path, "300724", "捷佳伟创")
        non_stock_raw = _make_non_stock_raw_file(tmp_path)

        compile_state = {"version": 1, "sources": {}}
        state_lock = threading.Lock()
        record_compiled_state = MagicMock()
        wait_inter_file = MagicMock()

        canonical_path = target_root / "个股分析" / "300724.SZ-捷佳伟创.md"
        canonical_path.parent.mkdir(parents=True, exist_ok=True)

        def _helpers_side_effect():
            stock_fn = MagicMock(side_effect=lambda rp, tr: canonical_path if "300724" in str(rp) else None)
            return (stock_fn, _STOCK_MERGE_CATEGORY)

        with patch(
            "skills.rainevo.wiki_manager.batch._get_stock_merge_helpers",
            side_effect=_helpers_side_effect,
        ), patch(
            "skills.rainevo.wiki_manager.batch.ensure_dir",
        ), patch(
            "skills.rainevo.wiki_manager.batch._resolve_category",
            return_value="个股分析",
        ), patch(
            "skills.rainevo.wiki_manager.batch.call_with_fallback",
        ) as mock_call:
            results = _process_raw_batch(
                [stock_raw, non_stock_raw], config,
                tmp_path / "finance" / "raw", target_root,
                None, compile_state, state_lock, False,
                0, "",
                record_compiled_state=record_compiled_state,
                wait_inter_file=wait_inter_file,
            )

        # Stock raw is filtered out; only non-stock enters batch processing
        # Since only 1 non-stock file remains, it falls back to single-file path
        assert len(results) == 2
        # First result (stock raw) should be skipped
        assert results[0] is not None
        assert results[0].get("skipped") is True
        assert results[0].get("skip_reason") == "canonical_stock_owned_by_stock_merge"
