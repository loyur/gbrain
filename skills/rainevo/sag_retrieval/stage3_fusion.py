from __future__ import annotations

import logging
from collections import OrderedDict
from typing import Any, Dict, List

from .interface import FactRow, EntityRef

LOGGER = logging.getLogger(__name__)


def fuse_sag_results(
    *,
    facts: List[FactRow],
    entities: List[EntityRef],
    hop_facts_map: Dict[int, List[FactRow]],
    enable_rrf: bool = True,
    rrf_weights: Dict[int, float] | None = None,
) -> Dict[str, Any]:
    """Stage 3: 去重 → RRF 融合 → 排序 → 页码组织。

    Args:
        facts: 所有阶段收集的事实行列表
        entities: 所有阶段涉及的实体列表
        hop_facts_map: hop -> facts 映射（用于 RRF 分层排序）
        enable_rrf: 是否启用 RRF 融合（否则按 hop+score 排序）
        rrf_weights: 每层 hop 的权重，默认 {0: 1.0, 1: 0.7, 2: 0.5}

    Returns:
        Dict with keys: "facts", "entities", "pages"
    """
    if rrf_weights is None:
        rrf_weights = {0: 1.0, 1: 0.7, 2: 0.5}

    # 1. 去重
    deduped_facts = _dedup_facts(facts)
    deduped_entities = _dedup_entities(entities)

    # 2. RRF 融合（按 hop 分层）
    if enable_rrf and hop_facts_map:
        fused = _rrf_fuse(deduped_facts, hop_facts_map, rrf_weights)
    else:
        fused = _sort_by_hop_then_score(deduped_facts)

    # 3. 构建页面清单
    pages = _build_page_list(fused, deduped_entities)

    return {
        "facts": fused,
        "entities": deduped_entities,
        "pages": pages,
    }


def _dedup_facts(facts: List[FactRow]) -> List[FactRow]:
    seen: set = set()
    result: List[FactRow] = []
    for f in facts:
        key = f"{f.entity_slug}:::{f.fact[:200]}"
        if key not in seen:
            seen.add(key)
            result.append(f)
    return result


def _dedup_entities(entities: List[EntityRef]) -> List[EntityRef]:
    seen: set = set()
    result: List[EntityRef] = []
    for e in entities:
        key = e.slug or e.name
        if key not in seen:
            seen.add(key)
            result.append(e)
    return result


def _rrf_fuse(
    facts: List[FactRow],
    hop_facts_map: Dict[int, List[FactRow]],
    weights: Dict[int, float],
    k: int = 60,
) -> List[FactRow]:
    """RRF (Reciprocal Rank Fusion) 融合多 hop 结果。

    每个 hop 视为一个独立 ranker，权重递减。

    Args:
        facts: 去重后的事实列表
        hop_facts_map: hop -> facts 映射
        weights: 每层 hop 权重
        k: RRF 常数（默认 60）

    Returns:
        按 RRF score 降序排列的事实列表
    """
    scores: Dict[str, float] = {}
    fact_map: Dict[str, FactRow] = {}

    for hop, weight in weights.items():
        hop_list = hop_facts_map.get(hop, [])
        for rank, fact in enumerate(hop_list):
            key = f"{fact.entity_slug}:::{fact.fact[:200]}"
            fact_map.setdefault(key, fact)
            # RRF: weight * (1 / (k + rank))
            scores[key] = (
                scores.get(key, 0.0) + weight * (1.0 / (k + rank + 1))
            )

    # 按 RRF score 降序排序
    ranked = sorted(
        facts,
        key=lambda f: scores.get(
            f"{f.entity_slug}:::{f.fact[:200]}", 0.0
        ),
        reverse=True,
    )
    return ranked


def _sort_by_hop_then_score(
    facts: List[FactRow],
) -> List[FactRow]:
    return sorted(
        facts, key=lambda f: (f.hop, -(f.score or 0.0))
    )


def _build_page_list(
    facts: List[FactRow],
    entities: List[EntityRef],
) -> List[Dict[str, Any]]:
    pages: Dict[str, Dict[str, Any]] = OrderedDict()
    for f in facts:
        key = f.source_slug
        if key and key not in pages:
            pages[key] = {
                "slug": key,
                "title": f.source_title or key,
                "entity_slug": f.entity_slug,
                "hop": f.hop,
            }
    for e in entities:
        key = e.slug or e.name
        if key and key not in pages:
            pages[key] = {
                "slug": key,
                "title": e.name,
                "entity_slug": e.slug or e.name,
                "hop": 0,
            }
    return list(pages.values())


__all__ = [
    "fuse_sag_results",
]
