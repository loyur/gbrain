"""Tests for the Alpha Zoo Registry."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from analysis.factor_lab.alpha_zoo.registry import (
    Registry,
    RegistryError,
    get_default_registry,
    load_alpha_meta_from_py,
    reset_default_registry,
)


class TestLoadAlphaMeta:
    def test_load_valid_meta(self):
        content = '''
__alpha_meta__ = {
    "id": "gtja191_001",
    "theme": ["momentum"],
    "formula_latex": "rank(close)",
    "columns_required": ["close"],
    "universe": ["equity_cn"],
    "frequency": ["1d"],
    "decay_horizon": 0,
    "min_warmup_bars": 0,
}
'''
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(content)
            path = Path(f.name)
        try:
            meta = load_alpha_meta_from_py(path)
            assert meta.id == "gtja191_001"
            assert meta.theme == ["momentum"]
        finally:
            path.unlink()

    def test_raise_on_missing_meta(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("x = 1")
            path = Path(f.name)
        try:
            with pytest.raises(RegistryError, match="__alpha_meta__ assignment not found"):
                load_alpha_meta_from_py(path)
        finally:
            path.unlink()


class TestRegistry:
    def test_registry_scans_zoo(self):
        """With the bundled zoo, should find gtja191 alphas."""
        reg = Registry()
        alphas = reg.list()
        assert len(alphas) > 0
        assert "gtja191_001" in alphas

    def test_registry_health(self):
        reg = Registry()
        health = reg.health()
        assert health["loaded"] > 0
        assert isinstance(health["failed"], int)

    def test_registry_list_zoo_filter(self):
        reg = Registry()
        gtja = reg.list(zoo="gtja191")
        assert len(gtja) == 191
        all_ids = reg.list()
        assert len(all_ids) > len(gtja)

    def test_registry_get(self):
        reg = Registry()
        alpha = reg.get("gtja191_001")
        assert alpha.id == "gtja191_001"
        assert alpha.zoo == "gtja191"

    def test_registry_get_missing(self):
        reg = Registry()
        with pytest.raises(KeyError):
            reg.get("nonexistent_999")

    def test_get_default_registry(self):
        reset_default_registry()
        reg = get_default_registry()
        assert len(reg.list()) > 0
        # Second call returns same instance
        reg2 = get_default_registry()
        assert reg is reg2
