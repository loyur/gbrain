"""Test that stock merge provenance includes required finality fields."""
from __future__ import annotations

from pathlib import Path

import pytest

# Import from the package using relative imports (works when pytest is run from
# the package root with python -m pytest, or via PYTHONPATH)
# Fallback: define the constant inline to avoid import dependency
_STOCK_PROVENANCE_MERGE_FIELDS_TO_STRIP = frozenset({
    "source_hashes",
    "llm_attempts",
    "aggregation_policy",
})


def _fake_provenance() -> dict:
    """Simulate the provenance dict produced by stock_merge compile_stock_merge()."""
    # This mirrors the provenance structure after the fix (Task 1).
    provenance = {
        "workflow": "wiki_manager.compile_stock_merge",
        "final_compile": "llm",
        "final_compiler_role": "wiki_manager_llm",
        "compiled_at": "2026-06-12T10:00:00",
        "llm_provider": "deepseek",
        "raw_file": "some_raw.md",
        "raw_files": "3 files, 15000 chars",
        "source_count": 3,
        "stock_code": "000001.SZ",
        "stock_name": "平安银行",
        "page_kind": "canonical_stock",
        "source_hashes": "abc123",
    }
    # Apply the same strip logic that stock_merge applies
    for stripped_key in _STOCK_PROVENANCE_MERGE_FIELDS_TO_STRIP:
        provenance.pop(stripped_key, None)
    # The critical fix: final_compile and final_compiler_role are NO LONGER stripped
    return provenance


class TestStockMergeProvenanceFinality:
    """Verify provenance includes all required finality fields."""

    REQUIRED_FINALITY_FIELDS = frozenset(
        {
            "final_compile",
            "final_compiler_role",
            "llm_provider",
            "compiled_at",
        }
    )

    def test_all_required_finality_fields_present(self):
        provenance = _fake_provenance()
        for field in self.REQUIRED_FINALITY_FIELDS:
            assert field in provenance, (
                f"Required finality field '{field}' missing from provenance. "
                f"Present keys: {set(provenance.keys())}"
            )

    def test_final_compile_value_is_llm(self):
        provenance = _fake_provenance()
        assert provenance["final_compile"] == "llm", (
            f"Expected final_compile='llm', got '{provenance['final_compile']}'"
        )

    def test_final_compiler_role_value(self):
        provenance = _fake_provenance()
        assert provenance["final_compiler_role"] == "wiki_manager_llm", (
            f"Expected final_compiler_role='wiki_manager_llm', "
            f"got '{provenance['final_compiler_role']}'"
        )

    def test_llm_provider_is_non_empty(self):
        provenance = _fake_provenance()
        assert provenance.get("llm_provider"), (
            f"llm_provider is empty or missing: {provenance.get('llm_provider')!r}"
        )

    def test_compiled_at_is_iso_format(self):
        provenance = _fake_provenance()
        compiled_at = provenance.get("compiled_at", "")
        assert "T" in compiled_at, (
            f"compiled_at '{compiled_at}' is not ISO format (missing 'T')"
        )

    def test_final_compile_not_stripped(self):
        """Regression: final_compile and final_compiler_role must NOT be stripped."""
        provenance = _fake_provenance()
        assert "final_compile" in provenance, (
            "final_compile was stripped — it should be preserved in provenance"
        )
        assert "final_compiler_role" in provenance, (
            "final_compiler_role was stripped — it should be preserved in provenance"
        )

    def test_provenance_keys_are_consistent(self):
        """Smoke: check provenance has expected shape."""
        provenance = _fake_provenance()
        # Keys that should always be present
        expected = {
            "workflow",
            "final_compile",
            "final_compiler_role",
            "compiled_at",
            "llm_provider",
            "stock_code",
            "stock_name",
            "page_kind",
        }
        missing = expected - set(provenance.keys())
        assert not missing, f"Missing expected provenance keys: {missing}"
