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
        """执行多跳扩展遍历。"""
        all_facts: List[FactRow] = []
        all_entities: Dict[str, EntityRef] = {
            e.slug or e.name: e for e in seed_entities
        }
        hop_facts_map: Dict[int, List[FactRow]] = {}
        visited_slugs: Set[str] = {e.slug for e in seed_entities if e.slug}

        current_facts = list(seed_facts)
        current_entities = list(seed_entities)

        for hop in range(1, max_depth + 1):
            LOGGER.info(
                "Stage 2 hop %d/%d: %d entities, %d facts so far",
                hop, max_depth, len(current_entities), len(current_facts),
            )

            new_entities = self._extract_new_entities(
                current_facts, current_entities, visited_slugs,
            )

            if not new_entities:
                LOGGER.info("No new entities found at hop %d, stopping traversal", hop)
                break

            hop_facts: List[FactRow] = []
            hop_entities: List[EntityRef] = []

            for entity_name in new_entities[: self.opts.max_new_entities_per_hop]:
                if entity_name in visited_slugs:
                    continue

                entity_ref = await self._find_entity(entity_name)
                if not entity_ref or (
                    entity_ref.slug and entity_ref.slug in visited_slugs
                ):
                    continue

                visited_slugs.add(entity_ref.slug or entity_name)
                all_entities[entity_ref.slug or entity_name] = entity_ref
                hop_entities.append(entity_ref)

                # 读取实体页面内容
                slug = entity_ref.slug or ""
                if slug:
                    page = self.client.get(slug)
                    if page:
                        hop_facts.append(FactRow(
                            entity_slug=slug,
                            entity_name=entity_name,
                            fact=(page.get("content", "")[:500]),
                            source_slug=slug,
                            source_title=page.get("title") or entity_name,
                            kind="hop_page",
                            hop=hop,
                        ))

                # query 补充关联内容
                query_result = self.client.query(entity_name, limit=3)
                for item in query_result:
                    item_slug = item.get("slug", "")
                    if any(
                        f.source_slug == item_slug and f.hop == hop
                        for f in hop_facts
                    ):
                        continue
                    row = FactRow(
                        entity_slug=slug or entity_name,
                        entity_name=entity_name,
                        fact=item.get("excerpt") or "",
                        source_slug=item_slug,
                        source_title=item.get("title", ""),
                        kind="hop_page",
                        hop=hop,
                        score=item.get("score"),
                    )
                    hop_facts.append(row)
                    all_facts.append(row)

            hop_facts_map[hop] = hop_facts

            if not hop_entities:
                LOGGER.info("No new entities resolved at hop %d, stopping", hop)
                break

            current_facts = hop_facts
            current_entities = hop_entities

        return StageResult(
            entities=list(all_entities.values()),
            facts=all_facts,
            entity_map=all_entities,
            hop_facts_map=hop_facts_map,
            meta={
                "hops": len(hop_facts_map),
                "new_entities_found": len(all_entities) - len(seed_entities),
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
        known_names: Set[str] = {e.name for e in known_entities}

        for fact_row in facts:
            text = fact_row.fact
            for match in _ENTITY_NAME_RE.finditer(text):
                name = match.group(1).strip()
                if (
                    name
                    and len(name) >= 2
                    and name not in known_names
                    and name not in visited_slugs
                ):
                    candidates.add(name)
            for match in _ENTITY_NAME_EN_RE.finditer(text):
                name = match.group(1).strip()
                if name and len(name) >= 2 and name.lower() not in {n.lower() for n in known_names}:
                    candidates.add(name)

        return list(candidates)[: self.opts.max_new_entities_per_hop]

    async def _find_entity(self, name: str) -> Optional[EntityRef]:
        """通过 gbrain search + get 找到实体页面。"""
        results = self.client.search(name)
        if not results:
            qresults = self.client.query(name, limit=3)
            if qresults:
                best = qresults[0]
                slug = best.get("slug") or ""
                if slug:
                    return EntityRef(name=name, slug=slug)
            return None

        best = results[0]
        slug = best.get("slug") or ""
        if not slug:
            return None

        page = self.client.get(slug)
        if page:
            return EntityRef(
                name=page.get("title") or name,
                slug=slug,
                domain=page.get("domain"),
            )
        return EntityRef(name=name, slug=slug)


__all__ = ["Stage2Traverser"]
