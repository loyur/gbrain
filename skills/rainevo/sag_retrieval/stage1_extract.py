from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from skills.rainevo.core.llm_config import call_llm

from .interface import EntityRef, FactRow, StageResult
from .gbrain_bridge import GbrainClient
from .prompts import ENTITY_EXTRACT_PROMPT

LOGGER = logging.getLogger(__name__)

# Avoid circular type hint — SagOpts is just used for attribute access
_SagOpts = Any


class Stage1Extractor:
    """Stage 1: 从查询中提取实体 → 搜索对应页面 → 提取关联事实。"""

    def __init__(self, client: GbrainClient, opts: _SagOpts):
        self.client = client
        self.opts = opts

    async def run(self, query: str) -> StageResult:
        """执行 Stage 1 全流程。

        Args:
            query: 用户查询字符串

        Returns:
            StageResult — 包含提取的实体和关联事实
        """
        # 1. LLM 实体提取
        entities = await self._extract_entities(query)
        meta = {
            "entities_extracted": len(entities),
            "entities_resolved": 0,
        }

        if not entities:
            LOGGER.warning("No entities extracted from query: %s", query)
            return StageResult(
                entities=[],
                facts=[],
                entity_map={},
                hop_facts_map={0: []},
                meta=meta,
            )

        # 2. 对每个实体解析 slug + 搜索/读取事实
        resolved_entities: List[EntityRef] = []
        all_facts: List[FactRow] = []
        entity_map: Dict[str, EntityRef] = {}

        for entity in entities[: self.opts.max_entities]:
            resolved = await self._resolve_entity(entity)
            if not resolved:
                continue
            resolved_entities.append(resolved)
            entity_map[resolved.slug or resolved.name] = resolved

            facts = await self._fetch_entity_facts(resolved)
            all_facts.extend(facts)

        meta["entities_resolved"] = len(resolved_entities)
        LOGGER.info(
            "Stage 1: %d entities extracted, %d resolved, %d facts",
            len(entities),
            len(resolved_entities),
            len(all_facts),
        )

        return StageResult(
            entities=resolved_entities,
            facts=all_facts,
            entity_map=entity_map,
            hop_facts_map={0: all_facts},
            meta=meta,
        )

    async def _extract_entities(
        self, query: str
    ) -> List[Dict[str, Any]]:
        """调用 LLM 提取查询中的关键实体。"""
        result = call_llm(
            prompt=ENTITY_EXTRACT_PROMPT.format(query=query),
            system_prompt="You extract key entities from queries.",
            max_tokens=512,
            temperature=0.1,
            route=self.opts.llm_route,
        )
        if not result.get("ok"):
            LOGGER.warning(
                "LLM entity extraction failed: %s",
                result.get("error"),
            )
            return []

        content = result.get("content", "").strip()
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            # Fallback: try to extract JSON from markdown code block
            match = re.search(
                r"```(?:json)?\s*\n?(.*?)\n?```", content, re.DOTALL
            )
            if match:
                try:
                    parsed = json.loads(match.group(1).strip())
                except json.JSONDecodeError:
                    return []
            else:
                return []

        raw_entities = (
            parsed
            if isinstance(parsed, list)
            else parsed.get("entities", [])
        )
        if not isinstance(raw_entities, list):
            return []

        result_entities = []
        for e in raw_entities:
            name = str(e.get("name", "")).strip()
            if not name:
                continue
            slug_raw = str(e.get("slug", "") or "").strip()
            domain_raw = str(e.get("domain", "") or "").strip()
            result_entities.append(
                {
                    "name": name,
                    "slug": slug_raw or None,
                    "domain": domain_raw or None,
                }
            )
        return result_entities

    async def _resolve_entity(
        self, entity: Dict[str, Any]
    ) -> Optional[EntityRef]:
        """解析实体到 slug。如果已有 slug 则直接使用，否则用 gbrain search 查找。"""
        name = entity["name"]
        if entity.get("slug"):
            page = self.client.get(entity["slug"])
            if page:
                return EntityRef(
                    name=name,
                    slug=entity["slug"],
                    domain=entity.get("domain"),
                )

        # 用 gbrain search 找匹配页面
        results = self.client.search(name)
        if results:
            best = results[0]
            return EntityRef(
                name=name,
                slug=best.get("slug"),
                domain=entity.get("domain") or best.get("domain"),
            )

        return None

    async def _fetch_entity_facts(
        self, entity: EntityRef
    ) -> List[FactRow]:
        """从 gbrain 获取实体的关联事实。"""
        facts: List[FactRow] = []
        slug = entity.slug or ""

        # 方法 1: gbrain facts list
        raw_facts = self.client.list_facts(
            entity_slug=slug,
            limit=self.opts.max_facts_per_entity,
        )
        for f in raw_facts[: self.opts.max_facts_per_entity]:
            facts.append(
                FactRow.from_gbrain(f, entity_slug=slug, hop=0)
            )

        # 方法 2: gbrain query 搜索关联内容
        query_result = self.client.query(entity.name, limit=5)
        for item in query_result:
            # 避免重复
            if not any(
                f.source_slug == item.get("slug") for f in facts
            ):
                facts.append(
                    FactRow(
                        entity_slug=slug,
                        entity_name=entity.name,
                        fact=item.get("excerpt")
                        or item.get("content", ""),
                        source_slug=item.get("slug", ""),
                        source_title=item.get("title", ""),
                        kind="page_excerpt",
                        hop=0,
                        score=item.get("score"),
                    )
                )

        return facts


__all__ = ["Stage1Extractor"]
