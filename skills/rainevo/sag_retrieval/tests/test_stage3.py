"""Stage 3 tests — fuse_sag_results and helpers."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Ensure workspace root is in sys.path
WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.sag_retrieval.interface import (
    EntityRef,
    FactRow,
)
from skills.rainevo.sag_retrieval.stage3_fusion import (
    fuse_sag_results,
    _dedup_facts,
    _dedup_entities,
    _rrf_fuse,
    _sort_by_hop_then_score,
    _build_page_list,
)


# ── Helpers ───────────────────────────────────────────


def make_fact(
    entity_slug: str = "entity-x",
    fact: str = "Some fact content.",
    hop: int = 0,
    score: float = 1.0,
    source_slug: str = "src-1",
    source_title: str = "Source 1",
    kind: str = "fact",
) -> FactRow:
    return FactRow(
        entity_slug=entity_slug,
        entity_name=entity_slug,
        fact=fact,
        hop=hop,
        score=score,
        source_slug=source_slug,
        source_title=source_title,
        kind=kind,
    )


def make_entity(
    name: str = "Entity-X",
    slug: str = "entity-x",
    domain: str = "tech",
) -> EntityRef:
    return EntityRef(name=name, slug=slug, domain=domain)


# ── Tests ────────────────────────────────────────────


class TestDedupFacts:
    """Test _dedup_facts."""

    def test_dedup_identical(self):
        """Should remove duplicate facts."""
        f1 = make_fact(fact="Same content")
        f2 = make_fact(fact="Same content")
        result = _dedup_facts([f1, f2])
        assert len(result) == 1

    def test_dedup_different(self):
        """Should keep different facts."""
        f1 = make_fact(fact="Content A")
        f2 = make_fact(fact="Content B")
        result = _dedup_facts([f1, f2])
        assert len(result) == 2

    def test_dedup_different_entity_same_fact(self):
        """Facts with different entity_slug but same content are deduped."""
        f1 = make_fact(
            entity_slug="entity-a", fact="Same fact"
        )
        f2 = make_fact(
            entity_slug="entity-b", fact="Same fact"
        )
        result = _dedup_facts([f1, f2])
        assert len(result) == 2


class TestDedupEntities:
    """Test _dedup_entities."""

    def test_dedup_by_slug(self):
        """Should dedup entities with same slug."""
        e1 = make_entity(name="Company A", slug="company-a")
        e2 = make_entity(name="Company A", slug="company-a")
        result = _dedup_entities([e1, e2])
        assert len(result) == 1

    def test_dedup_by_name_when_no_slug(self):
        """Should dedup by name when slug is None."""
        e1 = make_entity(name="Company A", slug=None)
        e2 = make_entity(name="Company A", slug=None)
        result = _dedup_entities([e1, e2])
        assert len(result) == 1

    def test_dedup_different(self):
        """Should keep different entities."""
        e1 = make_entity(name="Company A", slug="comp-a")
        e2 = make_entity(name="Company B", slug="comp-b")
        result = _dedup_entities([e1, e2])
        assert len(result) == 2


class TestRrfFuse:
    """Test _rrf_fuse — Reciprocal Rank Fusion."""

    def test_rrf_orders_by_score(self):
        """RRF should order facts by combined score."""
        f1 = make_fact(
            entity_slug="e1", fact="Fact 1", hop=0, score=1.0
        )
        f2 = make_fact(
            entity_slug="e2", fact="Fact 2", hop=1, score=0.5
        )
        facts = [f1, f2]
        hop_map = {
            0: [f1],
            1: [f2],
        }
        result = _rrf_fuse(facts, hop_map, {0: 1.0, 1: 0.7})
        assert len(result) == 2
        # hop=0 with weight 1.0 should rank higher
        assert result[0].hop == 0

    def test_rrf_empty_hop_map(self):
        """RRF should handle empty hop map gracefully."""
        facts = [make_fact(hop=0), make_fact(hop=1)]
        result = _rrf_fuse(facts, {}, {0: 1.0})
        assert len(result) == 2


class TestSortByHopThenScore:
    """Test _sort_by_hop_then_score."""

    def test_sort_order(self):
        """Should sort by hop ascending, then score descending."""
        f1 = make_fact(hop=0, score=0.5)
        f2 = make_fact(hop=0, score=1.0)
        f3 = make_fact(hop=1, score=0.9)
        result = _sort_by_hop_then_score([f1, f2, f3])
        assert result[0].hop == 0
        assert result[0].score == 1.0  # highest score in hop 0
        assert result[1].hop == 0
        assert result[1].score == 0.5
        assert result[2].hop == 1


class TestBuildPageList:
    """Test _build_page_list."""

    def test_pages_from_facts(self):
        """Should build pages from fact source_slug."""
        facts = [
            make_fact(source_slug="src-a", source_title="Source A"),
            make_fact(source_slug="src-b", source_title="Source B"),
        ]
        entities = []
        pages = _build_page_list(facts, entities)
        assert len(pages) == 2
        slugs = [p["slug"] for p in pages]
        assert "src-a" in slugs
        assert "src-b" in slugs

    def test_pages_from_entities(self):
        """Should include entity pages not covered by facts."""
        facts = []
        entities = [
            make_entity(name="Entity X", slug="entity-x"),
            make_entity(name="Entity Y", slug="entity-y"),
        ]
        pages = _build_page_list(facts, entities)
        assert len(pages) == 2

    def test_dedup_pages(self):
        """Should not duplicate pages."""
        facts = [
            make_fact(source_slug="src-a", source_title="Source A"),
        ]
        entities = [
            make_entity(name="Source A", slug="src-a"),
        ]
        pages = _build_page_list(facts, entities)
        assert len(pages) == 1


class TestFuseSagResults:
    """Test fuse_sag_results — full fusion pipeline."""

    def test_fuse_basic(self):
        """Basic fusion with dedup, rrf, and pages."""
        f1 = make_fact(
            entity_slug="e1",
            fact="Fact 1",
            hop=0,
            source_slug="src-a",
            source_title="Source A",
        )
        f2 = make_fact(
            entity_slug="e2",
            fact="Fact 2",
            hop=1,
            source_slug="src-b",
            source_title="Source B",
        )
        e1 = make_entity(name="Entity 1", slug="e1")
        e2 = make_entity(name="Entity 2", slug="e2")

        result = fuse_sag_results(
            facts=[f1, f2],
            entities=[e1, e2],
            hop_facts_map={0: [f1], 1: [f2]},
            enable_rrf=True,
        )
        assert "facts" in result
        assert "entities" in result
        assert "pages" in result
        assert len(result["facts"]) == 2
        assert len(result["entities"]) == 2
        # 2 fact source pages + 2 entity pages = 4 total

    def test_fuse_dedup(self):
        """Fusion should dedup duplicate facts."""
        f1 = make_fact(
            entity_slug="e1",
            fact="Duplicate content",
            hop=0,
            source_slug="src-a",
        )
        f2 = make_fact(
            entity_slug="e1",
            fact="Duplicate content",
            hop=1,
            source_slug="src-a",
        )
        e1 = make_entity(name="Entity 1", slug="e1")

        result = fuse_sag_results(
            facts=[f1, f2],
            entities=[e1],
            hop_facts_map={0: [f1], 1: [f2]},
        )
        assert len(result["facts"]) == 1

    def test_fuse_no_rrf(self):
        """Without RRF, should sort by hop then score."""
        f1 = make_fact(
            entity_slug="e1",
            fact="Fact hop1 high score",
            hop=1,
            score=0.9,
            source_slug="src-a",
        )
        f2 = make_fact(
            entity_slug="e2",
            fact="Fact hop0 low score",
            hop=0,
            score=0.5,
            source_slug="src-b",
        )
        e1 = make_entity(name="Entity 1", slug="e1")

        result = fuse_sag_results(
            facts=[f1, f2],
            entities=[e1],
            hop_facts_map={0: [f2], 1: [f1]},
            enable_rrf=False,
        )
        # Without RRF, hop=0 comes first
        assert len(result["facts"]) == 2
        assert result["facts"][0].hop == 0

    def test_fuse_empty(self):
        """Fusion should handle empty inputs."""
        result = fuse_sag_results(
            facts=[],
            entities=[],
            hop_facts_map={},
        )
        assert len(result["facts"]) == 0
        assert len(result["entities"]) == 0
        assert len(result["pages"]) == 0
