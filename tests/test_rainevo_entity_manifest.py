from __future__ import annotations

import json
from pathlib import Path

from skills.rainevo.scripts import entity_manifest


def write_page(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_build_manifest_extracts_entities_and_relations(tmp_path) -> None:
    wiki_root = tmp_path / "MacClaw"
    write_page(
        wiki_root / "ai" / "compiled" / "AI架构研究" / "hybrid.md",
        """---
title: Hybrid Knowledge Engine
domain: ai
category: AI架构研究
tags:
  - memory
sources:
  - ai/raw/ai_raw/source.md
---
# Hybrid Knowledge Engine

## 主动召回
链接 [[ai/raw/ai_raw/source|source]]，并说明 Rainevo manifest。
""",
    )

    manifest = entity_manifest.build_manifest(wiki_root=wiki_root, domains=["ai"], scope="compiled")

    entity_names = {item["name"] for item in manifest["entities"]}
    relation_types = {item["type"] for item in manifest["relations"]}
    assert manifest["stats"]["documents"] == 1
    assert "Hybrid Knowledge Engine" in entity_names
    assert "AI架构研究" in entity_names
    assert "主动召回" in entity_names
    assert {"in_category", "has_tag", "has_section", "links_to", "derived_from"}.issubset(relation_types)


def test_write_manifest_outputs_json(tmp_path) -> None:
    output = tmp_path / "manifest.json"
    entity_manifest.write_manifest({"ok": True}, output)

    assert json.loads(output.read_text(encoding="utf-8")) == {"ok": True}


def test_build_manifest_limit_zero_returns_empty_manifest(tmp_path) -> None:
    wiki_root = tmp_path / "MacClaw"
    write_page(
        wiki_root / "ai" / "raw" / "ai_raw" / "source.md",
        "# Source\n",
    )

    manifest = entity_manifest.build_manifest(wiki_root=wiki_root, domains=["ai"], scope="raw", limit=0)

    assert manifest["stats"]["documents"] == 0
    assert manifest["documents"] == []
