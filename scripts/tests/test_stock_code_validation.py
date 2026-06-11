#!/usr/bin/env python3
"""Regression tests for stock code normalization and validation.

Run: python3 scripts/tests/test_stock_code_validation.py
Can also be used with pytest.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Bootstrap workspace
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))


def _import_normalize():
    from scripts.news_to_wiki_raw import normalize_stock_code, _is_valid_stock_name, stock_pairs, NewsRow
    return normalize_stock_code, _is_valid_stock_name, stock_pairs, NewsRow


def _import_merge_validate():
    from skills.rainevo.wiki_manager.stock_merge import _validate_stock_code, _normalize_stock_ref
    return _validate_stock_code, _normalize_stock_ref


def test_normalize_stock_code():
    normalize_stock_code, _, _, _ = _import_normalize()

    # Known segments with explicit exchange — preserve
    assert normalize_stock_code("300724.SZ") == "300724.SZ"
    assert normalize_stock_code("688256.SH") == "688256.SH"
    assert normalize_stock_code("000333.SZ") == "000333.SZ"
    assert normalize_stock_code("002594.SZ") == "002594.SZ"
    assert normalize_stock_code("600036.SH") == "600036.SH"

    # 920xxx — always corrected to .BJ
    assert normalize_stock_code("920218.SH") == "920218.BJ"
    assert normalize_stock_code("920161.SH") == "920161.BJ"
    assert normalize_stock_code("920218.BJ") == "920218.BJ"

    # ETF-like codes are not stock wiki identities in this path.
    assert normalize_stock_code("159915.SZ") == ""
    assert normalize_stock_code("510050.SH") == ""
    assert normalize_stock_code("510300.SH") == ""

    # Index code with "wrong" exchange per prefix — preserve explicit
    assert normalize_stock_code("000300.SH") == "000300.SH"

    # Unknown segment with explicit exchange — reject.
    assert normalize_stock_code("700668.SH") == ""
    assert normalize_stock_code("145441.SH") == ""

    # Bare digits — infer from prefix
    assert normalize_stock_code("300724") == "300724.SZ"
    assert normalize_stock_code("688256") == "688256.SH"
    assert normalize_stock_code("000333") == "000333.SZ"
    assert normalize_stock_code("920218") == "920218.BJ"

    # Bare unknown digits — reject (same as original behavior)
    assert normalize_stock_code("123456") == ""
    assert normalize_stock_code("12345") == ""  # wrong length

    # Empty / None
    assert normalize_stock_code("") == ""
    assert normalize_stock_code(None) == ""

    # Prefix-style codes
    assert normalize_stock_code("sz300724") == "300724.SZ"
    assert normalize_stock_code("sh688256") == "688256.SH"
    assert normalize_stock_code("bj920218") == "920218.BJ"

    # Bare codes — inferred by first digit (matches original behavior)
    assert normalize_stock_code("159915") == ""  # 1 → not 0/3/6/4/8 → reject
    assert normalize_stock_code("510050") == ""  # 5 → reject
    assert normalize_stock_code("700668") == ""  # 7 → reject
    assert normalize_stock_code("560100") == ""  # 5 → reject


def test_is_valid_stock_name():
    _, _is_valid_stock_name, _, _ = _import_normalize()

    # Valid stock names
    assert _is_valid_stock_name("美的集团") is True
    assert _is_valid_stock_name("征和工业") is True
    assert _is_valid_stock_name("广和通") is True
    assert _is_valid_stock_name("宁德时代") is True

    # Invalid
    assert _is_valid_stock_name("") is False
    assert _is_valid_stock_name("x" * 25) is False  # too long
    assert _is_valid_stock_name("金利华电：拟收购中科西光航天82.50%股权 股票复牌") is False
    assert _is_valid_stock_name("锦富技术：股东赛尔新能源拟减持不超3%股份") is False
    assert _is_valid_stock_name("低空及卫星互联网增长，空天地有望全面受益.pdf") is False


def test_validate_stock_code():
    _validate_stock_code, _normalize_stock_ref = _import_merge_validate()

    # Known codes — preserved
    assert _validate_stock_code("300724.SZ") == "300724.SZ"
    assert _validate_stock_code("688256.SH") == "688256.SH"
    assert _validate_stock_code("000300.SH") == "000300.SH"  # index — preserved

    # 920xxx — corrected to BJ
    assert _validate_stock_code("920218.SH") == "920218.BJ"
    assert _validate_stock_code("920218.BJ") == "920218.BJ"

    # Unknown with explicit — preserved (backward compat)
    assert _validate_stock_code("700668.SH") == "700668.SH"

    # US stock — preserved
    assert _validate_stock_code("AAPL.US") == "AAPL.US"


def test_normalize_stock_ref():
    _, _normalize_stock_ref = _import_merge_validate()

    # Standard A-share codes
    assert _normalize_stock_ref("300724.SZ") == "300724.SZ"
    assert _normalize_stock_ref("688256.SH") == "688256.SH"

    # 920xxx correction
    assert _normalize_stock_ref("920218.SH") == "920218.BJ"

    # Preserve explicit exchange for unknown segments
    assert _normalize_stock_ref("700668.SH") == "700668.SH"

    # US stock
    assert _normalize_stock_ref("AAPL.US") == "AAPL.US"

    # Invalid inputs
    assert _normalize_stock_ref("") is None
    assert _normalize_stock_ref(None) is None


def test_repair_script_dry_run_no_changes():
    """Integration test: dry-run should not modify any files."""
    import tempfile
    import scripts.repair_finance_raw_stock_frontmatter as rp

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_dir = Path(tmpdir) / "个股分析"
        raw_dir.mkdir()

        # Monkeypatch RAW_ROOT
        orig = rp.RAW_ROOT
        rp.RAW_ROOT = Path(tmpdir)
        try:
            # Create a fake-code file using a code in FAKE_CODES
            fake_file = raw_dir / "news_data-2026-05-23-145441.SH-test.md"
            fake_file.write_text(
                '---\n'
                'stock_code: "145441.SH"\n'
                'stock_name: "test title"\n'
                'tags: ["stock"]\n'
                '---\n'
                '# Test\n',
                encoding="utf-8",
            )
            original_content = fake_file.read_text()

            # Dry run
            actions = rp.process_file(fake_file, dry_run=True)

            # File should be unchanged
            assert fake_file.read_text() == original_content, "dry-run modified file"
            assert len(actions) > 0, "dry-run should report actions"
            assert any("FAKE_CODE" in a for a in actions)
        finally:
            rp.RAW_ROOT = orig


def test_repair_script_conflict_detection():
    """Integration test: target conflict should be skipped."""
    import tempfile
    import scripts.repair_finance_raw_stock_frontmatter as rp

    with tempfile.TemporaryDirectory() as tmpdir:
        src_dir = Path(tmpdir) / "个股分析"
        dst_dir = Path(tmpdir) / "宏观研究"
        src_dir.mkdir(parents=True)
        dst_dir.mkdir(parents=True)

        orig = rp.RAW_ROOT
        rp.RAW_ROOT = Path(tmpdir)
        try:
            # Create source fake-code file
            src_file = src_dir / "news_data-2026-05-23-145441.SH-test.md"
            src_file.write_text(
                '---\n'
                'stock_code: "145441.SH"\n'
                'stock_name: "test title"\n'
                'tags: ["stock"]\n'
                '---\n'
                '# Test\n',
                encoding="utf-8",
            )

            # Pre-create target file to cause conflict
            dst_file = dst_dir / "news_data-2026-05-23-145441.SH-test.md"
            dst_file.write_text("conflict", encoding="utf-8")

            # Apply should detect conflict
            actions = rp.process_file(src_file, dry_run=False)
            assert any("CONFLICT" in a for a in actions), f"expected conflict, got: {actions}"
            # Source should still be unchanged
            assert src_file.exists(), "source file should still exist"
        finally:
            rp.RAW_ROOT = orig


def test_repair_script_920_correction():
    """Integration test: 920xxx.SH should be corrected to .BJ."""
    import tempfile
    from unittest.mock import patch
    import scripts.repair_finance_raw_stock_frontmatter as rp

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_dir = Path(tmpdir) / "个股分析"
        raw_dir.mkdir()

        orig = rp.RAW_ROOT
        rp.RAW_ROOT = Path(tmpdir)
        # Mock stock_basic to return deterministic results
        with patch.object(rp, '_load_stock_basic', return_value={'920218.BJ': '新天力'}):
            try:
                # Create 920xxx.SH file
                f920 = raw_dir / "news_data-2026-05-19-920218.SH-test.md"
                f920.write_text(
                    '---\n'
                    'stock_code: "920218.SH"\n'
                    'stock_name: "新天力"\n'
                    'tags: ["stock"]\n'
                    '---\n'
                    '# Test\n',
                    encoding="utf-8",
                )

                actions = rp.process_file(f920, dry_run=False)
                assert any("920_FIX" in a for a in actions), f"expected 920_FIX, got: {actions}"

                # Check the corrected file exists
                corrected = raw_dir / "news_data-2026-05-19-920218.BJ-test.md"
                assert corrected.exists(), "corrected file should exist"
                content = corrected.read_text()
                assert "920218.BJ" in content
            finally:
                rp.RAW_ROOT = orig


def test_repair_script_compiled_pollution():
    """Integration test: compiled pollution pages should be archived."""
    import tempfile
    import scripts.repair_finance_raw_stock_frontmatter as rp

    with tempfile.TemporaryDirectory() as tmpdir:
        compiled_dir = Path(tmpdir) / "个股分析"
        archive_dir = Path(tmpdir) / "archive" / "compiled_pollution" / "个股分析"
        compiled_dir.mkdir(parents=True)

        orig_compiled = rp.COMPILED_ROOT
        orig_archive = rp.ARCHIVE_ROOT
        rp.COMPILED_ROOT = Path(tmpdir)
        rp.ARCHIVE_ROOT = Path(tmpdir) / "archive"
        try:
            # Create a pollution page
            poll_file = compiled_dir / "700668.SH-test.md"
            poll_file.write_text("pollution", encoding="utf-8")

            actions = rp.process_compiled_pollution(dry_run=False)
            assert any("COMPILED_ARCHIVE" in a for a in actions), f"expected archive action, got: {actions}"

            # File should be moved to archive
            archived = Path(tmpdir) / "archive" / "compiled_pollution" / "个股分析" / "700668.SH-test.md"
            assert archived.exists(), f"archived file should exist at {archived}"
            assert not poll_file.exists(), "source should be removed"
        finally:
            rp.COMPILED_ROOT = orig_compiled
            rp.ARCHIVE_ROOT = orig_archive


def test_repair_script_compiled_dry_run():
    """Integration test: dry-run should not move compiled files."""
    import tempfile
    import scripts.repair_finance_raw_stock_frontmatter as rp

    with tempfile.TemporaryDirectory() as tmpdir:
        compiled_dir = Path(tmpdir) / "个股分析"
        compiled_dir.mkdir(parents=True)

        orig_compiled = rp.COMPILED_ROOT
        orig_archive = rp.ARCHIVE_ROOT
        rp.COMPILED_ROOT = Path(tmpdir)
        rp.ARCHIVE_ROOT = Path(tmpdir) / "archive"
        try:
            poll_file = compiled_dir / "145441.SH-test.md"
            poll_file.write_text("pollution", encoding="utf-8")
            original = poll_file.read_text()

            actions = rp.process_compiled_pollution(dry_run=True)
            assert any("COMPILED_ARCHIVE" in a for a in actions)
            assert poll_file.read_text() == original, "dry-run should not modify files"
        finally:
            rp.COMPILED_ROOT = orig_compiled
            rp.ARCHIVE_ROOT = orig_archive


def test_repair_script_compiled_conflict():
    """Integration test: existing archive target should be skipped."""
    import tempfile
    import scripts.repair_finance_raw_stock_frontmatter as rp

    with tempfile.TemporaryDirectory() as tmpdir:
        compiled_dir = Path(tmpdir) / "compiled" / "个股分析"
        compiled_dir.mkdir(parents=True)
        # Archive is OUTSIDE compiled tree to avoid scan interference
        archive_base = Path(tmpdir) / "archive"
        archive_sub = archive_base / "compiled_pollution" / "个股分析"
        archive_sub.mkdir(parents=True)

        orig_compiled = rp.COMPILED_ROOT
        orig_archive = rp.ARCHIVE_ROOT
        rp.COMPILED_ROOT = Path(tmpdir) / "compiled"
        rp.ARCHIVE_ROOT = archive_base
        try:
            poll_file = compiled_dir / "145441.SH-test.md"
            poll_file.write_text("pollution", encoding="utf-8")

            # Pre-create archive target to cause conflict
            archived = archive_sub / "145441.SH-test.md"
            archived.write_text("already archived", encoding="utf-8")

            actions = rp.process_compiled_pollution(dry_run=False)
            # Should skip due to conflict
            assert not any("COMPILED_ARCHIVE" in a for a in actions), \
                f"expected skip on conflict, got: {actions}"
            # Both files should be unchanged
            assert poll_file.exists(), "source should still exist"
            assert archived.read_text() == "already archived", "archive should not be overwritten"
        finally:
            rp.COMPILED_ROOT = orig_compiled
            rp.ARCHIVE_ROOT = orig_archive


def main() -> int:
    """Run all tests when executed directly."""
    import traceback
    tests = [
        test_normalize_stock_code,
        test_is_valid_stock_name,
        test_validate_stock_code,
        test_normalize_stock_ref,
        test_repair_script_dry_run_no_changes,
        test_repair_script_conflict_detection,
        test_repair_script_920_correction,
        test_repair_script_compiled_pollution,
        test_repair_script_compiled_dry_run,
        test_repair_script_compiled_conflict,
    ]
    passed = 0
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            passed += 1
            print(f"✅ {test_fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"❌ {test_fn.__name__}: {e}")
            traceback.print_exc()
        except Exception as e:
            failed += 1
            print(f"❌ {test_fn.__name__}: {e}")
            traceback.print_exc()

    if failed:
        print(f"\n❌ {failed}/{passed + failed} test(s) FAILED")
        return 1
    print(f"\n✅ All {passed} test suites passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
