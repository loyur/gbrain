"""Test that _heuristic_compile() is blocked at runtime.

Uses file-level checks (reading source code) rather than importing modules
that use relative intra-package imports, which fail when run from tests/.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path


_PKG_DIR = Path(__file__).resolve().parent.parent


def _module_source(relpath: str) -> str:
    return (_PKG_DIR / relpath).read_text(encoding="utf-8")


def test_heuristic_compile_function_begins_with_raise():
    """Verify the _heuristic_compile function body starts with 'raise RuntimeError'."""
    source = _module_source("normalizers.py")
    # Find the function definition and check body starts with raise
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_heuristic_compile":
            body = node.body
            assert len(body) >= 1, (
                "_heuristic_compile should have at least one statement (the raise)"
            )
            first_stmt = body[0]
            assert isinstance(first_stmt, ast.Raise), (
                f"First statement of _heuristic_compile should be 'raise', "
                f"got {type(first_stmt).__name__}"
            )
            # Verify it raises RuntimeError
            assert isinstance(first_stmt.exc, ast.Call), (
                "The raise should be a call (e.g. raise RuntimeError(...))"
            )
            if hasattr(first_stmt.exc, "func") and hasattr(first_stmt.exc.func, "id"):
                assert first_stmt.exc.func.id == "RuntimeError", (
                    f"Should raise RuntimeError, got {first_stmt.exc.func.id}"
                )
            return

    pytest.fail("Could not find _heuristic_compile function in normalizers.py")


import pytest


def test_heuristic_compile_raises_runtime_error():
    """Verify _heuristic_compile source has RuntimeError raise."""
    source = _module_source("normalizers.py")
    # Search for the function definition and immediate raise
    # Type annotations may be present, so allow optional type annotation syntax
    func_start = re.search(
        r"def _heuristic_compile\(.*?\)\s*(?:->\s*\w+)?:\s*\n\s*raise\s+RuntimeError\(",
        source,
        re.DOTALL,
    )
    assert func_start is not None, (
        "_heuristic_compile should start with 'raise RuntimeError(...)'"
    )


def test_heuristic_compile_old_body_removed():
    """Verify the old heuristic compile algorithm body is gone."""
    source = _module_source("normalizers.py")
    # Old indicators that should no longer exist
    old_patterns = [
        "要点 1",
        "paragraphs[0]",
        'f"## 板块归类\\\\n- 当前板块',
    ]
    for pattern in old_patterns:
        assert pattern not in source, (
            f"_heuristic_compile still contains old logic: '{pattern}'"
        )


def test_compiler_no_longer_imports_heuristic():
    """compiler.py no longer imports _heuristic_compile (regression guard)."""
    source = _module_source("compiler.py")
    assert "_heuristic_compile" not in source, (
        "compiler.py still references _heuristic_compile"
    )


def test_recompile_no_longer_falls_back_to_heuristic():
    """recompile.py no longer falls back to _heuristic_compile on empty LLM output."""
    source = _module_source("recompile.py")
    # The only allowed reference is in the error message string describing what was forbidden
    # Check that no import or function call references _heuristic_compile
    lines = source.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if "_heuristic_compile" in stripped:
            # Allow the error message description
            if "forbidden" in stripped and "fallback" in stripped:
                continue
            pytest.fail(
                f"recompile.py still references _heuristic_compile at line {i+1}: {stripped}"
            )
