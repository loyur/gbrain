from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set

from .interface import EntityRef, FactRow, StageResult
from .gbrain_bridge import GbrainClient

LOGGER = logging.getLogger(__name__)

# 中英文术语模式：用于从事实中提取新实体名
_ENTITY_NAME_RE = re.compile(
    r"(?:投资|参与|关联|涉及|收购|合并|合作|旗下|持股)"
    r"(?:了)?"
    r"['\"]?\s*([\u4e00-\u9fff\w]{2,20})"
)
_ENTITY_NAME_EN_RE = re.compile(
    r"(?:invested|partnered|acquired|backed|funded|led|joined|via)"
    r"(?:\s+in|\s+with)?\s+"
    r"([A-Z][A-Za-z0-9._-]{2,30})"
)

_SagOpts = Any


class Stage2Traverser:
    """Stage 2: 多跳扩展遍历。

    从 Stage 1 结果的 facts 和 pages 中提取新实体 → 继续搜索。
    """

    def __init__(self, client: GbrainClient, opts: _SagOpts):
        self.client = client
        self.opts = opts

    async def run(
        self,
        seed_entities: List[EntityRef],
        seed_facts: List[FactRow],
        max_depth: int = 2,
    ) -> StageResult:
        """执行多跳扩展遍历。

        Args:
            seed_entities: Stage 1 输出的实体列表
            seed_facts: Stage 1 输出的事实列表
            max_depth: 最大扩展深度

        Returns:
            StageResult — 包含所有深度扩展的实体和事实
        """
        all_facts: List[FactRow] = []
        all_entities: Dict[str, EntityRef] = {
            e.slug or e.name: e for e in seed_entities
        }
        hop_facts_map: Dict[int, List[FactRow]] = {}
        visited_slugs: Set[str] = set(
            e.slug for e in seed_entities if e.slug
        )

        current_facts = list(seed_facts)
        current_entities = list(seed_entities)

        for hop in range(1, max_depth + 1):
            LOGGER.info(
                "Stage 2 hop %d/%d: %d entities, %d facts so far",
                hop,
                max_depth,
                len(current_entities),
                len(current_facts),
            )

            # 从当前 facts 中提取新实体
            new_entities = self._extract_new_entities(
                current_facts, current_entities, visited_slugs
            )

            if not new_entities:
                LOGGER.info(
                    "No new entities found at hop %d, stopping traversal",
                    hop,
                )
                break

            # 搜索每个新实体
            hop_facts: List[FactRow] = []
            hop_entities: List[EntityRef] = []

            for entity_name in new_entities[
                : self.opts.max_new_entities_per_hop
            ]:
                if entity_name in visited_slugs:
                    continue

                # search + get 双通道找实体
                entity_ref = await self._find_entity(entity_name)
                if not entity_ref or (
                    entity_ref.slug
                    and entity_ref.slug in visited_slugs
                ):
                    continue

                visited_slugs.add(entity_ref.slug or entity_name)
                all_entities[entity_ref.slug or entity_name] = entity_ref
                hop_entities.append(entity_ref)

                # 获取该实体的事实
                raw_facts = self.client.list_facts(
                    entity_slug=entity_ref.slug or "",
                    limit=self.opts.max_facts_per_entity,
                )
                for f in raw_facts[: self.opts.max_facts_per_entity]:
                    row = FactRow.from_gbrain(
                        f,
                        entity_slug=entity_ref.slug or entity_name,
                        hop=hop,
                    )
                    hop_facts.append(row)
                    all_facts.append(row)

                # query 补充关联页面
                query_result = self.client.query(entity_name, limit=3)
                for item in query_result:
                    if not any(
                        f.source_slug == item.get("slug")
                        for f in all_facts
                    ):
                        all_facts.append(
                            FactRow(
                                entity_slug=entity_ref.slug
                                or entity_name,
                                entity_name=entity_name,
                                fact=item.get("excerpt") or "",
                                source_slug=item.get("slug", ""),
                                source_title=item.get("title", ""),
                                kind="hop_page",
                                hop=hop,
                                score=item.get("score"),
                            )
                        )

            hop_facts_map[hop] = hop_facts

            if not hop_entities:
                LOGGER.info(
                    "No new entities resolved at hop %d, stopping",
                    hop,
                )
                break

            # 为下一轮迭代准备
            current_facts = hop_facts
            current_entities = hop_entities

        return StageResult(
            entities=list(all_entities.values()),
            facts=all_facts,
            entity_map=all_entities,
            hop_facts_map=hop_facts_map,
            meta={
                "hops": len(hop_facts_map),
                "new_entities_found": len(all_entities)
                - len(seed_entities),
            },
        )

    def _extract_new_entities(
        self,
        facts: List[FactRow],
        known_entities: List[EntityRef],
        visited_slugs: Set[str],
    ) -> List[str]:
        """从事实文本中提取新实体候选名。"""
        candidates: Set[str] = set()
        known_names: Set[str] = set(e.name for e in known_entities)

        for fact_row in facts:
            text = fact_row.fact
            # 中文关联词匹配
            for match in _ENTITY_NAME_RE.finditer(text):
                name = match.group(1).strip()
                if (
                    name
                    and len(name) >= 2
                    and name not in known_names
                    and name not in visited_slugs
                ):
                    candidates.add(name)
            # 英文关联词匹配
            for match in _ENTITY_NAME_EN_RE.finditer(text):
                name = match.group(1).strip()
                if (
                    name
                    and len(name) >= 2
                    and name.lower()
                    not in {n.lower() for n in known_names}
                ):
                    candidates.add(name)

        return list(candidates)[: self.opts.max_new_entities_per_hop]

    async def _find_entity(self, name: str) -> Optional[EntityRef]:
        """通过 gbrain search 找到实体页面。"""
        results = self.client.search(name)
        if not results:
            return None
        best = results[0]
        slug = best.get("slug") or ""
        if not slug:
            return None
        # 通过 get 获取全量信息
        page = self.client.get(slug)
        if not page:
            return EntityRef(name=name, slug=slug)

        return EntityRef(
            name=page.get("title") or name,
            slug=slug,
            domain=page.get("domain"),
        )


__all__ = ["Stage2Traverser"]
