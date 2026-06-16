#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""知识星球抓取器。

支持两种数据源：
1. HTTP API: `https://api.zsxq.com/v2/groups/{group_id}/topics` + Cookie 认证
2. MCP API Key: `https://mcp.zsxq.com/topic/mcp?api_key=...` + MCP JSON-RPC

复用现有 `ZsxqImporter.import_topics()` 进行标准化与入库。

支持的配置：
- ZSXQ_ACCESS_TOKEN: HTTP API 认证 token（使用 --use-http 时）
- ZSXQ_MCP_API_KEY: MCP API Key（使用 --use-mcp 时，默认自动启用）
- ZSXQ_API_BASE: HTTP API 基础地址，默认 https://api.zsxq.com/v2
- ZSXQ_HTTP_TIMEOUT: 单次请求超时秒数，默认 20
- ZSXQ_GROUP_IDS: 逗号分隔的 group_id 列表
- ZSXQ_GROUP_NAME_MAP_JSON: group_id -> group_name 的 JSON 映射
- ZSXQ_GROUPS_JSON: [{"id": "...", "name": "..."}] 形式的 JSON 列表
- ZSXQ_CLI_GROUPS_JSON: 兼容旧配置，同上
- ZSXQ_HTTP_LIMIT: 单页拉取条数，默认 20
- ZSXQ_HTTP_PAGES: 每个 group 最多翻页次数，默认 1
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx
import requests

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DXWX_ROOT = WORKSPACE_ROOT
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(DXWX_ROOT) not in sys.path:
    sys.path.insert(0, str(DXWX_ROOT))

from skills.SupremeFormless.core.settings import ensure_project_paths, load_project_env

ensure_project_paths()
load_project_env()

from skills.SupremeFormless.data.crawlers.http_safety import LIST_DELAY_RANGE, REQUEST_TIMEOUT, _safe_request
from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status
from skills.SupremeFormless.data.crawlers.zsxq_api_crawler import ZsxqImporter, extract_topics

logger = logging.getLogger(__name__)

DEFAULT_GROUPS = [
    {"id": "15285211418852", "name": "基业长青"},
]

# MCP API Key 仅对基业长青可访问。
# 虎贲中郎将 (48884148284128) 仅为转发目标，非爬取源。
# 任何通过 ZSXQ_GROUP_IDS / ZSXQ_GROUPS_JSON 注入的 group
# 必须在此 allowlist 中，否则被静默忽略。
ALLOWED_GROUP_IDS = {"15285211418852"}
DEFAULT_LIMIT = 20
DEFAULT_PAGES = 3
DEFAULT_TIMEOUT = 20
DEFAULT_API_BASE = "https://api.zsxq.com/v2"
_ZSXQ_REFERER = "https://wx.zsxq.com/"

# ── MCP API Key 端点 ──
MCP_URL = "https://mcp.zsxq.com/topic/mcp"
DEFAULT_MCP_API_KEY = os.environ.get("ZSXQ_MCP_API_KEY", "")
if not DEFAULT_MCP_API_KEY:
    raise RuntimeError("ZSXQ_MCP_API_KEY 环境变量未设置")
DEFAULT_MCP_TIMEOUT = 60
# MCP 已知限制：该 API Key 仅对基业长青 (15285211418852) 可访问。
# 虎贲中郎将 (48884148284128) 为转发目标，非爬取源。
# 短评&信息 (48418411254128) 需星球成员身份，由金斧头爬虫处理。


def _redact_secrets(text: str) -> str:
    value = str(text or "")
    value = re.sub(r"([?&]api_key=)[^&\s]+", r"\1<redacted>", value)
    return value.replace(DEFAULT_MCP_API_KEY, "<redacted>") if DEFAULT_MCP_API_KEY else value


def _safe_log_value(value: Any) -> str:
    return re.sub(r"[\r\n\t]+", " ", str(value or ""))[:120]


def _build_mcp_url(api_key: str) -> str:
    parts = urlsplit(MCP_URL)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode({"api_key": api_key}), parts.fragment))


@dataclass(frozen=True)
class ZsxqGroup:
    id: str
    name: str


class ZsxqRequestError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        kind: str = "error",
        status_code: int | None = None,
        response_text: str = "",
    ):
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.response_text = response_text


def _strip_group_name(name: str) -> str:
    return (name or "").replace("⭕", "").strip()


def _parse_json_env(*names: str) -> Any:
    for name in names:
        value = os.environ.get(name, "").strip()
        if not value:
            continue
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"环境变量 {name} 不是合法 JSON: {exc}") from exc
    return None


def _load_group_name_map() -> Dict[str, str]:
    name_map: Dict[str, str] = {item["id"]: item["name"] for item in DEFAULT_GROUPS}
    env_name_map = _parse_json_env("ZSXQ_GROUP_NAME_MAP_JSON")
    if isinstance(env_name_map, dict):
        for key, value in env_name_map.items():
            group_id = str(key).strip()
            if group_id:
                name_map[group_id] = _strip_group_name(str(value)) or f"group_{group_id}"
    return name_map


def load_groups() -> List[ZsxqGroup]:
    configured = _parse_json_env("ZSXQ_GROUPS_JSON", "ZSXQ_CLI_GROUPS_JSON")
    groups: List[ZsxqGroup] = []

    if isinstance(configured, list):
        for item in configured:
            if not isinstance(item, dict):
                continue
            group_id = str(item.get("id") or item.get("group_id") or "").strip()
            group_name = _strip_group_name(str(item.get("name") or "").strip())
            if group_id and group_id in ALLOWED_GROUP_IDS:
                groups.append(ZsxqGroup(id=group_id, name=group_name or f"group_{group_id}"))
            elif group_id and group_id not in ALLOWED_GROUP_IDS:
                logger.warning("load_groups: group %s (%s) not in ALLOWED_GROUP_IDS, skipped", group_id, group_name)
        if groups:
            return groups

    name_map = _load_group_name_map()
    ids_raw = os.environ.get("ZSXQ_GROUP_IDS", "").strip()
    group_ids = [part.strip() for part in ids_raw.split(",") if part.strip()]
    if not group_ids:
        group_ids = [item["id"] for item in DEFAULT_GROUPS]

    deduped: List[ZsxqGroup] = []
    seen = set()
    for group_id in group_ids:
        if group_id in seen or group_id not in ALLOWED_GROUP_IDS:
            if group_id not in ALLOWED_GROUP_IDS:
                logger.warning("load_groups: ZSXQ_GROUP_IDS includes %s, not in ALLOWED_GROUP_IDS, skipped", group_id)
            continue
        seen.add(group_id)
        deduped.append(ZsxqGroup(id=group_id, name=name_map.get(group_id, f"group_{group_id}")))
    return deduped


def _current_xt_ms() -> str:
    return str(int(time.time() * 1000))


def _safe_response_text(response: requests.Response, *, limit: int = 500) -> str:
    text = (response.text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "...(truncated)"


def _build_headers(access_token: str) -> Dict[str, str]:
    token = (access_token or "").strip()
    if not token:
        raise ZsxqRequestError(
            "缺少 ZSXQ_ACCESS_TOKEN，无法访问知识星球 HTTP API",
            kind="missing_token",
        )
    return {
        "Cookie": f"zsxq_access_token={token}",
        "x-t": _current_xt_ms(),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": _ZSXQ_REFERER,
        "Origin": "https://wx.zsxq.com",
    }


# ── MCP API Key 数据源 ──

def _mcp_sse_parse(response_text: str) -> dict:
    """Parse SSE response from MCP endpoint (event: message\\ndata: {...})."""
    json_str = ""
    for line in response_text.split("\n"):
        if line.startswith("data: "):
            json_str = line[6:]
            break
    if not json_str:
        raise ZsxqRequestError(
            "MCP SSE 响应中未找到 data 行",
            kind="mcp_parse_error",
        )
    try:
        return json.loads(json_str)
    except json.JSONDecodeError as exc:
        raise ZsxqRequestError(
            f"MCP JSON 解析失败: {exc}",
            kind="json_decode_error",
        ) from exc


def _mcp_topic_to_api_format(topic_brief: dict) -> dict:
    """Convert MCP topics_brief item to format compatible with ZsxqImporter.normalize_topic().

    MCP topics_brief items have:
      - topic_id, title, type, content, owner, group, create_time, counts, ...

    We flatten `counts.likes/comments` to top-level `likes_count/comments_count`
    so that `_extract_likes()` / `_extract_comments()` in ZsxqImporter can find them.
    """
    converted = dict(topic_brief)
    counts = topic_brief.get("counts", {})
    if isinstance(counts, dict):
        converted["likes_count"] = counts.get("likes", 0)
        converted["comments_count"] = counts.get("comments", 0)
    return converted


def _mcp_topics_to_payload(mcp_result: dict) -> dict:
    """Wrap MCP get_group_topics response into format that extract_topics() understands."""
    topics_brief = mcp_result.get("topics_brief", [])
    converted_topics = [_mcp_topic_to_api_format(t) for t in topics_brief]
    return {
        "resp_data": {
            "topics": converted_topics,
            "has_more": mcp_result.get("has_more", False),
            "next_end_time": mcp_result.get("next_end_time", ""),
        }
    }


def fetch_group_topics_mcp(
    group_id: str,
    *,
    api_key: str = "",
    limit: int = DEFAULT_LIMIT,
    end_time: str | None = None,
    timeout: int = DEFAULT_MCP_TIMEOUT,
) -> Dict[str, Any]:
    """Fetch topics from ZSXQ via MCP API Key endpoint using get_group_topics tool.

    Returns a dict compatible with extract_topics() / _extract_paging() format.
    """
    resolved_key = (api_key or os.environ.get("ZSXQ_MCP_API_KEY", DEFAULT_MCP_API_KEY)).strip()
    if not resolved_key:
        raise ZsxqRequestError(
            "缺少 ZSXQ_MCP_API_KEY，无法访问知识星球 MCP 端点",
            kind="missing_token",
        )

    mcp_url = _build_mcp_url(resolved_key)
    arguments: Dict[str, Any] = {
        "group_id": str(group_id),
        "limit": max(1, min(30, int(limit))),
    }
    if end_time:
        arguments["end_time"] = end_time

    rpc_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "get_group_topics",
            "arguments": arguments,
        },
    }

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    try:
        response = httpx.post(mcp_url, json=rpc_payload, headers=headers, timeout=timeout)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ZsxqRequestError(
            f"MCP HTTP 请求失败: group_id={group_id}, error={_redact_secrets(str(exc))}",
            kind="mcp_http_error",
            response_text=_redact_secrets(str(exc)),
        ) from exc

    rpc_response = _mcp_sse_parse(response.text)

    if "error" in rpc_response:
        rpc_error = rpc_response["error"]
        raise ZsxqRequestError(
            f"MCP JSON-RPC 错误: group_id={group_id}, code={rpc_error.get('code')}, message={rpc_error.get('message')}",
            kind="mcp_rpc_error",
            response_text=str(rpc_error),
        )

    result = rpc_response.get("result", {})

    # Handle structured content vs content list
    structured = result.get("structuredContent", {})
    if structured:
        if not structured.get("success", False):
            error_msg = structured.get("error", "未知错误")
            raise ZsxqRequestError(
                f"MCP 返回业务错误: group_id={group_id}, error={error_msg}",
                kind="mcp_data_error",
                response_text=error_msg,
            )
        return _mcp_topics_to_payload(structured)

    # Fallback: parse from text content
    content_list = result.get("content", [])
    for item in content_list:
        if isinstance(item, dict) and item.get("type") == "text":
            try:
                text_data = json.loads(item["text"])
                if not text_data.get("success", False):
                    error_msg = text_data.get("error", "未知错误")
                    raise ZsxqRequestError(
                        f"MCP 返回业务错误: group_id={group_id}, error={error_msg}",
                        kind="mcp_data_error",
                        response_text=error_msg,
                    )
                return _mcp_topics_to_payload(text_data)
            except json.JSONDecodeError:
                continue

    raise ZsxqRequestError(
        f"MCP 返回格式无法解析: group_id={group_id}",
        kind="mcp_parse_error",
    )


# ── HTTP API 数据源 ──


def fetch_group_topics(
    group_id: str,
    *,
    access_token: str,
    limit: int = DEFAULT_LIMIT,
    end_time: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    api_base: str = DEFAULT_API_BASE,
    session: requests.Session | None = None,
) -> Dict[str, Any]:
    client = session
    url = f"{api_base.rstrip('/')}/groups/{group_id}/topics"
    params = {"scope": "all", "count": max(1, int(limit))}
    if end_time:
        params["end_time"] = end_time

    response = _safe_request(
        client,
        "GET",
        url,
        params=params,
        headers=_build_headers(access_token),
        referer=_ZSXQ_REFERER,
        timeout=REQUEST_TIMEOUT if timeout == DEFAULT_TIMEOUT else timeout,
        delay_range=LIST_DELAY_RANGE,
        request_counter=getattr(client, "_sf_request_counter", None),
        logger_=logger,
    )
    if response is None:
        raise ZsxqRequestError(
            f"知识星球请求失败: group_id={group_id}, no_response",
            kind="request_error",
        )

    if response.status_code == 401:
        raise ZsxqRequestError(
            f"知识星球 token 已过期或无效: group_id={group_id}",
            kind="auth_error",
            status_code=response.status_code,
            response_text=_safe_response_text(response),
        )
    if response.status_code == 403:
        raise ZsxqRequestError(
            f"知识星球访问被拒绝: group_id={group_id}，请确认 token 权限或星球成员资格",
            kind="permission_error",
            status_code=response.status_code,
            response_text=_safe_response_text(response),
        )
    if response.status_code >= 400:
        raise ZsxqRequestError(
            f"知识星球接口返回异常: group_id={group_id}, status={response.status_code}",
            kind="http_error",
            status_code=response.status_code,
            response_text=_safe_response_text(response),
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise ZsxqRequestError(
            f"知识星球 JSON 解析失败: group_id={group_id}, error={exc}",
            kind="json_decode_error",
            status_code=response.status_code,
            response_text=_safe_response_text(response),
        ) from exc

    if not isinstance(payload, dict):
        raise ZsxqRequestError(
            f"知识星球返回格式异常: group_id={group_id}, 顶层不是对象",
            kind="invalid_payload",
            status_code=response.status_code,
            response_text=_safe_response_text(response),
        )
    return payload


def _extract_paging(payload: Dict[str, Any]) -> tuple[bool, str]:
    resp_data = payload.get("resp_data")
    if not isinstance(resp_data, dict):
        return False, ""
    has_more = bool(resp_data.get("has_more"))
    next_end_time = resp_data.get("next_end_time")
    return has_more, next_end_time.strip() if isinstance(next_end_time, str) else ""


def crawl_group(
    group: ZsxqGroup,
    *,
    access_token: str = "",
    mcp_api_key: str = "",
    use_mcp: bool = False,
    limit: int = DEFAULT_LIMIT,
    pages: int = DEFAULT_PAGES,
    timeout: int = DEFAULT_TIMEOUT,
    api_base: str = DEFAULT_API_BASE,
    skip_existing: bool = True,
    dry_run: bool = False,
) -> Dict[str, Any]:
    all_topics: List[dict] = []
    end_time = ""
    seen_cursors = set()
    importer = None if dry_run else ZsxqImporter(group_id=group.id, group_name=group.name)
    result: Dict[str, Any] = {
        "group_id": group.id,
        "group_name": group.name,
        "status": "success",
        "items_crawled": 0,
        "items_saved": 0,
        "items_updated": 0,
        "items_skipped": 0,
        "items_failed": 0,
    }

    def _record_topics(topics: List[dict]) -> bool:
        all_topics.extend(topics)
        result["items_crawled"] = len(all_topics)
        if dry_run or importer is None:
            return False
        stats = importer.import_topics(topics, skip_existing=skip_existing, group_name=group.name)
        result["items_saved"] += stats["saved"]
        result["items_updated"] += stats["updated"]
        result["items_skipped"] += stats["skipped"]
        result["items_failed"] += stats["failed"]
        return bool(stats.get("early_stopped"))

    log_group_id = _safe_log_value(group.id)

    if use_mcp:
        # ── MCP API Key 数据源 ──
        resolved_api_key = mcp_api_key or os.environ.get("ZSXQ_MCP_API_KEY", DEFAULT_MCP_API_KEY)
        mcp_timeout = int(os.environ.get("ZSXQ_MCP_TIMEOUT", DEFAULT_MCP_TIMEOUT))
        for page_index in range(max(1, pages)):
            logger.info(
                "知识星球 MCP 抓取开始 group=%s page=%s/%s timeout=%ss",
                log_group_id,
                page_index + 1,
                max(1, pages),
                mcp_timeout,
            )
            payload = fetch_group_topics_mcp(
                group.id,
                api_key=resolved_api_key,
                limit=limit,
                end_time=end_time or None,
                timeout=mcp_timeout,
            )
            topics = extract_topics(payload)
            logger.info(
                "知识星球 MCP 抓取完成 group=%s page=%s topics=%s",
                log_group_id,
                page_index + 1,
                len(topics),
            )
            if not topics:
                break
            if _record_topics(topics):
                logger.info("知识星球 group=%s 连续命中已存在 topic，停止继续翻页", group.id)
                break
            has_more, next_end_time = _extract_paging(payload)
            if not has_more or len(topics) < limit or not next_end_time or next_end_time in seen_cursors:
                break
            seen_cursors.add(next_end_time)
            end_time = next_end_time
    else:
        # ── HTTP API 数据源 ──
        with requests.Session() as session:
            session._sf_request_counter = {"count": 0}  # type: ignore[attr-defined]
            for page_index in range(max(1, pages)):
                logger.info(
                    "知识星球 HTTP 抓取开始 group=%s page=%s/%s timeout=%ss",
                    log_group_id,
                    page_index + 1,
                    max(1, pages),
                    timeout,
                )
                payload = fetch_group_topics(
                    group.id,
                    access_token=access_token,
                    limit=limit,
                    end_time=end_time or None,
                    timeout=timeout,
                    api_base=api_base,
                    session=session,
                )
                topics = extract_topics(payload)
                logger.info(
                    "知识星球 HTTP 抓取完成 group=%s page=%s topics=%s",
                    log_group_id,
                    page_index + 1,
                    len(topics),
                )
                if not topics:
                    break
                if _record_topics(topics):
                    logger.info("知识星球 group=%s 连续命中已存在 topic，停止继续翻页", group.id)
                    break
                has_more, next_end_time = _extract_paging(payload)
                if not has_more or len(topics) < limit or not next_end_time or next_end_time in seen_cursors:
                    break
                seen_cursors.add(next_end_time)
                end_time = next_end_time

    return result


def run_configured_groups(
    *,
    groups: Optional[Iterable[ZsxqGroup]] = None,
    access_token: str | None = None,
    mcp_api_key: str | None = None,
    use_mcp: bool = False,
    limit: int = DEFAULT_LIMIT,
    pages: int = DEFAULT_PAGES,
    timeout: int = DEFAULT_TIMEOUT,
    api_base: str = DEFAULT_API_BASE,
    skip_existing: bool = True,
    dry_run: bool = False,
) -> Dict[str, Any]:
    groups_list = list(groups or load_groups())
    if not groups_list:
        return {
            "status": "skipped",
            "items_crawled": 0,
            "items_saved": 0,
            "groups": 0,
            "note": "未配置任何知识星球 group_id",
            "groups_detail": [],
        }

    resolved_token = (access_token or os.environ.get("ZSXQ_ACCESS_TOKEN", "")).strip()
    resolved_mcp_key = (mcp_api_key or os.environ.get("ZSXQ_MCP_API_KEY", "")).strip()
    details: List[Dict[str, Any]] = []
    for group in groups_list:
        try:
            detail = crawl_group(
                group,
                access_token=resolved_token,
                mcp_api_key=resolved_mcp_key,
                use_mcp=use_mcp,
                limit=limit,
                pages=pages,
                timeout=timeout,
                api_base=api_base,
                skip_existing=skip_existing,
                dry_run=dry_run,
            )
        except ZsxqRequestError as exc:
            logger.warning("知识星球 HTTP 抓取失败 group=%s: %s", group.id, exc)
            detail = {
                "group_id": group.id,
                "group_name": group.name,
                "status": "error",
                "error_kind": exc.kind,
                "error": str(exc),
                "status_code": exc.status_code,
                "response_text": exc.response_text,
                "items_crawled": 0,
                "items_saved": 0,
                "items_updated": 0,
                "items_skipped": 0,
                "items_failed": 0,
            }
        except Exception as exc:
            logger.exception("知识星球 HTTP 抓取异常 group=%s", group.id)
            detail = {
                "group_id": group.id,
                "group_name": group.name,
                "status": "error",
                "error_kind": "unexpected_error",
                "error": str(exc),
                "items_crawled": 0,
                "items_saved": 0,
                "items_updated": 0,
                "items_skipped": 0,
                "items_failed": 0,
            }
        details.append(detail)

    total_crawled = sum(item.get("items_crawled", 0) for item in details)
    total_saved = sum(item.get("items_saved", 0) for item in details)
    total_updated = sum(item.get("items_updated", 0) for item in details)
    total_failed_groups = sum(1 for item in details if item.get("status") == "error")

    status = "error" if total_failed_groups and total_crawled == 0 else "success"
    note = ", ".join(
        f"{item['group_name']}({item['group_id']}): {item.get('status')} crawled={item.get('items_crawled', 0)} saved={item.get('items_saved', 0)}"
        for item in details
    )

    return {
        "status": status,
        "items_crawled": total_crawled,
        "items_saved": total_saved,
        "items_updated": total_updated,
        "groups": len(details),
        "groups_detail": details,
        "note": note,
    }


def _status_record_from_result(result: Dict[str, Any]) -> tuple[str, int, str | None, str]:
    status = str(result.get("status") or "unknown")
    items_crawled = int(result.get("items_crawled") or 0)
    items_saved = int(result.get("items_saved") or 0)
    note = str(result.get("note") or "")
    if status == "success":
        if items_saved > 0:
            return "success", items_crawled, None, note
        if items_crawled > 0:
            return "success_no_new", items_crawled, None, note
        return "empty", 0, None, note or "知识星球正常运行但无可处理数据"
    if status == "skipped":
        return "skipped", items_crawled, None, note
    error = str(result.get("error") or note or "知识星球抓取失败")
    return "error", items_crawled, error, note


def _update_crawler_status_from_result(result: Dict[str, Any], *, dry_run: bool = False) -> None:
    if dry_run:
        return
    status, items_crawled, error, note = _status_record_from_result(result)
    update_crawler_status(
        "zsxq_knowledge",
        status,
        items_crawled=items_crawled,
        error=error,
        note=note,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="知识星球抓取器（HTTP API / MCP API Key）")
    parser.add_argument("--group-id", help="单个 group_id")
    parser.add_argument("--group-name", default="", help="单个 group 名称")
    parser.add_argument("--limit", type=int, default=int(os.environ.get("ZSXQ_HTTP_LIMIT", DEFAULT_LIMIT)), help="每页拉取条数，默认 20")
    parser.add_argument("--pages", type=int, default=int(os.environ.get("ZSXQ_HTTP_PAGES", DEFAULT_PAGES)), help="最多翻页次数，默认 1")
    parser.add_argument("--timeout", type=int, default=int(os.environ.get("ZSXQ_HTTP_TIMEOUT", DEFAULT_TIMEOUT)), help="单次 HTTP 请求超时秒数")
    parser.add_argument("--api-base", default=os.environ.get("ZSXQ_API_BASE", DEFAULT_API_BASE), help="知识星球 API 基础地址")
    parser.add_argument("--access-token", default=os.environ.get("ZSXQ_ACCESS_TOKEN", ""), help="显式传入 access token，默认读环境变量")
    parser.add_argument("--mcp-api-key", default=os.environ.get("ZSXQ_MCP_API_KEY", DEFAULT_MCP_API_KEY), help="MCP API Key，默认读环境变量")
    parser.add_argument("--use-mcp", action="store_true", default=False, help="使用 MCP API Key 端点获取数据")
    parser.add_argument("--use-http", action="store_true", default=False, help="使用 HTTP API 端点获取数据（需要 ZSXQ_ACCESS_TOKEN）")
    parser.add_argument("--no-skip-existing", action="store_true", help="已存在消息也更新入库")
    parser.add_argument("--dry-run", action="store_true", help="只拉取不入库")
    parser.add_argument("--pretty", action="store_true", help="格式化输出 JSON")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    # 数据源选择：默认优先 MCP（如果未显式指定 HTTP）
    # 环境变量 ZSXQ_USE_HTTP=1 可强制走 HTTP 模式（适用于 cron 调度）
    env_use_http = os.environ.get("ZSXQ_USE_HTTP", "").strip().lower() in {"1", "true", "yes", "on"}
    use_mcp = (args.use_mcp or (not args.use_http)) and not env_use_http

    if args.group_id:
        groups = [ZsxqGroup(id=str(args.group_id).strip(), name=_strip_group_name(args.group_name) or f"group_{args.group_id}")]
    else:
        groups = load_groups()

    result = run_configured_groups(
        groups=groups,
        access_token=args.access_token,
        mcp_api_key=args.mcp_api_key,
        use_mcp=use_mcp,
        limit=args.limit,
        pages=args.pages,
        timeout=args.timeout,
        api_base=args.api_base,
        skip_existing=not args.no_skip_existing,
        dry_run=args.dry_run,
    )
    _update_crawler_status_from_result(result, dry_run=args.dry_run)

    dump = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None)
    print(dump)
    return 1 if result.get("status") == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
