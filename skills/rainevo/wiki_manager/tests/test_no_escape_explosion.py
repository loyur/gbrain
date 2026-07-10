"""Test: dump_markdown → load_markdown → dump_markdown round-trip stability.

Verifies the fix for the frontmatter backslash-escape explosion bug where
nested dict values (e.g. cross_references) gained extra escape layers on
each dump→load→dump cycle when serialized as flow YAML.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

# Ensure the parent package is importable via sys.path
_wm_parent = Path(__file__).resolve().parent.parent.parent  # rainevo/
if str(_wm_parent) not in sys.path:
    sys.path.insert(0, str(_wm_parent))

from wiki_manager._shared import dump_markdown, load_markdown


def _frontmatter_size(fm: dict) -> int:
    """Return byte size of the YAML frontmatter block."""
    return len(dump_markdown(fm, "").split("\n---\n")[0])


def _roundtrip(fm: dict, body: str, tmp_dir: Path) -> tuple[dict, str]:
    """dump_markdown → write → load_markdown, return (fm, body)."""
    text = dump_markdown(fm, body)
    p = tmp_dir / "roundtrip.md"
    p.write_text(text, encoding="utf-8")
    return load_markdown(p)


def test_cross_references_dict_roundtrip():
    """cross_references (nested dict with list[str] values) must not grow
    through repeated dump→load→dump cycles."""
    cross_references = {
        "same_sector": [
            "600519.SH-贵州茅台",
            "601318.SH-中国平安",
            "000858.SZ-五粮液",
        ],
        "same_theme": [
            "AI算力/CPO",
            "AI算力/液冷",
            "半导体/先进封装",
        ],
        "related_topics": [
            "碳化硅",
            "eVTOL",
            "低空经济",
            "人形机器人",
            "固态电池",
        ],
    }

    fm = {
        "title": "688556.SH-高测股份",
        "stock_code": "688556.SH",
        "stock_name": "高测股份",
        "category": "个股分析",
        "cross_references": cross_references,
        "updated": "2025-07-09",
    }
    body = "## 基本面分析\n\n高测股份是光伏硅片切割设备龙头。\n"

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # Round 1: dump → load
        fm1, body1 = _roundtrip(fm, body, tmp)

        # Round 2: dump → load
        fm2, body2 = _roundtrip(fm1, body1, tmp)

        # Round 3: dump → load
        fm3, body3 = _roundtrip(fm2, body2, tmp)

    # ── Assertions ──
    # cross_references must still be a dict after all rounds
    assert isinstance(fm3.get("cross_references"), dict), (
        f"cross_references degraded to {type(fm3.get('cross_references'))} "
        "after 3 round-trips"
    )

    # Structure must be preserved
    cr3 = fm3["cross_references"]
    assert "same_sector" in cr3
    assert "same_theme" in cr3
    assert "related_topics" in cr3
    assert all(isinstance(v, list) for v in cr3.values()), (
        f"Values degraded: { {k: type(v) for k, v in cr3.items()} }"
    )

    # Values must match original
    assert cr3["same_sector"] == cross_references["same_sector"], (
        f"same_sector changed: {cr3['same_sector']!r}"
    )
    assert cr3["same_theme"] == cross_references["same_theme"], (
        f"same_theme changed: {cr3['same_theme']!r}"
    )
    assert cr3["related_topics"] == cross_references["related_topics"], (
        f"related_topics changed: {cr3['related_topics']!r}"
    )

    # ── Size stability ──
    size0 = _frontmatter_size(fm)
    size1 = _frontmatter_size(fm1)
    size2 = _frontmatter_size(fm2)
    size3 = _frontmatter_size(fm3)

    # Size must not grow (block YAML should be stable)
    assert size3 <= size1 * 1.05, (
        f"Frontmatter grew from {size1} to {size3} bytes "
        f"({size3/size1:.2f}x) after 3 round-trips — escape explosion!"
    )

    print(f"✓ cross_references round-trip stable: {size0} → {size1} → {size2} → {size3} bytes")


def test_large_cross_references_24_items():
    """24-item lists (max crossrefs cap) must not explode."""
    items_24 = [f"stock_{i:04d}.SH-测试股票{i}" for i in range(24)]
    cross_references = {
        "same_sector": items_24,
        "same_theme": items_24,
        "related_topics": [f"topic_{i}" for i in range(24)],
    }
    fm = {
        "title": "000001.SZ-测试",
        "stock_code": "000001.SZ",
        "stock_name": "测试",
        "cross_references": cross_references,
    }
    body = "Test body."

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sizes = []
        current_fm = fm
        current_body = body
        for round_num in range(5):
            text = dump_markdown(current_fm, current_body)
            sizes.append(len(text))
            p = tmp / f"round_{round_num}.md"
            p.write_text(text, encoding="utf-8")
            current_fm, current_body = load_markdown(p)

    # Size must be stable across 5 rounds (no exponential growth)
    assert sizes[-1] <= sizes[0] * 1.1, (
        f"Size grew from {sizes[0]} to {sizes[-1]} across 5 rounds: {sizes}"
    )
    print(f"✓ 24-item crossrefs stable over 5 rounds: {sizes}")


def test_no_double_escaped_quotes():
    """Strings containing quotes must not accumulate backslashes."""
    fm = {
        "title": "Test",
        "cross_references": {
            "same_theme": [
                "AI算力/CoWoS先进封装",
                'Topic with "quotes"',
                "Path\\with\\backslashes",
            ],
        },
    }
    body = "Test."

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for _ in range(3):
            text = dump_markdown(fm, body)
            p = tmp / "roundtrip.md"
            p.write_text(text, encoding="utf-8")
            fm, _ = load_markdown(p)

    # After round-trip, the string values must be identical
    themes = fm["cross_references"]["same_theme"]
    assert themes[0] == "AI算力/CoWoS先进封装", f"Got: {themes[0]!r}"
    assert themes[1] == 'Topic with "quotes"', f"Got: {themes[1]!r}"
    assert themes[2] == "Path\\with\\backslashes", f"Got: {themes[2]!r}"
    print("✓ No double-escaped quotes after 3 round-trips")


if __name__ == "__main__":
    test_cross_references_dict_roundtrip()
    test_large_cross_references_24_items()
    test_no_double_escaped_quotes()
    print("\n✅ All escape-explosion tests passed!")
