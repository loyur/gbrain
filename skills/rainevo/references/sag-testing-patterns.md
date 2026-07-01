# GbrainClient Mock Testing Patterns

Rainevo sub-modules that wrap gbrain CLI (via `GbrainClient`) should test against a mock client rather than hitting the real gbrain process. This reference documents the canonical mock pattern.

## Core Pattern: `MagicMock(spec=GbrainClient)`

```python
from unittest.mock import MagicMock
from skills.rainevo.sag_retrieval.gbrain_bridge import GbrainClient

def make_mock_gbrain() -> MagicMock:
    """Factory: returns a mocked GbrainClient with canned data."""
    client = MagicMock(spec=GbrainClient)

    # search: return pages by keyword
    client.search.side_effect = lambda kw, limit=10: {
        "OpenAI":  [{"slug": "openai",  "title": "OpenAI",  "domain": "ai"}],
        "DeepMind":[{"slug": "deepmind","title": "DeepMind","domain": "ai"}],
    }.get(kw, [])

    # get: return page detail by slug
    client.get.side_effect = lambda slug: {
        "openai":  {"slug": "openai",  "title": "OpenAI",  "domain": "ai",
                     "content": "OpenAI is an AI research organization."},
        "deepmind":{"slug": "deepmind","title": "DeepMind","domain": "ai",
                     "content": "DeepMind is an AI research lab."},
    }.get(slug)

    # list_facts: return facts by entity slug
    client.list_facts.side_effect = lambda entity_slug, limit=20: {
        "openai": [
            {"slug": "openai-gpt4","title": "GPT-4",
             "fact": "GPT-4 is a multimodal LLM.","kind": "fact","score": 0.95},
        ],
        "deepmind": [
            {"slug": "deepmind-alpha","title": "AlphaGo",
             "fact": "收购了 DeepMind","kind": "fact","score": 0.9},
        ],
    }.get(entity_slug, [])

    # query: supplement results
    client.query.return_value = []

    return client
```

## Async Method Testing

`Stage1Extractor` methods like `_extract_entities()` call `call_llm()` — use `@patch` at the module level:

```python
from unittest.mock import MagicMock, patch
import pytest

@pytest.mark.asyncio
class TestSomething:
    @patch("skills.rainevo.sag_retrieval.stage1_extract.call_llm")
    async def test_extract(self, mock_call_llm: MagicMock, extractor):
        mock_call_llm.return_value = {
            "ok": True,
            "content": json.dumps({"entities": [...]}),
        }
        result = await extractor._extract_entities("query")
```

## Sync Method Testing (Stage2 regex / Stage3 fusion)

Methods that don't touch gbrain (regex extraction, dedup, fusion) don't need the mock — use plain fixture data:

```python
def test_regex_pattern():
    text = "OpenAI 投资了 Anthropic"
    matches = _ENTITY_NAME_RE.findall(text)
    assert "Anthropic" in matches
```

## Key Pitfalls

| Pitfall | Fix |
|---------|------|
| `side_effect` lambda shadows `limit` default | Always accept `**kwargs` or match signature exactly |
| MagicMock vs AsyncMock | Use `AsyncMock` if the real method is `async def`; `MagicMock` is fine for sync wrappers |
| `list_facts` vs `list_facts(entity_slug, limit)` | Match the real signature: `(self, entity_slug: str, limit: int = 20)` |
| Hop-preservation in tests | Build `FactRow` objects with explicit `hop=N` — `from_gbrain()` sets hop=0 unless overridden |
| Dedup key collision | `_dedup_facts` uses `f"{entity_slug}:::{fact[:200]}"` — identical entity_slug + fact text → deduped, even across hops |
| Pytest async support | Install `pytest-asyncio` and use `@pytest.mark.asyncio` on class or method |
