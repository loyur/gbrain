"""Minimal MCP-style tool layer for SupremeFormless readonly data access."""

from .contracts import MCPContext, MCPToolSpec
from .errors import ErrorCode, MCPToolError
from .registry import call_tool, get_tool, list_tools, register_tool

# Import side-effect registers the built-in P0 tools.
from . import tools as _tools  # noqa: F401

__all__ = [
    "ErrorCode",
    "MCPContext",
    "MCPToolError",
    "MCPToolSpec",
    "call_tool",
    "get_tool",
    "list_tools",
    "register_tool",
]
