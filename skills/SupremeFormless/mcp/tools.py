"""Built-in P0 MCP tool registrations."""

from __future__ import annotations

from .contracts import MCPToolSpec, STANDARD_ENVELOPE_SCHEMA
from .db import SOURCE_ID as DB_SOURCE_ID
from .db import query_db
from .qmt import SOURCE_ID as QMT_SOURCE_ID
from .qmt import get_cash, get_positions, get_quotes
from .registry import register_tool
from .research import SOURCE_ID as RESEARCH_SOURCE_ID
from .research import fetch_report, search_reports


register_tool(
    MCPToolSpec(
        name="research.report.search",
        description="Search readonly research reports, announcements, and financial reports captured by existing crawlers.",
        source_id=RESEARCH_SOURCE_ID,
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "symbols": {"type": "array", "items": {"type": "string"}},
                "doc_types": {"type": "array", "items": {"type": "string"}},
                "date_range": {"type": "object"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "need_snippets": {"type": "boolean"},
            },
        },
        output_schema=STANDARD_ENVELOPE_SCHEMA,
        handler=search_reports,
    )
)

register_tool(
    MCPToolSpec(
        name="research.report.fetch",
        description="Fetch one readonly crawler-backed report by doc_id/msg_id.",
        source_id=RESEARCH_SOURCE_ID,
        input_schema={
            "type": "object",
            "required": ["doc_id"],
            "properties": {
                "doc_id": {"type": "string"},
                "include_content": {"type": "boolean"},
                "content_limit": {"type": "integer", "minimum": 1, "maximum": 200000},
            },
        },
        output_schema=STANDARD_ENVELOPE_SCHEMA,
        handler=fetch_report,
    )
)

register_tool(
    MCPToolSpec(
        name="db.query",
        description="Run a PostgreSQL readonly SELECT/WITH query against whitelisted tables only.",
        source_id=DB_SOURCE_ID,
        input_schema={
            "type": "object",
            "required": ["sql"],
            "properties": {
                "sql": {"type": "string"},
                "params": {"type": "array"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
                "timeout_ms": {"type": "integer", "minimum": 100, "maximum": 30000},
            },
        },
        output_schema=STANDARD_ENVELOPE_SCHEMA,
        handler=query_db,
    )
)

register_tool(
    MCPToolSpec(
        name="portfolio.position.get",
        description="Read QMT live-account positions from the local DB snapshot or QMT SSH source.",
        source_id=QMT_SOURCE_ID,
        input_schema={
            "type": "object",
            "properties": {
                "source": {"type": "string", "enum": ["db_snapshot"]},
                "status": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            },
        },
        output_schema=STANDARD_ENVELOPE_SCHEMA,
        handler=get_positions,
    )
)

register_tool(
    MCPToolSpec(
        name="qmt.cash.get",
        description="Calculate simulated QMT cash from sf.trade_records.",
        source_id=QMT_SOURCE_ID,
        input_schema={
            "type": "object",
            "properties": {
                "source": {"type": "string", "enum": ["db_snapshot"]},
            },
        },
        output_schema=STANDARD_ENVELOPE_SCHEMA,
        handler=get_cash,
    )
)

register_tool(
    MCPToolSpec(
        name="market.quote.get",
        description="Read current QMT snapshot quotes for held symbols.",
        source_id=QMT_SOURCE_ID,
        input_schema={
            "type": "object",
            "required": ["symbols"],
            "properties": {
                "symbols": {"type": "array", "items": {"type": "string"}},
                "source": {"type": "string", "enum": ["db_snapshot"]},
            },
        },
        output_schema=STANDARD_ENVELOPE_SCHEMA,
        handler=get_quotes,
    )
)
