"""MCP-style tool registration and invocation."""

from __future__ import annotations

import logging
import time
from typing import Any

from .contracts import MCPContext, MCPToolSpec
from .errors import ErrorCode, MCPToolError, error_payload
from .provenance import diagnostics, make_provenance

logger = logging.getLogger(__name__)

_REGISTRY: dict[str, MCPToolSpec] = {}


def register_tool(spec: MCPToolSpec) -> MCPToolSpec:
    if spec.name in _REGISTRY:
        raise ValueError(f"duplicate MCP tool registered: {spec.name}")
    _REGISTRY[spec.name] = spec
    return spec


def list_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "input_schema": spec.input_schema,
            "output_schema": spec.output_schema,
            "source_id": spec.source_id,
            "auth_profile": spec.auth_profile,
            "readonly": spec.readonly,
        }
        for spec in sorted(_REGISTRY.values(), key=lambda item: item.name)
    ]


def get_tool(name: str) -> MCPToolSpec:
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise MCPToolError(ErrorCode.INVALID_ARGUMENT, f"unknown MCP tool: {name}") from exc


def _type_matches(value: Any, expected: str | list[str]) -> bool:
    types = expected if isinstance(expected, list) else [expected]
    for item in types:
        if item == "string" and isinstance(value, str):
            return True
        if item == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if item == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if item == "boolean" and isinstance(value, bool):
            return True
        if item == "array" and isinstance(value, list):
            return True
        if item == "object" and isinstance(value, dict):
            return True
        if item == "null" and value is None:
            return True
    return False


def _validate_schema_value(source_id: str, label: str, value: Any, schema: dict[str, Any]) -> None:
    expected = schema.get("type")
    if expected and not _type_matches(value, expected):
        raise MCPToolError(
            ErrorCode.INVALID_ARGUMENT,
            f"invalid type for argument {label}",
            source_id=source_id,
            retryable=False,
        )
    if "enum" in schema and value not in schema["enum"]:
        raise MCPToolError(
            ErrorCode.INVALID_ARGUMENT,
            f"invalid value for argument {label}",
            source_id=source_id,
            retryable=False,
        )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if minimum is not None and value < minimum:
            raise MCPToolError(
                ErrorCode.INVALID_ARGUMENT,
                f"argument {label} must be >= {minimum}",
                source_id=source_id,
                retryable=False,
            )
        if maximum is not None and value > maximum:
            raise MCPToolError(
                ErrorCode.INVALID_ARGUMENT,
                f"argument {label} must be <= {maximum}",
                source_id=source_id,
                retryable=False,
            )
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            _validate_schema_value(source_id, f"{label}[{index}]", item, schema["items"])
    if isinstance(value, dict):
        required = schema.get("required") or []
        for key in required:
            if key not in value:
                raise MCPToolError(
                    ErrorCode.INVALID_ARGUMENT,
                    f"missing required argument: {label}.{key}",
                    source_id=source_id,
                    retryable=False,
                )
        properties = schema.get("properties") or {}
        for key, item in value.items():
            if key in properties:
                _validate_schema_value(source_id, f"{label}.{key}", item, properties[key])


def validate_input(tool: MCPToolSpec, payload: dict[str, Any]) -> None:
    schema = tool.input_schema or {}
    if schema.get("type") != "object":
        return
    required = schema.get("required") or []
    for key in required:
        if key not in payload:
            raise MCPToolError(
                ErrorCode.INVALID_ARGUMENT,
                f"missing required argument: {key}",
                source_id=tool.source_id,
                retryable=False,
            )
    properties = schema.get("properties") or {}
    for key, value in payload.items():
        if key in properties:
            _validate_schema_value(tool.source_id, key, value, properties[key])


def call_tool(name: str, payload: dict[str, Any] | None = None, context: MCPContext | None = None) -> dict[str, Any]:
    started_at = time.perf_counter()
    context = context or MCPContext()
    request = dict(payload or {})
    try:
        spec = get_tool(name)
        validate_input(spec, request)
        response = spec.handler(request, context)
        logger.info(
            "mcp_tool_call name=%s principal=%s source_id=%s status=ok latency_ms=%d",
            name,
            context.principal,
            spec.source_id,
            int((time.perf_counter() - started_at) * 1000),
        )
        return response
    except MCPToolError as exc:
        logger.warning(
            "mcp_tool_call name=%s principal=%s source_id=%s status=error code=%s message=%s",
            name,
            context.principal,
            exc.source_id,
            exc.code.value,
            exc.message,
        )
        return {
            "error": error_payload(exc),
            "provenance": make_provenance(source_id=exc.source_id or name, query=request),
            "diagnostics": diagnostics(started_at),
        }
    except Exception as exc:
        source_id = name
        try:
            source_id = get_tool(name).source_id
        except MCPToolError:
            pass
        logger.exception("mcp_tool_call name=%s principal=%s status=unexpected_error", name, context.principal)
        error = MCPToolError(
            ErrorCode.INTERNAL_ERROR,
            str(exc) or exc.__class__.__name__,
            source_id=source_id,
            retryable=False,
        )
        return {
            "error": error_payload(error),
            "provenance": make_provenance(source_id=source_id, query=request),
            "diagnostics": diagnostics(started_at),
        }
