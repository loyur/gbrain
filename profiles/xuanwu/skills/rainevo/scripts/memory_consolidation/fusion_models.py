#!/Users/loyuruan/.hermes/workspace/.venv/bin/python
"""
Fusion Models - Core data structures for gbrain-backed memory.
路径: /Users/loyuruan/.hermes/workspace/skills/rainevo/scripts/memory_consolidation/fusion_models.py
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any, Optional


@dataclass
class MemoryUnit:
    """Unified memory unit for gbrain-backed memory."""

    text: str = ""
    source_memory_id: str = ""
    source_file: str = ""
    source_type: str = ""
    created_at: str = ""
    user_id: str = "shared"
    metadata: dict = field(default_factory=dict)
    entity_hints: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FusionQuery:
    """A parsed user query ready for fusion recall."""

    entities: list = field(default_factory=list)
    constraints: dict = field(default_factory=dict)
    intent: str = "hybrid"
    time_range: Optional[str] = None
    limit: int = 5

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EntityContext:
    """Structured entity-like context for a memory hit."""

    entity_id: str = ""
    entity_type: str = ""
    name: str = ""
    properties: dict = field(default_factory=dict)
    relation_reason: str = ""


RAW_SOURCE_TYPES = {
    "daily_memory",
    "doc_chunk",
    "manual",
    "event",
}
SUMMARY_SOURCE_TYPES = {
    "weekly_distill",
    "memory_md",
    "weekly",
}

SUMMARY_LEVEL_MAP: Dict[str, str] = {
    "weekly_distill": "weekly",
    "memory_md": "memory_md",
    "weekly": "weekly",
}


def classify_hit(
    source_type: str, metadata: dict
) -> tuple[str, Optional[str], str, bool]:
    """
    Classify a memory hit by provenance tier.

    Returns
    -------
    hit_type : str
        'raw' | 'summary'
    summary_level : str | None
        None | 'leaf' | 'condensed' | 'root' | 'weekly' | 'memory_md'
    summary_id : str | None
        The source_memory_id for summary nodes; None for raw.
    drilldown_ready : bool
        True when hit_type == 'summary' (can expand downward in DAG).
    """
    level = SUMMARY_LEVEL_MAP.get(source_type)
    if level is not None:
        hit_type = "summary"
        summary_id = metadata.get("source_memory_id") or metadata.get("memory_id") or ""
        drilldown_ready = True
        return hit_type, level, summary_id, drilldown_ready

    meta_level = metadata.get("summary_level")
    if meta_level in frozenset({"root", "condensed", "leaf"}):
        hit_type = "summary"
        summary_id = metadata.get("source_memory_id") or metadata.get("memory_id") or ""
        drilldown_ready = True
        return hit_type, meta_level, summary_id, drilldown_ready

    hit_type = "raw"
    return hit_type, None, None, False


@dataclass
class FusionHit:
    """A single recalled memory with fusion enrichment."""

    memory_id: str = ""
    text: str = ""
    semantic_score: float = 0.0
    source_memory_id: str = ""
    source_file: str = ""
    created_at: str = ""
    source_type: str = ""
    metadata: dict = field(default_factory=dict)
    related_entities: list = field(default_factory=list)
    graph_match_score: float = 0.0
    recency_score: float = 0.0
    explicit_score: float = 0.0
    final_score: float = 0.0
    hit_type: str = "raw"
    summary_level: Optional[str] = None
    summary_id: Optional[str] = None
    drilldown_ready: bool = False
    # Step 3: verbatim evidence — original unmodified source text
    verbatim_text: str = ""
    # Step 5: multi-agent diary — source agent that created this memory
    agent_id: str = ""

    def compute_final_score(
        self,
        w_semantic: float = 0.4,
        w_graph: float = 0.3,
        w_recency: float = 0.2,
        w_explicit: float = 0.1,
    ) -> float:
        self.final_score = (
            w_semantic * self.semantic_score
            + w_graph * self.graph_match_score
            + w_recency * self.recency_score
            + w_explicit * self.explicit_score
        )
        return self.final_score

    def to_dict(self) -> dict:
        return {
            "memory_id": self.memory_id,
            "text": self.text,
            "semantic_score": self.semantic_score,
            "source_memory_id": self.source_memory_id,
            "source_file": self.source_file,
            "created_at": self.created_at,
            "source_type": self.source_type,
            "metadata": self.metadata,
            "related_entities": [
                {
                    "entity_id": e.entity_id,
                    "entity_type": e.entity_type,
                    "name": e.name,
                    "properties": e.properties,
                    "relation_reason": e.relation_reason,
                }
                for e in self.related_entities
            ],
            "graph_match_score": self.graph_match_score,
            "recency_score": self.recency_score,
            "explicit_score": self.explicit_score,
            "final_score": self.final_score,
            "hit_type": self.hit_type,
            "summary_level": self.summary_level,
            "summary_id": self.summary_id,
            "drilldown_ready": self.drilldown_ready,
            # Step 3: verbatim evidence
            "verbatim_text": self.verbatim_text,
            # Step 5: multi-agent diary
            "agent_id": self.agent_id,
        }

    @classmethod
    def from_gbrain_hit(cls, hit: dict) -> "FusionHit":
        """Construct a FusionHit from a raw gbrain search result dict."""
        metadata = hit.get("metadata") or {}

        hit_type, summary_level, summary_id, drilldown_ready = classify_hit(
            metadata.get("source_type", "unknown"),
            metadata,
        )

        return cls(
            memory_id=hit.get("id", ""),
            text=hit.get("memory") or hit.get("text", ""),
            semantic_score=hit.get("score") or hit.get("distance") or 0.0,
            source_memory_id=metadata.get("source_memory_id") or metadata.get("memory_id", ""),
            source_file=metadata.get("source_file", ""),
            created_at=metadata.get("source_mtime") or metadata.get("created_at", ""),
            source_type=metadata.get("source_type", "unknown"),
            metadata=metadata,
            hit_type=hit_type,
            summary_level=summary_level,
            summary_id=summary_id,
            drilldown_ready=drilldown_ready,
            # Step 3: verbatim evidence (preserve raw/original text)
            verbatim_text=metadata.get("verbatim_text") or hit.get("verbatim_text") or "",
            # Step 5: multi-agent diary source agent
            agent_id=metadata.get("agent_id") or hit.get("agent_id") or "",
        )


def memory_unit_to_fusion_hit(unit: MemoryUnit, semantic_score: float) -> FusionHit:
    """Convert a MemoryUnit to a FusionHit."""
    hit_type, summary_level, summary_id, drilldown_ready = classify_hit(
        unit.source_type, unit.metadata
    )
    return FusionHit(
        memory_id=unit.source_memory_id,
        text=unit.text,
        semantic_score=semantic_score,
        source_memory_id=unit.source_memory_id,
        source_file=unit.source_file,
        created_at=unit.created_at,
        source_type=unit.source_type,
        metadata=unit.metadata,
        hit_type=hit_type,
        summary_level=summary_level,
        summary_id=summary_id,
        drilldown_ready=drilldown_ready,
    )
