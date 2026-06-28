"""weixin_intake_adapter.py — weixin.py ↔ rainevo weixin_intake 的薄适配层

隔离 hermes-agent 的 weixin.py 对 rainevo 业务逻辑的直接依赖。
weixin.py 只需要调用本模块的 ``maybe_ingest``，不需要 import rainevo 内部。

职责：
    1. 检查总开关（WEIXIN_INTAKE_ENABLED）
    2. 检查白名单（WEIXIN_INTAKE_WHITELIST_ONLY + pairing/weixin-approved.json）
    3. 判断是否值得入库（有无 URL/附件/音频）
    4. 调用 weixin_intake.ingest_weixin_payload
    5. 全程 fail-open：任何异常只 log，不抛（绝不阻塞微信主消息流）
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

# 总开关（默认开）
_INTAKE_ENABLED = os.getenv("WEIXIN_INTAKE_ENABLED", "1").strip() not in ("0", "false", "no", "")

# 仅处理白名单 chat（默认开，安全）
_WHITELIST_ONLY = os.getenv("WEIXIN_INTAKE_WHITELIST_ONLY", "1").strip() not in ("0", "false", "no", "")

# 白名单文件路径（与 weixin 平台投递目标共用 pairing 机制）
_HERMES_DIR = Path(os.getenv("HERMES_DIR", os.path.expanduser("~/.hermes")))
_APPROVED_FILE = _HERMES_DIR / "pairing" / "weixin-approved.json"


# ---------------------------------------------------------------------------
# 白名单
# ---------------------------------------------------------------------------


def _load_approved_chats() -> set[str]:
    """加载已审批的 chat_id / user_id 集合。"""
    if not _APPROVED_FILE.exists():
        return set()
    try:
        data = json.loads(_APPROVED_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return set(data.keys())
    except Exception:
        pass
    return set()


def _is_approved(chat_id: str, sender_id: str) -> bool:
    """检查是否在白名单内。chat_id 或 sender_id 任一命中即可。"""
    if not _WHITELIST_ONLY:
        return True
    approved = _load_approved_chats()
    if not approved:
        # 白名单为空 + 白名单模式开启 → 全部拒绝（安全默认）
        return False
    return chat_id in approved or sender_id in approved


# ---------------------------------------------------------------------------
# 值得入库的判断
# ---------------------------------------------------------------------------

# 值得抓取的文件扩展名
_INGESTIBLE_EXTS = {
    ".docx", ".doc", ".pdf", ".xlsx", ".xls", ".csv", ".txt", ".md",
    ".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".webm", ".silk", ".amr",
}


def _has_ingestible_content(text: str, media_paths: list[str]) -> bool:
    """判断这条消息是否值得入库：有 URL 或有可处理附件。"""
    # 文本含 URL
    if text and ("http://" in text or "https://" in text):
        return True
    # 有可处理附件
    for p in media_paths:
        ext = Path(p).suffix.lower()
        if ext in _INGESTIBLE_EXTS:
            return True
    return False


# ---------------------------------------------------------------------------
# 主入口（供 weixin.py 调用）
# ---------------------------------------------------------------------------


async def maybe_ingest(
    text: str,
    media_paths: list[str],
    media_types: list[str],
    sender_id: str = "",
    chat_id: str = "",
    chat_type: str = "",
) -> dict | None:
    """微信入站内容的异步入口（fire-and-forget，绝不抛异常）。

    由 weixin.py 用 asyncio.create_task 调用。
    返回结果 dict（仅供日志，调用方通常忽略）。
    """
    # 1. 总开关
    if not _INTAKE_ENABLED:
        return None

    # 2. 白名单
    if not _is_approved(chat_id, sender_id):
        LOGGER.debug("intake skipped: chat/sender not approved (chat=%s sender=%s)", chat_id, sender_id)
        return None

    # 3. 值得入库
    if not _has_ingestible_content(text, media_paths):
        return None

    # 4. 执行入库。ingest_weixin_payload 是同步函数（含网络抓取/文件IO/subprocess），
    # 必须用 asyncio.to_thread 放到线程池，否则会阻塞 gateway event loop
    # （实测一条链接入库约 40 秒，期间整个 gateway 无法处理其他消息）。
    try:
        import asyncio

        from .wiki_manager.weixin_intake import ingest_weixin_payload

        result = await asyncio.to_thread(
            ingest_weixin_payload,
            text=text,
            media_paths=media_paths,
            media_types=media_types,
            sender_id=sender_id,
            chat_id=chat_id,
            chat_type=chat_type,
        )
        LOGGER.info(
            "weixin intake done: ok=%d errors=%d skipped=%d (chat=%s sender=%s)",
            result.ok_count, len(result.errors), len(result.skipped), chat_id, sender_id,
        )
        return {
            "ok_count": result.ok_count,
            "errors": result.errors,
            "skipped": result.skipped,
            "items": result.items,
        }
    except Exception:
        # 关键：绝不抛出，绝不影响微信主消息流
        LOGGER.debug("weixin intake failed (suppressed)", exc_info=True)
        return None
