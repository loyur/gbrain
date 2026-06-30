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
    kind: str = "fact"
    hop: int = 0
    score: Optional[float] = None
    claim_metric: Optional[str] = None
    claim_value: Optional[float] = None
    claim_unit: Optional[str] = None
    claim_period: Optional[str] = None
    role: Optional[str] = None
    valid_from: Optional[str] = None

    @classmethod
    def from_gbrain(
        cls, raw: Dict[str, Any], entity_slug: str, hop: int = 0
    ) -> "FactRow":
        return cls(
            entity_slug=entity_slug,
            entity_name=str(
                raw.get("entity_name") or raw.get("title") or entity_slug
            ),
            fact=str(
                raw.get("fact") or raw.get("content") or raw.get("excerpt") or ""
            ),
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
