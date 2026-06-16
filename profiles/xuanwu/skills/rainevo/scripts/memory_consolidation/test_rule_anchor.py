from __future__ import annotations

from pathlib import Path
import sys

import pytest

MODULE_DIR = Path(__file__).resolve().parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

from conflict_checker import (
    apply_rule_anchor_filter,
    load_memory_rules,
)
from fusion_models import FusionHit

fusion_recall = pytest.importorskip(
    "fusion_recall",
    reason="legacy fusion_recall module is not present in the Rainevo runtime",
)


def _make_raw_hit(source_memory_id: str, text: str, score: float = 0.9) -> dict:
    return {
        "id": source_memory_id,
        "memory": text,
        "score": score,
        "metadata": {
            "source_memory_id": source_memory_id,
            "memory_id": source_memory_id,
            "source_type": "ai_memory",
            "source_kind": "fact",
            "data": text,
        },
    }


def test_rule_anchor_filters_conflicting_port_fact_and_keeps_normal_fact(tmp_path: Path):
    memory_path = tmp_path / "MEMORY.md"
    memory_path.write_text(
        "\n".join(
            [
                "# MEMORY",
                "铁律: SSH查QMT，禁止使用5001端口。",
                "普通说明: 这行不应进入宪法规则。",
            ]
        ),
        encoding="utf-8",
    )

    rules = load_memory_rules(memory_path)

    assert [rule["text"] for rule in rules] == ["铁律: SSH查QMT，禁止使用5001端口。"]

    raw_hits = [
        _make_raw_hit("fact-conflict", "QMT 可以直接用5001端口访问。"),
        _make_raw_hit("fact-ok", "QMT 需要走 SSH 登录后再查询。"),
    ]

    kept, decisions = apply_rule_anchor_filter(raw_hits, memory_path=memory_path, rules=rules)

    assert [hit["metadata"]["source_memory_id"] for hit in kept] == ["fact-ok"]
    assert decisions
    assert decisions[0]["source_memory_id"] == "fact-conflict"
    assert decisions[0]["action"] in {"filtered", "downranked"}
    assert any("SSH 查 QMT" in item["reason"] or "SSH查QMT" in item["rule_text"] for item in decisions[0]["conflicts"])


def test_recall_loads_rules_once_and_threads_them_into_rule_filter(monkeypatch):
    preloaded_rules = [
        {
            "rule_id": "rule-ssh-qmt",
            "line_no": 12,
            "text": "铁律: SSH查QMT，禁止使用5001端口。",
            "markers": ["铁律", "禁止"],
            "tokens": ["ssh", "qmt", "5001", "端口"],
            "memory_path": "/tmp/MEMORY.md",
        }
    ]
    seen = {"rules": None, "load_calls": 0}

    def fake_load_rules(memory_path):
        seen["load_calls"] += 1
        return list(preloaded_rules)

    def fake_gbrain_search(query, limit, user_id, filters):
        assert query == "怎么查QMT"
        seen["rules"] = fusion_recall._active_constitutional_rules()
        return [_make_raw_hit("fact-ok", "QMT 需要走 SSH 登录后再查询。")]

    def fake_enrich_hit(raw_hit):
        hit = FusionHit.from_gbrain_hit(raw_hit)
        hit.final_score = hit.semantic_score
        return hit

    monkeypatch.setattr(fusion_recall, "load_memory_rules", fake_load_rules)
    monkeypatch.setattr(fusion_recall, "gbrain_search", fake_gbrain_search)
    monkeypatch.setattr(fusion_recall, "build_kind_filters", lambda kind: {})
    monkeypatch.setattr(fusion_recall, "_enrich_hit", fake_enrich_hit)
    monkeypatch.setattr(fusion_recall, "recall_two_layer", lambda hits, **kwargs: hits)

    hits = fusion_recall.recall("怎么查QMT", mode="memory-first", limit=5)

    assert seen["load_calls"] == 1
    assert seen["rules"] == preloaded_rules
    assert [hit.source_memory_id for hit in hits] == ["fact-ok"]
