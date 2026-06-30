"""Stage 1 tests — Stage1Extractor with mocked GbrainClient and call_llm."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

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
from skills.rainevo.sag_retrieval.stage1_extract import Stage1Extractor
from skills.rainevo.sag_retrieval.gbrain_bridge import GbrainClient
from skills.rainevo.sag_retrieval import SagOpts


# ── Fixtures ──────────────────────────────────────────


@pytest.fixture
def mock_client() -> MagicMock:
    client = MagicMock(spec=GbrainClient)
    client.search.return_value = [
        {"slug": "openai", "title": "OpenAI", "domain": "ai"}
    ]
    client.get.return_value = {
        "slug": "openai",
        "title": "OpenAI",
        "domain": "ai",
        "content": "OpenAI is an AI research organization.",
    }
    client.list_facts.return_value = [
        {
            "slug": "openai-gpt4",
            "title": "GPT-4",
            "fact": "GPT-4 is a multimodal LLM.",
            "kind": "fact",
            "score": 0.95,
        },
        {
            "slug": "openai-dall-e",
            "title": "DALL-E 3",
            "fact": "DALL-E 3 generates images from text.",
            "kind": "fact",
            "score": 0.85,
        },
    ]
    client.query.return_value = [
        {
            "slug": "openai-investments",
            "title": "OpenAI Investments",
            "excerpt": "OpenAI has invested in several AI startups.",
            "score": 0.7,
        }
    ]
    return client


@pytest.fixture
def opts() -> SagOpts:
    return SagOpts(
        max_entities=5,
        max_facts_per_entity=20,
        timeout_per_call=10,
        verbose=False,
    )


@pytest.fixture
def extractor(mock_client: MagicMock, opts: SagOpts) -> Stage1Extractor:
    return Stage1Extractor(mock_client, opts)


# ── Tests ────────────────────────────────────────────


@pytest.mark.asyncio
class TestEntityExtraction:
    """Test _extract_entities — the LLM extraction step."""

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_extract_valid_json(
        self, mock_call_llm: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should parse valid JSON entities list."""
        mock_call_llm.return_value = {
            "ok": True,
            "content": json.dumps(
                {
                    "entities": [
                        {"name": "OpenAI", "slug": None, "domain": "ai"},
                        {
                            "name": "Anthropic",
                            "slug": "anthropic",
                            "domain": "ai",
                        },
                    ]
                }
            ),
        }
        result = await extractor._extract_entities("AI companies")
        assert len(result) == 2
        assert result[0]["name"] == "OpenAI"
        assert result[1]["slug"] == "anthropic"

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_extract_json_in_code_block(
        self, mock_call_llm: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should extract JSON from markdown code block."""
        mock_call_llm.return_value = {
            "ok": True,
            "content": 'Here are the entities:\n```json\n{"entities": [{"name": "DeepMind", "slug": null, "domain": "ai"}]}\n```',
        }
        result = await extractor._extract_entities("AI companies")
        assert len(result) == 1
        assert result[0]["name"] == "DeepMind"

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_extract_llm_failure(
        self, mock_call_llm: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should return empty list on LLM failure."""
        mock_call_llm.return_value = {"ok": False, "error": "API error"}
        result = await extractor._extract_entities("AI companies")
        assert result == []

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_extract_invalid_json(
        self, mock_call_llm: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should return empty list on invalid JSON."""
        mock_call_llm.return_value = {
            "ok": True,
            "content": "this is not json",
        }
        result = await extractor._extract_entities("AI companies")
        assert result == []

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_extract_empty_entities(
        self, mock_call_llm: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should return empty list if entities field is empty."""
        mock_call_llm.return_value = {
            "ok": True,
            "content": json.dumps({"entities": []}),
        }
        result = await extractor._extract_entities("AI companies")
        assert result == []


class TestEntityResolution:
    """Test _resolve_entity — mapping entity name to slug."""

    def test_resolve_with_slug(
        self, mock_client: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should use slug directly if provided."""
        mock_client.get.return_value = {
            "slug": "anthropic",
            "title": "Anthropic",
            "domain": "ai",
        }
        entity = {"name": "Anthropic", "slug": "anthropic", "domain": "ai"}
        result = asyncio.run(extractor._resolve_entity(entity))
        assert result is not None
        assert result.slug == "anthropic"
        mock_client.get.assert_called_once_with("anthropic")

    def test_resolve_with_search(
        self, mock_client: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should search for slug if not provided."""
        mock_client.search.return_value = [
            {
                "slug": "openai",
                "title": "OpenAI",
                "domain": "ai",
            }
        ]
        entity = {"name": "OpenAI", "slug": None, "domain": None}
        result = asyncio.run(extractor._resolve_entity(entity))
        assert result is not None
        assert result.slug == "openai"
        mock_client.search.assert_called_once_with("OpenAI")

    def test_resolve_not_found(
        self, mock_client: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should return None if entity cannot be resolved."""
        mock_client.search.return_value = []
        entity = {"name": "UnknownCorp", "slug": None, "domain": None}
        result = asyncio.run(extractor._resolve_entity(entity))
        assert result is None


class TestFactFetching:
    """Test _fetch_entity_facts — retrieving facts for an entity."""

    def test_fetch_facts(
        self, mock_client: MagicMock, extractor: Stage1Extractor
    ) -> None:
        """Should fetch facts from gbrain and query for supplement."""
        entity = EntityRef(
            name="OpenAI", slug="openai", domain="ai"
        )
        facts = asyncio.run(extractor._fetch_entity_facts(entity))
        assert len(facts) > 0
        # Should have facts from list_facts
        assert any(f.kind == "fact" for f in facts)
        # Should have supplement from query
        assert any(f.kind == "page_excerpt" for f in facts)
        # All facts should be hop=0
        assert all(f.hop == 0 for f in facts)


@pytest.mark.asyncio
class TestStage1FullRun:
    """Test Stage1Extractor.run() — full pipeline."""

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_full_run(
        self,
        mock_call_llm: MagicMock,
        mock_client: MagicMock,
        extractor: Stage1Extractor,
    ) -> None:
        """Full pipeline: extract → resolve → fetch facts."""
        mock_call_llm.return_value = {
            "ok": True,
            "content": json.dumps(
                {
                    "entities": [
                        {"name": "OpenAI", "slug": None, "domain": "ai"}
                    ]
                }
            ),
        }
        result = await extractor.run("AI companies")
        assert isinstance(result, StageResult)
        assert len(result.entities) >= 1
        assert len(result.facts) > 0
        assert "openai" in result.entity_map
        assert 0 in result.hop_facts_map
        assert result.meta["entities_extracted"] == 1

    @patch(
        "skills.rainevo.sag_retrieval.stage1_extract.call_llm"
    )
    async def test_run_no_entities(
        self,
        mock_call_llm: MagicMock,
        extractor: Stage1Extractor,
    ) -> None:
        """Should return empty StageResult when no entities extracted."""
        mock_call_llm.return_value = {
            "ok": True,
            "content": json.dumps({"entities": []}),
        }
        result = await extractor.run("nothing here")
        assert len(result.entities) == 0
        assert len(result.facts) == 0
        assert result.entity_map == {}
        assert result.hop_facts_map == {0: []}
