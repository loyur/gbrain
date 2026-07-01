# SAG 多跳检索 — Rainevo 子功能实现方案（纯 Python 模块）

> 将 SAG（SQL-RAG）三阶段多跳检索能力作为 Rainevo 的 Python 子模块实现，
> 不修改 gbrain 源码，不封装为 Hermes skill，通过 gbrain CLI/MCP 已有接口模拟 SQL JOIN 语义。

---

## 1. 模块设计

### 1.1 目录结构

```
~/.hermes/skills/rainevo/
└── sag_retrieval/                  # 新建子模块
    ├── __init__.py                 # 包入口，导出主要 API
    ├── interface.py                # 数据类 + 类型定义（接口契约）
    ├── stage1_extract.py           # Stage 1：实体提取 + 关联检索
    ├── stage2_traverse.py          # Stage 2：多跳扩展遍历
    ├── stage3_fusion.py            # Stage 3：结果融合（去重 + RRF + 排序）
    ├── gbrain_bridge.py            # gbrain CLI/MCP 调用封装
    ├── prompts.py                  # LLM Prompt 模板（实体提取）
    ├── cli.py                      # CLI 入口（argparse，可被 cron/agent shell 调用）
    └── tests/
        ├── __init__.py
        ├── test_stage1.py
        ├── test_stage2.py
        └── test_stage3.py
```

### 1.2 类/函数接口总览

| 模块 | 导出符号 | 类型 | 说明 |
|---|---|---|---|
| `__init__` | `build_sag_arm()` | async function | 顶层入口，编排三阶段 |
| `__init__` | `SagOpts` | dataclass | 配置参数 |
| `interface` | `SagResult`, `SagMeta` | dataclass | 输出结构 |
| `interface` | `EntityRef`, `FactRow` | dataclass | 中间数据 |
| `stage1_extract` | `Stage1Extractor` | class | 实体提取 + 关联检索 |
| `stage2_traverse` | `Stage2Traverser` | class | 多跳扩展 |
| `stage3_fusion` | `RrfFusion`, `DedupSort` | function | 结果融合 |
| `gbrain_bridge` | `GbrainClient` | class | gbrain CLI/MCP 封装 |
| `gbrain_bridge` | `format_entity_context` | function | 实体上下文格式化 |
| `prompts` | `ENTITY_EXTRACT_PROMPT` | str | LLM prompt |
| `cli` | `main()` | function | argparse CLI |

---

## 2. 数据流

```
用户查询（query: str）
    │
    ▼
┌─────────────────────────────────────────────────────┐
│  Stage 1 — 实体提取 + 关联检索                        │
│                                                     │
│  1. call_llm(query, prompt=ENTITY_EXTRACT_PROMPT)    │
│     → JSON: [{name, slug?, domain?}]                 │
│                                                     │
│  2. 对每个实体:                                        │
│     - gbrain search "<实体名>" (找页面 slug)            │
│     - gbrain get <slug> (读完整页面 + facts)           │
│     - gbrain facts list --entity <slug> (专用事实)     │
│                                                     │
│  3. 合并结果为 List[FactRow]                           │
└───────────┬─────────────────────────────────────────┘
            │ Stage1 结果
            ▼
┌─────────────────────────────────────────────────────┐
│  Stage 2 — 多跳扩展（loop max_depth 次）              │
│                                                     │
│  for hop in range(1, max_depth):                    │
│      new_entities = extract_new_entities(stage1_facts)│
│      for entity in new_entities:                     │
│          - gbrain search/query/get <new_entity>      │
│          - 提取关联事实                                │
│          - 延展事实集                                   │
│      if no new entities: break                       │
└───────────┬─────────────────────────────────────────┘
            │ Stages 1+2 合并结果
            ▼
┌─────────────────────────────────────────────────────┐
│  Stage 3 — 结果融合                                   │
│                                                     │
│  1. 按 href/slug 去重                                 │
│  2. RRF 融合（按 hop 分层权重）                         │
│  3. 按时间/置信度排序                                  │
│  4. 输出 SagResult                                    │
└──────────────────────┬──────────────────────────────┘
                       │ 最终输出
                       ▼
    {
      "ok": true,
      "hops": 2,
      "entities": [...],
      "facts": [...],
      "pages": [...],
      "meta": { "total_facts": ..., "total_entities": ..., "duration_ms": ... }
    }
```

### 时序图（简化）

```
用户         build_sag_arm()   gbrain_bridge        call_llm         gbrain CLI
 │                │                 │                  │                 │
 │── query ──────▶│                 │                  │                 │
 │                │── Stage 1 ─────▶│                  │                 │
 │                │                 │──实体提取 prompt─▶│                 │
 │                │                 │◀── JSON 实体列表 ─│                 │
 │                │                 │─── search/get ───────────────────▶│
 │                │                 │◀── 页面+事实 ────────────────────│
 │                │◀── Stage1 结果 ─│                                    │
 │                │                                                      │
 │                │── Stage 2 (loop depth=2) ──────────────────────────▶│
 │                │    search/get new entities                          │
 │                │◀── Stage2 结果 ──│                                    │
 │                │                                                      │
 │                │── Stage 3 (fusion) ──▶                              │
 │                │   dedup ── RRF ── sort                              │
 │◀── 最终结果 ────│                                                      │
```

---

## 3. 核心流程伪代码

### 3.1 `__init__.py` — 顶层入口

```python
from __future__ import annotations

import time
import logging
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
    max_depth: int = 2                     # 最大 hop 扩展次数
    max_entities: int = 5                  # Stage 1 最大候选实体数
    max_facts_per_entity: int = 20         # 每实体最大事实数
    max_new_entities_per_hop: int = 5      # 每 hop 扩展最大新实体数
    timeout_per_call: int = 30             # 单次 gbrain/LLM 调用超时
    enable_rrf: bool = True                # 是否启用 RRF 融合
    rrf_weight_hop0: float = 1.0           # Stage 1 RRF 权重
    rrf_weight_hop1: float = 0.7           # Stage 2 H=1 RRF 权重
    rrf_weight_hop2: float = 0.5           # Stage 2 H=2 RRF 权重
    llm_route: str = "default"             # call_llm route 名称
    verbose: bool = False


async def build_sag_arm(
    query: str,
    *,
    opts: Optional[SagOpts] = None,
    gbrain: Optional[GbrainClient] = None,
) -> SagResult:
    """SAG 三阶段多跳检索顶层入口。"""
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

        fused = fuse_sag_results(
            facts=all_facts,
            entities=list(all_entities.values()),
            hop_facts_map=stage1_result.hop_facts_map | (stage2_result.hop_facts_map if stage2_result else {}),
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
            hops=meta["stage2"]["hops"] if stage2_result else 1,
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
```

### 3.2 `stage1_extract.py` — 实体提取 + 关联检索

```python
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from skills.rainevo.core.llm_config import call_llm
from .interface import EntityRef, FactRow, StageResult
from .gbrain_bridge import GbrainClient
from .prompts import ENTITY_EXTRACT_PROMPT

LOGGER = logging.getLogger(__name__)


class Stage1Extractor:
    """Stage 1: 从查询中提取实体 → 搜索对应页面 → 提取关联事实。"""

    def __init__(self, client: GbrainClient, opts: "SagOpts"):
        self.client = client
        self.opts = opts

    async def run(self, query: str) -> StageResult:
        # 1. LLM 实体提取
        entities = await self._extract_entities(query)
        meta = {"entities_extracted": len(entities), "entities_resolved": 0}

        if not entities:
            LOGGER.warning("No entities extracted from query: %s", query)
            return StageResult(
                entities=[], facts=[], entity_map={}, hop_facts_map={0: []}, meta=meta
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
            # Fallback: try to extract JSON from markdown code block
            import re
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

        return [
            {"name": str(e.get("name", "")).strip(), "slug": str(e.get("slug", "") or "").strip() or None, "domain": str(e.get("domain", "") or "").strip() or None}
            for e in raw_entities
            if e.get("name")
        ]

    async def _resolve_entity(self, entity: Dict[str, Any]) -> Optional[EntityRef]:
        """解析实体到 slug。如果已有 slug 则直接使用，否则用 gbrain search 查找。"""
        name = entity["name"]
        if entity.get("slug"):
            page = self.client.get(entity["slug"])
            if page:
                return EntityRef(name=name, slug=entity["slug"], domain=entity.get("domain"))

        # 用 gbrain search 找匹配页面
        results = self.client.search(name)
        if results:
            best = results[0]
            return EntityRef(name=name, slug=best.get("slug"), domain=entity.get("domain") or best.get("domain"))

        return None

    async def _fetch_entity_facts(self, entity: EntityRef) -> List[FactRow]:
        """从 gbrain 获取实体的关联事实。"""
        facts: List[FactRow] = []
        slug = entity.slug or ""

        # 方法 1: gbrain facts list
        raw_facts = self.client.list_facts(entity_slug=slug)
        for f in raw_facts[: self.opts.max_facts_per_entity]:
            facts.append(FactRow.from_gbrain(f, entity_slug=slug, hop=0))

        # 方法 2: gbrain query 搜索关联内容
        query_result = self.client.query(entity.name, limit=5)
        for item in query_result:
            # 避免重复
            if not any(f.source_slug == item.get("slug") for f in facts):
                facts.append(FactRow(
                    entity_slug=slug,
                    entity_name=entity.name,
                    fact=item.get("excerpt") or item.get("content", ""),
                    source_slug=item.get("slug", ""),
                    source_title=item.get("title", ""),
                    kind="page_excerpt",
                    hop=0,
                    score=item.get("score"),
                ))

        return facts
```

### 3.3 `stage2_traverse.py` — 多跳扩展

```python
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Set

from .interface import EntityRef, FactRow, StageResult
from .gbrain_bridge import GbrainClient

LOGGER = logging.getLogger(__name__)

# 中英文术语模式：用于从事实中提取新实体名
_ENTITY_NAME_RE = re.compile(
    r"(?:投资|参与|关联|涉及|收购|合并|合作|旗下|持股)"
    r"['\"]?([\u4e00-\u9fff\w]{2,20})['\"]?"
)
_ENTITY_NAME_EN_RE = re.compile(
    r"(?:invested|partnered|acquired|backed|funded|led|joined|via)\s+"
    r"([A-Z][A-Za-z0-9._-]{2,30})"
)


class Stage2Traverser:
    """Stage 2: 多跳扩展遍历。

    从 Stage 1 结果的 facts 和 pages 中提取新实体 → 继续搜索。
    """

    def __init__(self, client: GbrainClient, opts: "SagOpts"):
        self.client = client
        self.opts = opts

    async def run(
        self,
        seed_entities: List[EntityRef],
        seed_facts: List[FactRow],
        max_depth: int = 2,
    ) -> StageResult:
        all_facts: List[FactRow] = []
        all_entities: Dict[str, EntityRef] = {e.slug or e.name: e for e in seed_entities}
        hop_facts_map: Dict[int, List[FactRow]] = {}
        visited_slugs: Set[str] = set(e.slug for e in seed_entities if e.slug)

        current_facts = list(seed_facts)
        current_entities = list(seed_entities)

        for hop in range(1, max_depth + 1):
            LOGGER.info("Stage 2 hop %d/%d: %d entities, %d facts so far", hop, max_depth, len(current_entities), len(current_facts))

            # 从当前 facts 中提取新实体
            new_entities = self._extract_new_entities(current_facts, current_entities, visited_slugs)

            if not new_entities:
                LOGGER.info("No new entities found at hop %d, stopping traversal", hop)
                break

            # 搜索每个新实体
            hop_facts: List[FactRow] = []
            hop_entities: List[EntityRef] = []

            for entity_name in new_entities[: self.opts.max_new_entities_per_hop]:
                if entity_name in visited_slugs:
                    continue

                # search + get 双通道找实体
                entity_ref = await self._find_entity(entity_name)
                if not entity_ref or (entity_ref.slug and entity_ref.slug in visited_slugs):
                    continue

                visited_slugs.add(entity_ref.slug or entity_name)
                all_entities[entity_ref.slug or entity_name] = entity_ref
                hop_entities.append(entity_ref)

                # 获取该实体的事实
                raw_facts = self.client.list_facts(entity_slug=entity_ref.slug or "")
                for f in raw_facts[: self.opts.max_facts_per_entity]:
                    row = FactRow.from_gbrain(f, entity_slug=entity_ref.slug or entity_name, hop=hop)
                    hop_facts.append(row)
                    all_facts.append(row)

                # query 补充关联页面
                query_result = self.client.query(entity_name, limit=3)
                for item in query_result:
                    if not any(f.source_slug == item.get("slug") for f in all_facts):
                        all_facts.append(FactRow(
                            entity_slug=entity_ref.slug or entity_name,
                            entity_name=entity_name,
                            fact=item.get("excerpt") or "",
                            source_slug=item.get("slug", ""),
                            source_title=item.get("title", ""),
                            kind="hop_page",
                            hop=hop,
                            score=item.get("score"),
                        ))

            hop_facts_map[hop] = hop_facts

            if not hop_entities:
                LOGGER.info("No new entities resolved at hop %d, stopping", hop)
                break

            # 为下一轮迭代准备
            current_facts = hop_facts
            current_entities = hop_entities
            if hop >= max_depth:
                break

        return StageResult(
            entities=list(all_entities.values()),
            facts=all_facts,
            entity_map=all_entities,
            hop_facts_map=hop_facts_map,
            meta={"hops": len(hop_facts_map), "new_entities_found": len(all_entities) - len(seed_entities)},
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
                if name and len(name) >= 2 and name not in known_names and name not in visited_slugs:
                    candidates.add(name)
            # 英文关联词匹配
            for match in _ENTITY_NAME_EN_RE.finditer(text):
                name = match.group(1).strip()
                if name and len(name) >= 2 and name.lower() not in {n.lower() for n in known_names}:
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
```

### 3.4 `stage3_fusion.py` — 结果融合

```python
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
    """Stage 3: 去重 → RRF 融合 → 排序 → 页码组织。"""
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
    """
    scores: Dict[str, float] = {}
    fact_map: Dict[str, FactRow] = {}

    for hop, weight in weights.items():
        hop_list = hop_facts_map.get(hop, [])
        for rank, fact in enumerate(hop_list):
            key = f"{fact.entity_slug}:::{fact.fact[:200]}"
            fact_map.setdefault(key, fact)
            # RRF: weight * (1 / (k + rank))
            scores[key] = scores.get(key, 0.0) + weight * (1.0 / (k + rank + 1))

    # 按 RRF score 降序排序
    ranked = sorted(facts, key=lambda f: scores.get(f"{f.entity_slug}:::{f.fact[:200]}", 0.0), reverse=True)
    return ranked


def _sort_by_hop_then_score(facts: List[FactRow]) -> List[FactRow]:
    return sorted(facts, key=lambda f: (f.hop, -(f.score or 0.0)))


def _build_page_list(facts: List[FactRow], entities: List[EntityRef]) -> List[Dict[str, Any]]:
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
```

### 3.5 `gbrain_bridge.py` — gbrain CLI/MCP 调用封装

```python
from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from .engine import engine_bin

LOGGER = logging.getLogger(__name__)

WORKSPACE_ROOT = Path(__file__).resolve().parents[5]


class GbrainClient:
    """封装 gbrain CLI 调用，模拟 MCP 接口语义。"""

    def __init__(self, timeout: int = 30):
        self._bin = engine_bin()
        self._timeout = timeout
        self._workspace_root = WORKSPACE_ROOT

    def query(self, question: str, limit: int = 10, **kwargs) -> List[Dict[str, Any]]:
        """gbrain query — 混合搜索（向量+关键词）。"""
        cmd = [
            self._bin, "query", question,
            "--limit", str(limit),
            "--json",
            "--no-expand",
        ]
        return self._run_and_parse(cmd)

    def search(self, keyword: str, limit: int = 10) -> List[Dict[str, Any]]:
        """gbrain search — 关键词搜索。"""
        cmd = [
            self._bin, "search", keyword,
            "--limit", str(limit),
            "--json",
        ]
        return self._run_and_parse(cmd)

    def get(self, slug: str) -> Optional[Dict[str, Any]]:
        """gbrain get — 读取完整页面。"""
        cmd = [self._bin, "get", slug, "--json"]
        results = self._run_and_parse(cmd)
        return results[0] if results else None

    def list_facts(self, entity_slug: str, limit: int = 20) -> List[Dict[str, Any]]:
        """gbrain facts list — 查询实体关联事实。"""
        cmd = [
            self._bin, "facts", "list",
            "--entity", entity_slug,
            "--limit", str(limit),
            "--json",
        ]
        return self._run_and_parse(cmd)

    def recall(self, entity_slug: str) -> Optional[Dict[str, Any]]:
        """gbrain recall — 热记忆召回。"""
        cmd = [
            self._bin, "recall",
            "--entity", entity_slug,
            "--json",
        ]
        results = self._run_and_parse(cmd)
        return results[0] if results else None

    # ── 内部方法 ─────────────────────────────────

    def _run_and_parse(self, cmd: List[str]) -> List[Dict[str, Any]]:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self._workspace_root),
                capture_output=True,
                text=True,
                timeout=self._timeout,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            LOGGER.warning("gbrain command failed: %s | %s", " ".join(cmd), exc)
            return []

        if proc.returncode != 0:
            LOGGER.warning(
                "gbrain exited %d: %s | stderr: %s",
                proc.returncode, " ".join(cmd), proc.stderr[:500],
            )
            return []

        stdout = proc.stdout.strip()
        if not stdout:
            return []

        # Try JSON parse
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            # Fallback: plain text lines
            return [{"text": line.strip()} for line in stdout.splitlines() if line.strip()]

        # Normalize list vs dict
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            # Many gbrain commands wrap results in a key
            for key in ("results", "hits", "data", "items", "pages"):
                val = parsed.get(key)
                if isinstance(val, list):
                    return val
            return [parsed]
        return []


def format_entity_context(entities: List[EntityRef], facts: List[FactRow]) -> str:
    """将实体+事实格式化为结构化上下文文本（用于 LLM 注入）。"""
    lines = ["## SAG Multi-Hop Retrieved Context", ""]
    for entity in entities:
        lines.append(f"### Entity: {entity.name} (slug={entity.slug}, domain={entity.domain or 'unknown'})")
        entity_facts = [f for f in facts if f.entity_slug == (entity.slug or entity.name)]
        for fact in entity_facts[:10]:
            lines.append(f"- [{fact.kind}] {fact.fact[:300]} (hop={fact.hop}, src={fact.source_title})")
        lines.append("")
    return "\n".join(lines)
```

### 3.6 `prompts.py` — LLM Prompt 模板

```python
ENTITY_EXTRACT_PROMPT = """你是一个实体提取助手。从以下查询中提取关键实体名称（人名、公司名、概念名等），
用于在知识库中进行多跳检索。

输出格式（严格 JSON，无额外说明）：
```json
{{
  "entities": [
    {{"name": "实体名", "slug": null, "domain": null}},
    ...
  ]
}}
```

如果实体已有已知 slug（知识库页面标识符），可填写 slug；否则留 null。
domain 可选（如 "finance", "ai", "reading"）。

查询：
{query}
"""
```

### 3.7 `interface.py` — 数据类定义

```python
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class EntityRef:
    """单个实体引用。"""
    name: str
    slug: Optional[str] = None
    domain: Optional[str] = None
    confidence: float = 1.0  # 0.0-1.0


@dataclass
class FactRow:
    """单个事实行（对应 gbrain facts 表中的一行）。"""
    entity_slug: str
    entity_name: str
    fact: str
    source_slug: str
    source_title: str
    kind: str = "fact"           # fact | event | page_excerpt | hop_page
    hop: int = 0                 # 检索所在跳数
    score: Optional[float] = None
    claim_metric: Optional[str] = None
    claim_value: Optional[float] = None
    claim_unit: Optional[str] = None
    claim_period: Optional[str] = None
    role: Optional[str] = None  # 事件参与角色
    valid_from: Optional[str] = None

    @classmethod
    def from_gbrain(cls, raw: Dict[str, Any], entity_slug: str, hop: int = 0) -> "FactRow":
        return cls(
            entity_slug=entity_slug,
            entity_name=str(raw.get("entity_name") or raw.get("title") or entity_slug),
            fact=str(raw.get("fact") or raw.get("content") or raw.get("excerpt") or ""),
            source_slug=str(raw.get("slug") or raw.get("source") or ""),
            source_title=str(raw.get("title") or raw.get("source") or ""),
            kind=str(raw.get("kind") or "fact"),
            hop=hop,
            score=raw.get("score") or raw.get("final_score"),
            claim_metric=raw.get("claim_metric"),
            claim_value=raw.get("claim_value"),
            claim_unit=raw.get("claim_unit"),
            claim_period=raw.get("claim_period"),
            role=raw.get("role"),
            valid_from=raw.get("valid_from") or raw.get("created_at"),
        )


@dataclass
class StageResult:
    """单个阶段的中间结果。"""
    entities: List[EntityRef]
    facts: List[FactRow]
    entity_map: Dict[str, EntityRef]
    hop_facts_map: Dict[int, List[FactRow]]
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SagMeta:
    """SAG 多跳检索元信息。"""
    fired: bool = True
    entities_extracted: int = 0
    entities_resolved: int = 0
    stage1_facts: int = 0
    stage2_facts: int = 0
    errored: bool = False
    error: str = ""
    duration_ms: int = 0


@dataclass
class SagResult:
    """最终输出结果。"""
    ok: bool
    hops: int
    entities: List[EntityRef]
    facts: List[FactRow]
    pages: List[Dict[str, Any]]
    meta: SagMeta

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "hops": self.hops,
            "entities": [
                {"name": e.name, "slug": e.slug, "domain": e.domain}
                for e in self.entities
            ],
            "facts": [
                {
                    "entity_slug": f.entity_slug,
                    "entity_name": f.entity_name,
                    "fact": f.fact,
                    "kind": f.kind,
                    "hop": f.hop,
                    "source_slug": f.source_slug,
                    "source_title": f.source_title,
                    "claim_metric": f.claim_metric,
                    "claim_value": f.claim_value,
                    "claim_unit": f.claim_unit,
                }
                for f in self.facts
            ],
            "pages": self.pages,
            "meta": {
                "fired": self.meta.fired,
                "entities_extracted": self.meta.entities_extracted,
                "entities_resolved": self.meta.entities_resolved,
                "stage1_facts": self.meta.stage1_facts,
                "stage2_facts": self.meta.stage2_facts,
                "errored": self.meta.errored,
                "error": self.meta.error,
                "duration_ms": self.meta.duration_ms,
            },
        }
```

### 3.8 `cli.py` — CLI 入口

```python
#!/usr/bin/env python3
"""SAG 多跳检索 CLI 入口 — 可被 cron/agent shell 调用。"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import build_sag_arm, SagOpts


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="SAG multi-hop retrieval (Rainevo sub-module)",
    )
    parser.add_argument("query", type=str, help="Search query")
    parser.add_argument("--depth", type=int, default=2, help="Max hop depth (default: 2)")
    parser.add_argument("--max-entities", type=int, default=5, help="Max entities per stage")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    parser.add_argument("--timeout", type=int, default=30, help="Per-call timeout (seconds)")
    parser.add_argument("--verbose", action="store_true", help="Debug logging")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    if args.verbose:
        import logging
        logging.basicConfig(level=logging.INFO)

    opts = SagOpts(
        max_depth=args.depth,
        max_entities=args.max_entities,
        timeout_per_call=args.timeout,
        verbose=args.verbose,
    )

    # 同步调用（内部异步转为同步）
    import asyncio
    result = asyncio.run(build_sag_arm(args.query, opts=opts))

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"ok: {result.ok}")
        print(f"hops: {result.hops}")
        print(f"entities: {len(result.entities)} — {', '.join(e.name for e in result.entities)}")
        print(f"facts: {len(result.facts)}")
        print(f"pages: {len(result.pages)}")
        print(f"duration: {result.meta.duration_ms}ms")
        if result.meta.error:
            print(f"error: {result.meta.error}", file=sys.stderr)

    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

---

## 4. 接口定义

### 4.1 Python API（可被其它模块 import 调用）

```python
from skills.rainevo.sag_retrieval import build_sag_arm, SagOpts, SagResult

# 最简调用
result = await build_sag_arm("A 公司投资的 B 公司的最新 MRR")

# 自定义参数
opts = SagOpts(max_depth=2, max_entities=10, enable_rrf=True)
result = await build_sag_arm("英伟达供应链中的 AI 芯片公司", opts=opts)

# 使用已有 gbrain client（复用连接配置）
from skills.rainevo.sag_retrieval.gbrain_bridge import GbrainClient
client = GbrainClient(timeout=60)
result = await build_sag_arm("OpenAI 投资了哪些初创公司", gbrain=client)

# 结构化输出
data = result.to_dict()
print(data["facts"])    # List[Dict]
print(data["entities"]) # List[Dict]
print(data["pages"])    # List[Dict]
```

### 4.2 CLI 入口（可被 cron/agent shell 调用）

```bash
# 基本查询
python -m skills.rainevo.sag_retrieval.cli "英伟达的投资组合" --json

# 指定深度
python -m skills.rainevo.sag_retrieval.cli "某基金的最新持仓变动" --depth 3 --json

# 简要输出（用于 cron 日志）
python -m skills.rainevo.sag_retrieval.cli "热点股票关联" --depth 2

# cron 示例（每天早 8 点执行）
0 8 * * * cd ~/.hermes && python -m skills.rainevo.sag_retrieval.cli \
  "当日热点个股关联检索" --depth 2 --json \
  > /tmp/sag_morning_report.json 2>&1
```

---

## 5. 与现有模块的关系

| 模块 | 依赖方向 | 说明 |
|---|---|---|
| `core.llm_config` | sag_retrieval → core | 通过 `call_llm()` 调用 LLM 进行实体提取 |
| `wiki_manager._shared` | sag_retrieval（可选） | 可复用 `slugify()`, `now_iso()` 等工具函数 |
| `agent_ops` | 无直接关系 | sag_retrieval 只暴露 Python + CLI，不经过 agent_ops |
| `scripts.active_recall` | 模式参考 | 两个模块都是 gbrain CLI 封装，但 sag_retrieval 是专精多跳的独立模块 |
| `scripts.engine` | sag_retrieval → engine | 通过 `engine_bin()` 获取 gbrain 二进制路径 |

### 5.1 如何被其它模块调用

**场景 A：wiki_manager/compiler.py 在编译时做关联检索**
```python
from skills.rainevo.sag_retrieval import build_sag_arm

async def enrich_with_sag(title: str, slug: str) -> dict:
    result = await build_sag_arm(title)
    return result.to_dict()
```

**场景 B：scripts/active_recall.py 增强召回**
```python
from skills.rainevo.sag_retrieval import build_sag_arm, SagOpts

async def enhanced_recall(task: str) -> dict:
    sag = await build_sag_arm(task, opts=SagOpts(max_depth=2))
    return {
        "gbrain_hits": regular_recall(task),
        "sag_multi_hop": sag.to_dict(),
    }
```

**场景 C：cronjob 定时执行**
```python
# cron/sag_daily_report.py
from skills.rainevo.sag_retrieval.cli import main
import sys
sys.exit(main(["--depth", "2", "--json", "当日热点实体关联"]))
```

### 5.2 `__init__.py` 注册

在 `~/.hermes/skills/rainevo/__init__.py` 中注册 sag_retrieval（可选）：

```python
# rainevo package marker — 保持简洁，不做 import
```

调用方直接 `from skills.rainevo.sag_retrieval import ...` 即可，
不需要在包级别 re-export。遵循 Rainevo 现有惯例（每个子模块独立可导入）。

---

## 6. Fallback 策略

| 场景 | 行为 | 日志级别 |
|---|---|---|
| **LLM 实体提取失败** | `_extract_entities` 返回空列表 → Stage 1 返回空结果，Stage 2 不执行。meta.errored=false，由调用方判断。 | WARNING |
| **LLM 返回非 JSON** | 尝试从 markdown code block 中提取 JSON；失败则返回空列表 | WARNING |
| **实体解析失败（0 resolved）** | 返回空 SagResult（ok=true, hops=0）。不报错。 | INFO |
| **gbrain search 返回空** | 该实体跳过，继续处理其他实体 | DEBUG |
| **gbrain get 返回空** | 跳过该实体的 facts 获取 | DEBUG |
| **gbrain facts/list 超时** | 捕获 `subprocess.TimeoutExpired`，返回空 facts 列表 | WARNING |
| **gbrain 命令失败（非 0 返回码）** | 记录 stderr，返回空列表 | WARNING |
| **Stage 2 无新实体** | 立即终止循环，不继续空 hop | INFO |
| **全局超时** | 顶层 `build_sag_arm` 捕获 Exception，返回 `ok=False, errored=True` 的 SagResult | ERROR |
| **LLM retry 耗尽** | 走 call_llm 内置 retry（指数退避），3 次后返回失败 | WARNING |

**关键原则**：所有 gbrain CLI 调用和 LLM 调用都包裹在异常安全的 try/except 中，
单点失败不影响整体流程。最终结果永远包含 `meta` 字段，其中的 `errored`, `error`, `duration_ms` 可供调用方判断可信度。

---

## 7. 工作量估算

| 阶段 | 模块 | 工时 | 产出 |
|---|---|---|---|
| **Phase 1 — 基础骨架** (1-2d) | 目录建立、`__init__.py`、`interface.py`、声明式 dataclass | 0.5d | 接口契约 |
| | `gbrain_bridge.py` 封装（5 个 CLI 方法 + JSON 解析 + 错误处理） | 1d | 可使用的 gbrain 客户端 |
| | `prompts.py` + `stage1_extract.py`（LLM 提取 + 实体解析 + facts 获取） | 1d | Stage 1 可运行 |
| **Phase 2 — 多跳扩展** (1-2d) | `stage2_traverse.py`（实体提取 + search/get/facts 循环） | 1.5d | Stage 2 可运行 |
| | hop 边界控制 + visited 去重 + 最大实体数限制 | 0.5d | 安全防护 |
| **Phase 3 — 融合** (0.5d) | `stage3_fusion.py`（去重 + RRF + 排序 + 页面清单） | 0.5d | Stage 3 可运行 |
| **Phase 4 — 入口** (0.5d) | `cli.py`（argparse + JSON 输出 + 同步封装） | 0.5d | CLI 可调用 |
| **Phase 5 — 测试** (1-2d) | 单元测试（mock gbrain CLI）：test_stage1, test_stage2, test_stage3 | 1d | 覆盖率 > 80% |
| | 集成测试（真实 gbrain）：多跳深度、去重、RRF 验证 | 1d | 端到端验证 |
| **Phase 6 — 文档 + 集成** (0.5d) | `__init__.py` 注册、README/docstring、cron 集成示例 | 0.5d | 交付文档 |

**总计：~5-8 人天**，分 6 个 Phase 可独立交付。

### 与 gbrain 原生方案的工作量对比

| 方案 | 估算 | 优势 | 劣势 |
|---|---|---|---|
| gbrain 原生（TypeScript，改核心） | ~11-15 人天 | 深度集成，不需要外部 LLM 调用 | 需改核心代码、加表、灰度上线 |
| **Rainevo 子模块（Python，纯 CLI 封装）** | **~5-8 人天** | **不改 gbrain 源码，纯 Python，快速交付** | 性能略差（CLI 调用开销），无 SQL JOIN 真正语义 |

如果未来需要更高性能（毫秒级 SQL JOIN），可考虑将 `gbrain_bridge.py`
替换为 MCP 工具调用（通过 `mcp_rainevo_*` 通道），但不影响上层 API 签名。

---

## 附录：与 gbrain 原生 SAG 方案的差异

| 维度 | gbrain 原生方案（TypeScript） | Rainevo 子模块方案（Python） |
|---|---|---|
| 核心能力 | SQL JOIN `event_entity_links` 表 + CTE 递归查询 | 用 gbrain CLI `search/get/facts/list` 模拟多跳 |
| 新增数据库表 | `event_entity_links` | 无 |
| LLM 实体提取 | Haiku，~200 tokens，~$0.0001/call | call_llm（默认 GLM-4.7 / DeepSeek v4 Flash） |
| 多跳实现 | SQL WITH 递归 + LIMIT/DISTINCT | Python loop: extract → search → get → facts |
| Stage 2 精度 | 精确 SQL JOIN（通过 entity_slug 匹配） | 文本实体名提取（正则匹配关联词） |
| 去重 | SQL DISTINCT | Python set dedup + RRF |
| 排序 | cross-encoder rerank | RRF + score/time 排序 |
| 性能 | ~500ms - 2s（SQL JOIN 快） | ~3-15s（CLI 多进程调用慢） |
| 改核心 | 需要改 `SearchMode`, `ModeBundle`, `hybridSearch` | 无，纯 Python 模块 |
| 数据依赖 | `event_entity_links` 表数据 | 直接利用 gbrain 已有 facts/search 数据 |
