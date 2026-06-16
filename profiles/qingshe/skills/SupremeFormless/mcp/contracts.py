"""Shared contracts for SupremeFormless MCP tools."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


JSONDict = dict[str, Any]
ToolHandler = Callable[[JSONDict, "MCPContext"], JSONDict]


@dataclass(frozen=True)
class MCPToolSpec:
    """Discoverable MCP tool definition."""

    name: str
    description: str
    input_schema: JSONDict
    output_schema: JSONDict
    handler: ToolHandler
    source_id: str
    auth_profile: str = "finance_readonly"
    readonly: bool = True


@dataclass
class MCPContext:
    """Runtime hooks used by tools and tests.

    Production callers normally leave providers unset, in which case tools use
    the existing SupremeFormless DB/QMT modules. Tests can inject providers
    without opening network or database connections.
    """

    principal: str = "agent.research_assistant"
    db_connect: Callable[[], Any] | None = None
    research_search_provider: Callable[[JSONDict], list[Mapping[str, Any]]] | None = None
    research_fetch_provider: Callable[[str], Mapping[str, Any] | None] | None = None
    qmt_position_provider: Callable[[str, str | None, int | None], list[Mapping[str, Any]]] | None = None
    qmt_cash_provider: Callable[[str], float] | None = None


STANDARD_ENVELOPE_SCHEMA: JSONDict = {
    "type": "object",
    "properties": {
        "data": {},
        "error": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "retryable": {"type": "boolean"},
                "retry_after_ms": {"type": ["integer", "null"]},
                "source_id": {"type": ["string", "null"]},
            },
        },
        "provenance": {
            "type": "object",
            "properties": {
                "source_id": {"type": "string"},
                "retrieved_at": {"type": "string"},
                "query_hash": {"type": "string"},
                "version": {"type": "string"},
                "freshness": {"type": "string"},
            },
        },
        "diagnostics": {
            "type": "object",
            "properties": {
                "partial": {"type": "boolean"},
                "warnings": {"type": "array", "items": {"type": "string"}},
                "latency_ms": {"type": "integer"},
            },
        },
    },
}
