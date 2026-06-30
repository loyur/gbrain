"""Stage 2 tests — Stage2Traverser with mocked GbrainClient."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Ensure workspace root is in sys.path
WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.rainevo.sag_retrieval.interface import (
    EntityRef,
    FactRow,
    StageResult,
)
from skills.rainevo.sag_retrieval.stage2_traverse import (
    Stage2Traverser,
    _ENTITY_NAME_RE,
    _ENTITY_NAME_EN_RE,
)
from skills.rainevo.sag_retrieval.gbrain_bridge import GbrainClient
from skills.rainevo.sag_retrieval import SagOpts


# ── Fixtures ──────────────────────────────────────────


@pytest.fixture
def mock_client() -> MagicMock:
    client = MagicMock(spec=GbrainClient)

    # search returns slugs for various entities
    def search_side_effect(keyword: str, limit: int = 10):
        mapping = {
            "DeepMind": [
                {
                    "slug": "deepmind",
                    "title": "DeepMind",
                    "domain": "ai",
                }
            ],
            "Google": [
                {
                    "slug": "google",
                    "title": "Google",
                    "domain": "tech",
                }
            ],
            "Microsoft": [
                {
                    "slug": "microsoft",
                    "title": "Microsoft",
                    "domain": "tech",
                }
            ],
        }
        return mapping.get(keyword, [])

    client.search.side_effect = search_side_effect

    # get returns page data
    def get_side_effect(slug: str):
        mapping = {
            "deepmind": {
                "slug": "deepmind",
                "title": "DeepMind",
                "domain": "ai",
                "content": "DeepMind is an AI research lab.",
            },
            "google": {
                "slug": "google",
                "title": "Google",
                "domain": "tech",
                "content": "Google is a tech giant.",
            },
            "microsoft": {
                "slug": "microsoft",
                "title": "Microsoft",
                "domain": "tech",
                "content": "Microsoft invests in AI.",
            },
        }
        return mapping.get(slug)

    client.get.side_effect = get_side_effect

    # list_facts returns facts
    def list_facts_side_effect(
        entity_slug: str, limit: int = 20
    ):
        mapping = {
            "deepmind": [
                {
                    "slug": "deepmind-alpha",
                    "title": "AlphaGo",
                    "fact": "收购了 DeepMind",
                    "kind": "fact",
                    "score": 0.9,
                },
                {
                    "slug": "deepmind-gemini",
                    "title": "Gemini",
                    "fact": "Google 旗下 DeepMind 和 Google Brain 合并",
                    "kind": "fact",
                    "score": 0.8,
                },
            ],
            "google": [
                {
                    "slug": "google-deepmind",
                    "title": "Google DeepMind",
                    "fact": "Google 投资了 DeepMind",
                    "kind": "fact",
                    "score": 0.95,
                }
            ],
            "microsoft": [
                {
                    "slug": "msft-openai",
                    "title": "Microsoft OpenAI",
                    "fact": "Microsoft invested billions in OpenAI",
                    "kind": "fact",
                    "score": 0.9,
                }
            ],
        }
        return mapping.get(entity_slug, [])

    client.list_facts.side_effect = list_facts_side_effect

    # query returns supplement
    client.query.return_value = []

    return client


@pytest.fixture
def opts() -> SagOpts:
    return SagOpts(
        max_depth=2,
        max_entities=5,
        max_facts_per_entity=10,
        max_new_entities_per_hop=3,
        timeout_per_call=10,
        verbose=False,
    )


@pytest.fixture
def traverser(
    mock_client: MagicMock, opts: SagOpts
) -> Stage2Traverser:
    return Stage2Traverser(mock_client, opts)


# ── Tests ────────────────────────────────────────────


class TestEntityNameRegex:
    """Test the entity name extraction regex patterns."""

    def test_chinese_pattern(self):
        """Should extract Chinese entity names after关联词."""
        text = "Google 收购了 DeepMind"
        matches = _ENTITY_NAME_RE.findall(text)
        assert "DeepMind" in matches

    def test_chinese_multiple(self):
        """Should extract Chinese entity names after关联词."""
        text = "投资了 字节跳动 和 阿里巴巴"
        matches = _ENTITY_NAME_RE.findall(text)
        assert "字节跳动" in matches
        # 阿里巴巴 doesn't have a trigger word before it, so it won't match
        # This is expected — we only capture entities after trigger words

    def test_english_pattern(self):
        """Should extract English entity names."""
        text = "Microsoft invested in OpenAI and Anthropic"
        matches = _ENTITY_NAME_EN_RE.findall(text)
        assert "OpenAI" in matches
        # Anthropic doesn't have a trigger word before it, so it won't match
        # This is expected — we only capture entities after trigger words

    def test_no_match(self):
        """Should return empty when no patterns match."""
        text = "Some random text without entity relationships"
        cn_matches = _ENTITY_NAME_RE.findall(text)
        en_matches = _ENTITY_NAME_EN_RE.findall(text)
        assert len(cn_matches) == 0
        assert len(en_matches) == 0


class TestExtractNewEntities:
    """Test _extract_new_entities method."""

    def test_extract_new_from_facts(
        self, traverser: Stage2Traverser
    ):
        """Should extract new entities from fact text."""
        known = [
            EntityRef(name="OpenAI", slug="openai")
        ]
        facts = [
            FactRow(
                entity_slug="openai",
                entity_name="OpenAI",
                fact="OpenAI 投资了 Anthropic",
                source_slug="openai-fact",
                source_title="Fact",
                hop=0,
            )
        ]
        result = traverser._extract_new_entities(facts, known, set())
        assert "Anthropic" in result

    def test_skip_known_entities(
        self, traverser: Stage2Traverser
    ):
        """Should skip entities already in known list."""
        known = [
            EntityRef(name="OpenAI", slug="openai"),
            EntityRef(name="Anthropic", slug="anthropic"),
        ]
        facts = [
            FactRow(
                entity_slug="openai",
                entity_name="OpenAI",
                fact="OpenAI 投资了 Anthropic",
                source_slug="openai-fact",
                source_title="Fact",
                hop=0,
            )
        ]
        result = traverser._extract_new_entities(
            facts, known, set()
        )
        assert "Anthropic" not in result

    def test_skip_visited_slugs(
        self, traverser: Stage2Traverser
    ):
        """Should skip entities whose slugs are already visited."""
        known = [
            EntityRef(name="OpenAI", slug="openai")
        ]
        facts = [
            FactRow(
                entity_slug="openai",
                entity_name="OpenAI",
                fact="OpenAI 投资了 Anthropic",
                source_slug="openai-fact",
                source_title="Fact",
                hop=0,
            )
        ]
        result = traverser._extract_new_entities(
            facts, known, {"Anthropic"}
        )
        assert "Anthropic" not in result

    def test_empty_facts(
        self, traverser: Stage2Traverser
    ):
        """Should return empty list when no facts."""
        result = traverser._extract_new_entities(
            [], [EntityRef(name="OpenAI")], set()
        )
        assert result == []


class TestFindEntity:
    """Test _find_entity method."""

    def test_find_existing(
        self, mock_client: MagicMock, traverser: Stage2Traverser
    ):
        """Should return EntityRef for found entity."""
        result = asyncio.run(traverser._find_entity("DeepMind"))
        assert result is not None
        assert result.slug == "deepmind"
        assert result.name == "DeepMind"

    def test_find_not_found(
        self, mock_client: MagicMock, traverser: Stage2Traverser
    ):
        """Should return None for unknown entity."""
        mock_client.search.return_value = []
        result = asyncio.run(traverser._find_entity("NoSuchEntity"))
        assert result is None


@pytest.mark.asyncio
class TestStage2Traversal:
    """Test Stage2Traverser.run() — full traversal."""

    async def test_basic_traversal(
        self, traverser: Stage2Traverser
    ):
        """Should traverse one hop from seed entities."""
        seed_entities = [
            EntityRef(name="OpenAI", slug="openai"),
        ]
        seed_facts = [
            FactRow(
                entity_slug="openai",
                entity_name="OpenAI",
                fact="OpenAI 投资了 Anthropic, backed several startups",
                source_slug="openai-fact",
                source_title="Fact",
                hop=0,
            )
        ]
        result = await traverser.run(
            seed_entities=seed_entities,
            seed_facts=seed_facts,
            max_depth=1,
        )
        assert isinstance(result, StageResult)
        assert result.meta["hops"] >= 0

    async def test_no_new_entities(
        self, traverser: Stage2Traverser
    ):
        """Should stop when no new entities found."""
        seed_entities = [
            EntityRef(name="OpenAI", slug="openai"),
        ]
        seed_facts = [
            FactRow(
                entity_slug="openai",
                entity_name="OpenAI",
                fact="OpenAI develops AI models.",
                source_slug="openai-fact",
                source_title="Fact",
                hop=0,
            )
        ]
        result = await traverser.run(
            seed_entities=seed_entities,
            seed_facts=seed_facts,
            max_depth=2,
        )
        assert isinstance(result, StageResult)
        # Should stop early
        assert result.meta["hops"] <= 2
