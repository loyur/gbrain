"""Tests for hot/index finalizer helpers in compiler.py."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock


from skills.rainevo.wiki_manager.compiler import (
    _compiled_items_have_real_changes,
    maybe_update_hot_index_after_compile,
)


class TestCompiledItemsHaveRealChanges(unittest.TestCase):
    """Test _compiled_items_have_real_changes helper."""

    def test_empty_list_returns_false(self):
        self.assertFalse(_compiled_items_have_real_changes([]))

    def test_real_change_returns_true(self):
        items = [{"compiled": "/some/path/file.md"}]
        self.assertTrue(_compiled_items_have_real_changes(items))

    def test_skipped_item_returns_false(self):
        items = [{"compiled": "/some/path/file.md", "skipped": True}]
        self.assertFalse(_compiled_items_have_real_changes(items))

    def test_empty_compiled_path_returns_false(self):
        items = [{"compiled": ""}]
        self.assertFalse(_compiled_items_have_real_changes(items))

    def test_none_compiled_returns_false(self):
        items = [{"compiled": None}]
        self.assertFalse(_compiled_items_have_real_changes(items))

    def test_mixed_skipped_and_real_returns_true(self):
        items = [
            {"compiled": "/some/path/file.md", "skipped": True},
            {"compiled": "/some/path/real.md"},
        ]
        self.assertTrue(_compiled_items_have_real_changes(items))

    def test_whitespace_only_compiled_returns_false(self):
        items = [{"compiled": "   "}]
        self.assertFalse(_compiled_items_have_real_changes(items))

    def test_all_skipped_returns_false(self):
        items = [
            {"compiled": "/path/a.md", "skipped": True},
            {"compiled": "/path/b.md", "skipped": True},
        ]
        self.assertFalse(_compiled_items_have_real_changes(items))


class TestMaybeUpdateHotIndexAfterCompile(unittest.TestCase):
    """Test maybe_update_hot_index_after_compile helper."""

    def setUp(self):
        self.domain = "finance"
        self.canonical = Path("/tmp/wiki/finance/compiled")
        self.items = [{"compiled": "/tmp/wiki/finance/compiled/test.md"}]

    def test_dry_run_returns_none(self):
        result = maybe_update_hot_index_after_compile(
            domain=self.domain,
            target_root=self.canonical,
            canonical_compiled_dir=self.canonical,
            dry_run=True,
            compiled_items=self.items,
        )
        self.assertIsNone(result)

    def test_empty_items_returns_none(self):
        result = maybe_update_hot_index_after_compile(
            domain=self.domain,
            target_root=self.canonical,
            canonical_compiled_dir=self.canonical,
            dry_run=False,
            compiled_items=[],
        )
        self.assertIsNone(result)

    def test_non_canonical_dir_returns_skipped(self):
        shadow_dir = Path("/tmp/wiki/shadow")
        result = maybe_update_hot_index_after_compile(
            domain=self.domain,
            target_root=shadow_dir,
            canonical_compiled_dir=self.canonical,
            dry_run=False,
            compiled_items=self.items,
        )
        self.assertIsNotNone(result)
        self.assertTrue(result.get("skipped"))
        self.assertEqual(result.get("reason"), "non_canonical_compiled_dir")

    def test_real_changes_calls_update_domain(self):
        with patch(
            "skills.rainevo.wiki_manager.update_hot_index.update_domain"
        ) as mock_update:
            mock_update.return_value = 1
            # Create a real temp dir for target_root to match canonical
            import tempfile
            with tempfile.TemporaryDirectory() as tmpdir:
                canon = Path(tmpdir) / "compiled"
                canon.mkdir()
                items = [{"compiled": str(canon / "test.md")}]
                result = maybe_update_hot_index_after_compile(
                    domain=self.domain,
                    target_root=canon,
                    canonical_compiled_dir=canon,
                    dry_run=False,
                    compiled_items=items,
                )
                mock_update.assert_called_once()
                call_kwargs = mock_update.call_args
                self.assertEqual(call_kwargs.args, (self.domain,))
                self.assertEqual(call_kwargs.kwargs.get("dry_run"), False)
                self.assertIsNotNone(result)
                self.assertTrue(result.get("updated"))
                self.assertEqual(result.get("domain"), self.domain)

    def test_no_changes_from_update_domain(self):
        with patch(
            "skills.rainevo.wiki_manager.update_hot_index.update_domain"
        ) as mock_update:
            mock_update.return_value = 0
            import tempfile
            with tempfile.TemporaryDirectory() as tmpdir:
                canon = Path(tmpdir) / "compiled"
                canon.mkdir()
                items = [{"compiled": str(canon / "test.md")}]
                result = maybe_update_hot_index_after_compile(
                    domain=self.domain,
                    target_root=canon,
                    canonical_compiled_dir=canon,
                    dry_run=False,
                    compiled_items=items,
                )
                mock_update.assert_called_once()
                self.assertIsNotNone(result)
                self.assertFalse(result.get("updated"))


if __name__ == "__main__":
    unittest.main()
