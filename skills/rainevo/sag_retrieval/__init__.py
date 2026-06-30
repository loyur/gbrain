from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .interface import SagResult, SagMeta
from .stage1_extract import Stage1Extractor
from .stage2_traverse import Stage2Traverser
from .stage3_fusion import fuse_sag_results
from .gbrain_bridge import GbrainClient

LOGGER = logging.getLogger("sag_retrieval")


@dataclass
class SagOpts:
    """SAG 多跳检索配置参数。"""

    max_depth: int = 2
    max_entities: int = 5
    max_facts_per_entity: int = 20
    max_new_entities_per_hop: int = 5
    timeout_per_call: int = 30
    enable_rrf: bool = True
    rrf_weight_hop0: float = 1.0
    rrf_weight_hop1: float = 0.7
    rrf_weight_hop2: float = 0.5
    llm_route: str = "default"
    verbose: bool = False


async def build_sag_arm(
    query: str,
    *,
    opts: Optional[SagOpts] = None,
    gbrain: Optional[GbrainClient] = None,
) -> SagResult:
    """SAG 三阶段多跳检索顶层入口。

    Args:
        query: 用户查询字符串
        opts: 配置参数（可选）
        gbrain: 可复用的 GbrainClient 实例（可选）

    Returns:
        SagResult — 包含所有检索结果和元信息
    """
    opts = opts or SagOpts()
    client = gbrain or GbrainClient(timeout=opts.timeout_per_call)
    start = time.monotonic()
    meta: Dict[str, Any] = {"hops": 0, "fired": True}

    try:
        # ── Stage 1: 实体提取 + 关联检索 ──
        extractor = Stage1Extractor(client, opts)
        stage1_result = await extractor.run(query)
        meta["stage1"] = stage1_result.meta

        # ── Stage 2: 多跳扩展 ──
        if opts.max_depth > 1 and stage1_result.entities:
            traverser = Stage2Traverser(client, opts)
            stage2_result = await traverser.run(
                seed_entities=stage1_result.entities,
                seed_facts=stage1_result.facts,
                max_depth=opts.max_depth,
            )
            meta["stage2"] = stage2_result.meta
        else:
            stage2_result = None

        # ── Stage 3: 结果融合 ──
        all_facts = list(stage1_result.facts)
        all_entities = dict(stage1_result.entity_map)
        if stage2_result:
            all_facts.extend(stage2_result.facts)
            all_entities.update(stage2_result.entity_map)

        hop_facts_map: Dict[int, List] = dict(stage1_result.hop_facts_map)
        if stage2_result:
            hop_facts_map.update(stage2_result.hop_facts_map)

        fused = fuse_sag_results(
            facts=all_facts,
            entities=list(all_entities.values()),
            hop_facts_map=hop_facts_map,
            enable_rrf=opts.enable_rrf,
            rrf_weights={
                0: opts.rrf_weight_hop0,
                1: opts.rrf_weight_hop1,
                2: opts.rrf_weight_hop2,
            },
        )

        elapsed = time.monotonic() - start
        return SagResult(
            ok=True,
            hops=meta.get("stage2", {}).get("hops", 1) if stage2_result else 1,
            entities=fused["entities"],
            facts=fused["facts"],
            pages=fused["pages"],
            meta=SagMeta(
                fired=True,
                entities_extracted=meta.get("stage1", {}).get("entities_extracted", 0),
                entities_resolved=meta.get("stage1", {}).get("entities_resolved", 0),
                stage1_facts=len(stage1_result.facts),
                stage2_facts=len(stage2_result.facts) if stage2_result else 0,
                errored=False,
                duration_ms=int(elapsed * 1000),
            ),
        )

    except Exception as exc:
        LOGGER.exception("SAG multi-hop retrieval failed")
        elapsed = time.monotonic() - start
        return SagResult(
            ok=False,
            hops=0,
            entities=[],
            facts=[],
            pages=[],
            meta=SagMeta(
                fired=True,
                errored=True,
                error=str(exc),
                duration_ms=int(elapsed * 1000),
            ),
        )


__all__ = [
    "build_sag_arm",
    "SagOpts",
    "SagResult",
    "SagMeta",
    "GbrainClient",
    "Stage1Extractor",
    "Stage2Traverser",
    "fuse_sag_results",
]
