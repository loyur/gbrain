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
    """Stage 1: 从查询中提取实体 → 搜索对应页面 → 提取关联内容。"""

    def __init__(self, client: GbrainClient, opts: _SagOpts):
        self.client = client
        self.opts = opts

    async def run(self, query: str) -> StageResult:
        """执行 Stage 1 全流程。"""
        entities = await self._extract_entities(query)
        meta = {"entities_extracted": len(entities), "entities_resolved": 0}

        if not entities:
            LOGGER.warning("No entities extracted from query: %s", query)
            return StageResult(
                entities=[], facts=[], entity_map={}, hop_facts_map={0: []}, meta=meta,
            )

        resolved_entities: List[EntityRef] = []
        all_facts: List[FactRow] = []
        entity_map: Dict[str, EntityRef] = {}

        for entity in entities[: self.opts.max_entities]:
            resolved = await self._resolve_entity(entity)
            if not resolved:
                continue
            resolved_entities.append(resolved)
            entity_map[resolved.slug or resolved.name] = resolved
            facts = await self._fetch_entity_content(resolved)
            all_facts.extend(facts)

        meta["entities_resolved"] = len(resolved_entities)
        LOGGER.info(
            "Stage 1: %d entities extracted, %d resolved, %d facts",
            len(entities), len(resolved_entities), len(all_facts),
        )

        return StageResult(
            entities=resolved_entities,
            facts=all_facts,
            entity_map=entity_map,
            hop_facts_map={0: all_facts},
            meta=meta,
        )

    async def _extract_entities(self, query: str) -> List[Dict[str, Any]]:
        """调用 LLM 提取查询中的关键实体。"""
        result = call_llm(
            prompt=ENTITY_EXTRACT_PROMPT.format(query=query),
            system_prompt="You extract key entities from queries.",
            max_tokens=512,
            temperature=0.1,
            route=self.opts.llm_route,
        )
        if not result.get("ok"):
            LOGGER.warning("LLM entity extraction failed: %s", result.get("error"))
            return []

        content = result.get("content", "").strip()
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", content, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(1).strip())
                except json.JSONDecodeError:
                    return []
            else:
                return []

        raw_entities = parsed if isinstance(parsed, list) else parsed.get("entities", [])
        if not isinstance(raw_entities, list):
            return []

        result_entities = []
        for e in raw_entities:
            name = str(e.get("name", "")).strip()
            if not name:
                continue
            result_entities.append({
                "name": name,
                "slug": str(e.get("slug", "") or "").strip() or None,
                "domain": str(e.get("domain", "") or "").strip() or None,
            })
        return result_entities

    async def _resolve_entity(self, entity: Dict[str, Any]) -> Optional[EntityRef]:
        """解析实体到 slug。先用 search 找页面，再用 get 读取详情。"""
        name = entity["name"]

        # 1. Try gbrain search to find matching page
        results = self.client.search(name)
        if results:
            best = results[0]
            slug = best.get("slug", "")
            if slug:
                page = self.client.get(slug)
                if page:
                    return EntityRef(
                        name=page.get("title") or name,
                        slug=slug,
                        domain=page.get("domain") or entity.get("domain"),
                    )
                return EntityRef(name=name, slug=slug, domain=entity.get("domain"))

        # 2. Fallback: try query hybrid search
        qresults = self.client.query(name, limit=3)
        if qresults:
            best = qresults[0]
            slug = best.get("slug", "")
            if slug:
                return EntityRef(name=name, slug=slug, domain=entity.get("domain"))

        return None

    async def _fetch_entity_content(self, entity: EntityRef) -> List[FactRow]:
        """获取实体关联内容作为事实列表。

        双重通道：
          1. gbrain get — 读取完整页面（frontmatter + body）
          2. gbrain query — 关联搜索补充
        """
        facts: List[FactRow] = []
        slug = entity.slug or ""

        # 通道 1: gbrain get 获取页面完整内容
        if slug:
            page = self.client.get(slug)
            if page:
                content = page.get("content", "")
                title = page.get("title") or entity.name
                domain = page.get("domain", "")
                tags = page.get("tags", [])

                # 用 frontmatter 标题/标签/domain 作为一条结构化「事实」
                tag_str = ", ".join(tags[:10]) if tags else ""
                summary_parts = [f"类型: {page.get('type', '')}"]
                if tag_str:
                    summary_parts.append(f"标签: {tag_str}")
                if domain:
                    summary_parts.append(f"领域: {domain}")
                summary = " | ".join(summary_parts)

                facts.append(FactRow(
                    entity_slug=slug,
                    entity_name=entity.name,
                    fact=summary,
                    source_slug=slug,
                    source_title=title,
                    kind="page_meta",
                    hop=0,
                ))

                # 取 body 前 500 字作为内容摘要
                body_preview = content[:500].strip()
                if body_preview:
                    facts.append(FactRow(
                        entity_slug=slug,
                        entity_name=entity.name,
                        fact=body_preview,
                        source_slug=slug,
                        source_title=title,
                        kind="page_body",
                        hop=0,
                    ))

        # 通道 2: gbrain query 搜索关联内容
        query_result = self.client.query(entity.name, limit=5)
        for item in query_result:
            item_slug = item.get("slug", "")
            if any(f.source_slug == item_slug for f in facts):
                continue
            facts.append(FactRow(
                entity_slug=slug or entity.name,
                entity_name=entity.name,
                fact=item.get("excerpt") or item.get("content", ""),
                source_slug=item_slug,
                source_title=item.get("title", ""),
                kind="page_excerpt",
                hop=0,
                score=item.get("score"),
            ))

        return facts


__all__ = ["Stage1Extractor"]
