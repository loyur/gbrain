from __future__ import annotations

import json

from skills.rainevo.wiki_manager.batch import (
    _parse_batch_json,
    _parse_batch_legacy,
    _parse_batch_result,
)


def test_parse_batch_json_preserves_markdown_separators() -> None:
    raw = json.dumps(
        [
            {
                "index": 0,
                "title": "Page A",
                "content": "# Page A\n\n## 摘要\n\ntext\n\n---\n\nnot a page boundary",
            },
            {"index": 1, "title": "Page B", "content": "# Page B\n\n## 摘要\n\ntext"},
        ],
        ensure_ascii=False,
    )

    pages = _parse_batch_json(raw, 2)

    assert pages[0]["content"].count("---") == 1
    assert pages[0]["batch_fail_reason"] is None
    assert pages[1]["content"].startswith("# Page B")


def test_parse_batch_result_falls_back_to_legacy_when_json_fails() -> None:
    pages = _parse_batch_result("# Page A\n\nbody\n---\n# Page B\n\nbody", 2)

    assert [item["content"].splitlines()[0] for item in pages] == ["# Page A", "# Page B"]
    assert all(item["parser"] == "legacy" for item in pages)
    assert all(item["batch_fail_reason"] is None for item in pages)


def test_parse_batch_legacy_mismatch_marks_each_item_for_fallback() -> None:
    pages = _parse_batch_legacy("# Page A\n\nbody", 2)

    assert len(pages) == 2
    assert all(item["content"] == "" for item in pages)
    assert all(
        "legacy_separator_count_mismatch:1/2" in item["batch_fail_reason"]
        for item in pages
    )
