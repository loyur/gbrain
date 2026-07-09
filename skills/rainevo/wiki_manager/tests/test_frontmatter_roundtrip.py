#!/usr/bin/env python3
"""Test: frontmatter dump→load→dump round-trip must not inflate.

Validates the fix for the cross_references backslash-explosion bug.
Two scenarios:
  A) cross_references dict survives 5 dump→load→dump cycles without growth
  B) cross_references is stripped by normalize_frontmatter, preventing
     it from entering the compile pipeline
"""
import sys
import tempfile
from pathlib import Path

# Ensure wiki_manager package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from skills.rainevo.wiki_manager._shared import (
    dump_markdown,
    load_markdown,
    normalize_frontmatter,
    CROSSREFS_EXCLUSIVE_KEYS,
    _strip_crossrefs_fields,
)


def test_crossrefs_round_trip_stable():
    """A) dump→load→dump with cross_references dict must not inflate."""
    fm = {
        "title": "测试股票",
        "type": "compiled",
        "domain": "finance",
        "category": "A股",
        "status": "published",
        "confidence": "medium",
        "generated_by": "wiki_manager",
        "cross_references": {
            "same_sector": [
                "A股/科技/股票A.md",
                "A股/科技/股票B.md",
                "A股/科技/股票C.md",
            ],
            "same_theme": [
                "A股/概念/人工智能.md",
                "A股/概念/半导体.md",
            ],
            "related_topics": [
                "A股/概念/芯片.md",
                "A股/概念/算力.md",
                "A股/概念/大模型.md",
            ],
        },
    }
    body = "# 测试股票\n\n## 摘要\n测试内容\n"

    sizes = []
    current = dump_markdown(fm, body)
    for i in range(5):
        sizes.append(len(current))
        # Parse it back
        tmp = Path(tempfile.mktemp(suffix=".md"))
        try:
            tmp.write_text(current, encoding="utf-8")
            parsed_fm, parsed_body = load_markdown(tmp)
        finally:
            tmp.unlink(missing_ok=True)
        # Re-dump
        current = dump_markdown(parsed_fm, parsed_body)

    print(f"  Round-trip sizes: {sizes}")
    # All sizes must be identical (no growth)
    assert len(set(sizes)) == 1, f"Size changed across rounds: {sizes}"
    # cross_references must still be a dict after round-trip
    tmp = Path(tempfile.mktemp(suffix=".md"))
    try:
        tmp.write_text(current, encoding="utf-8")
        final_fm, _ = load_markdown(tmp)
    finally:
        tmp.unlink(missing_ok=True)
    assert isinstance(final_fm.get("cross_references"), dict), (
        f"cross_references lost its type: {type(final_fm.get('cross_references'))}"
    )
    # Same sector entries must still be strings
    same_sector = final_fm["cross_references"].get("same_sector", [])
    assert all(isinstance(s, str) for s in same_sector), (
        f"same_sector entries are not strings: {[type(s) for s in same_sector]}"
    )
    print("  PASS: cross_references round-trip stable, no inflation")


def test_normalize_strips_crossrefs():
    """B) normalize_frontmatter must strip cross_references from its output."""
    fm = {
        "title": "测试股票",
        "type": "compiled",
        "domain": "finance",
        "category": "A股",
        "status": "published",
        "confidence": "medium",
        "generated_by": "wiki_manager",
        "cross_references": {
            "same_sector": ["A股/科技/股票A.md"],
            "same_theme": ["A股/概念/人工智能.md"],
            "related_topics": ["A股/概念/芯片.md"],
        },
    }
    result = normalize_frontmatter(
        frontmatter=fm,
        title="测试股票",
        domain="finance",
        category="A股",
        doc_type="compiled",
        generated_by="wiki_manager",
    )
    assert "cross_references" not in result, (
        f"cross_references leaked into normalize_frontmatter output: {list(result.keys())}"
    )
    print("  PASS: normalize_frontmatter strips cross_references")


def test_strip_crossrefs_helper():
    """C) _strip_crossrefs_fields only removes the intended keys."""
    fm = {
        "title": "test",
        "cross_references": {"same_sector": ["a.md"]},
        "provenance": {"workflow": "test"},
        "sources": ["raw/test.md"],
    }
    stripped = _strip_crossrefs_fields(fm)
    assert "cross_references" not in stripped
    assert stripped["title"] == "test"
    assert stripped["provenance"] == {"workflow": "test"}
    assert stripped["sources"] == ["raw/test.md"]
    print("  PASS: _strip_crossrefs_fields preserves non-crossrefs fields")


def test_normalize_existing_fm_merge():
    """D) Simulate multi_target.py {**existing_fm, **target_fm} merge path."""
    # existing_fm has cross_references (from previous crossrefs.py run)
    existing_fm = {
        "title": "测试股票",
        "type": "compiled",
        "domain": "finance",
        "created": "2025-01-01",
        "updated": "2025-06-01",
        "cross_references": {
            "same_sector": ["A股/科技/股票A.md", "A股/科技/股票B.md"],
            "same_theme": ["A股/概念/人工智能.md"],
            "related_topics": ["A股/概念/芯片.md"],
        },
    }
    target_fm = {
        "title": "测试股票",
        "stock_code": "000001",
        "stock_name": "测试股票",
    }
    merged = {**existing_fm, **target_fm}
    result = normalize_frontmatter(
        frontmatter=merged,
        title="测试股票",
        domain="finance",
        category="A股",
        doc_type="compiled",
        generated_by="wiki_manager",
    )
    assert "cross_references" not in result, (
        "cross_references leaked through {**existing_fm, **target_fm} merge"
    )
    assert result["stock_code"] == "000001", "target_fm fields not preserved"
    assert result["created"] == "2025-01-01", "existing_fm fields not preserved"
    print("  PASS: existing_fm merge path strips cross_references correctly")


def test_large_crossrefs_no_inflation():
    """E) Stress test: 24-item cross_references must not inflate."""
    fm = {
        "title": "热门股票",
        "type": "compiled",
        "domain": "finance",
        "category": "A股",
        "status": "published",
        "confidence": "high",
        "generated_by": "wiki_manager",
        "cross_references": {
            "same_sector": [f"A股/科技/股票{i:03d}.md" for i in range(10)],
            "same_theme": [f"A股/概念/主题{i:03d}.md" for i in range(8)],
            "related_topics": [f"A股/概念/相关{i:03d}.md" for i in range(6)],
        },
    }
    body = "# 热门股票\n\n## 摘要\n热门内容\n"

    sizes = []
    current = dump_markdown(fm, body)
    for i in range(5):
        sizes.append(len(current))
        tmp = Path(tempfile.mktemp(suffix=".md"))
        try:
            tmp.write_text(current, encoding="utf-8")
            parsed_fm, parsed_body = load_markdown(tmp)
        finally:
            tmp.unlink(missing_ok=True)
        current = dump_markdown(parsed_fm, parsed_body)

    print(f"  Stress-test round-trip sizes: {sizes}")
    assert len(set(sizes)) == 1, f"Size changed: {sizes}"
    print("  PASS: large cross_references round-trip stable")


if __name__ == "__main__":
    print("Testing frontmatter round-trip stability...\n")
    test_crossrefs_round_trip_stable()
    test_normalize_strips_crossrefs()
    test_strip_crossrefs_helper()
    test_normalize_existing_fm_merge()
    test_large_crossrefs_no_inflation()
    print("\nAll tests passed!")
