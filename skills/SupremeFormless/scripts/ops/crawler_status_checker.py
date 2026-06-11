#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python
# -*- coding: utf-8 -*-
"""数据源就绪状态检查器。

提供爬虫状态文件的读写和新鲜度检查能力，供报告生成前调用，
以及各爬虫成功完成后调用状态更新。

用法
----
    # 检查单个数据源
    from skills.SupremeFormless.scripts.ops.crawler_status_checker import check_source
    if not check_source("zsxq_knowledge", max_age_hours=24):
        print("数据不新鲜，跳过报告")

    # 批量检查（报告生成前）
    from skills.SupremeFormless.scripts.ops.crawler_status_checker import check_all_sources
    all_ok, stale = check_all_sources(
        ["xueqiu_sentiment", "zsxq_knowledge", "news_sentiment_morning",
         "tushare_daily", "three_dimension_score"],
        max_age_hours=24
    )
    if not all_ok:
        print(f"过期: {stale}")

    # 爬虫成功完成后更新状态
    from skills.SupremeFormless.scripts.ops.crawler_status_checker import update_crawler_status
    update_crawler_status("zsxq_knowledge", "success", items_crawled=42)
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

# ------------------------------------------------------------
# 路径解析
# ------------------------------------------------------------
def _resolve_workspace() -> Path:
    """解析 workspace 根目录。"""
    # 从 skills/SupremeFormless/scripts/ops/ 向上 5 级到 workspace 根目录
    return Path(__file__).resolve().parent.parent.parent.parent.parent


WORKSPACE_DIR: Path = _resolve_workspace()
MEMORY_DIR: Path = WORKSPACE_DIR / "memory"
STATUS_FILE: Path = MEMORY_DIR / "crawler-status.json"

# ------------------------------------------------------------
# 默认数据源定义
# ------------------------------------------------------------
DEFAULT_SOURCES: dict[str, dict] = {
    "xueqiu_sentiment": {
        "name": "雪球热门情绪",
        "last_run": "2026-03-27T20:00:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "zsxq_knowledge": {
        "name": "知识星球",
        "last_run": "2026-03-27T20:00:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "news_sentiment_morning": {
        "name": "新闻情感（早8点）",
        "last_run": "2026-03-27T08:18:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "tushare_daily": {
        "name": "Tushare日更",
        "last_run": "2026-03-27T18:05:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "three_dimension_score": {
        "name": "三维评分",
        "last_run": "2026-03-27T20:10:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "ths_crawler": {
        "name": "同花顺",
        "last_run": "2026-03-27T08:40:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "cninfo_announcements": {
        "name": "巨潮资讯公告",
        "last_run": "2026-03-27T05:00:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "commodity_futures": {
        "name": "商品期货",
        "last_run": "2026-03-27T20:00:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "market_sentiment": {
        "name": "市场情绪搜索",
        "last_run": "2026-03-27T11:50:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
    "jiuyan_community": {
        "name": "韭研公社",
        "last_run": "2026-03-27T20:00:00+08:00",
        "status": "unknown",
        "items_crawled": 0,
        "error": None,
    },
}

# 重要数据源（在交易时段 max_age 缩短为 4h）
IMPORTANT_SOURCES: set[str] = {
    "xueqiu_sentiment",
    "zsxq_knowledge",
    "three_dimension_score",
    "tushare_daily",
}

# 旧 key → 新 key 别名映射（migration layer）
_LEGACY_KEY_MAP: dict[str, str] = {
    "cninfo_crawler": "cninfo_announcements",
    "commodity_crawler": "commodity_futures",
}

# 零条目也视为成功的数据源
ZERO_ITEMS_OK_SUCCESS_SOURCES: set[str] = {
    "news_sentiment_morning",
    "news_sentiment_noon",
    "news_sentiment_night",
    "tushare_daily",          # 非交易日行情为空属正常行为
}

logger = logging.getLogger(__name__)


# ------------------------------------------------------------
# 核心数据结构读写
# ------------------------------------------------------------

def _now_iso() -> str:
    """返回当前 Asia/Shanghai 时区的 ISO 字符串。"""
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def _parse_ts(ts: str) -> datetime:
    """解析 ISO 8601 时间字符串（含时区）。"""
    ts = ts.strip()
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        if ts.endswith("+08:00"):
            dt_str = ts[:-6]
            dt = datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S")
            return dt.replace(tzinfo=timezone(timedelta(hours=8)))
        raise


def _load_status() -> dict:
    """加载状态文件，不存在则创建默认结构。"""
    if not STATUS_FILE.exists():
        data = {
            "last_updated": _now_iso(),
            "sources": {k: v.copy() for k, v in DEFAULT_SOURCES.items()},
        }
        _save_status(data)
        return data
    try:
        with open(STATUS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        # 自动迁移旧 key
        _migrate_legacy_keys(data)
        return data
    except (json.JSONDecodeError, IOError) as exc:
        logger.warning("crawler-status.json 解析失败，创建默认结构: %s", exc)
        data = {
            "last_updated": _now_iso(),
            "sources": {k: v.copy() for k, v in DEFAULT_SOURCES.items()},
        }
        _save_status(data)
        return data


def _migrate_legacy_keys(data: dict) -> bool:
    """将状态文件中的旧 key 迁移到新 key，并标记旧 key 为 legacy。"""
    sources = data.get("sources", {})
    migrated = False
    for old_key, new_key in _LEGACY_KEY_MAP.items():
        if old_key in sources and old_key not in _LEGACY_KEY_MAP.get(new_key, ""):
            # 保留旧 key 为 legacy（带 _legacy 后缀），数据迁入新 key
            old_rec = sources[old_key]
            legacy_key = f"{old_key}_legacy"
            sources[legacy_key] = {
                "name": f"{old_rec.get('name', old_key)}（旧）",
                "status": "deprecated",
                "note": f"旧模块已迁移到新模块 {new_key}",
                "last_run": old_rec.get("last_run"),
                "items_crawled": old_rec.get("items_crawled", 0),
                "error": None,
            }
            # 如果新 key 不存在，从旧 key 拷贝过去
            if new_key not in sources:
                new_rec = DEFAULT_SOURCES.get(new_key, {}).copy()
                new_rec.update({
                    "last_run": old_rec.get("last_run"),
                    "status": old_rec.get("status", "unknown"),
                    "items_crawled": old_rec.get("items_crawled", 0),
                    "error": old_rec.get("error"),
                })
                sources[new_key] = new_rec
            del sources[old_key]
            migrated = True
            logger.info("[migration] %s → %s (legacy key: %s)", old_key, new_key, legacy_key)
    if migrated:
        _save_status(data)
    return migrated


def _save_status(data: dict) -> None:
    """持久化状态文件。"""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    data["last_updated"] = _now_iso()
    tmp = STATUS_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(STATUS_FILE)


# ------------------------------------------------------------
# 交易时段判断
# ------------------------------------------------------------

def is_market_hour() -> bool:
    """判断当前是否处于 A 股交易时段（工作日 9:30-15:00 Asia/Shanghai）。"""
    now_sh = datetime.now(timezone(timedelta(hours=8)))
    if now_sh.weekday() >= 5:
        return False
    total_minutes = now_sh.hour * 60 + now_sh.minute
    return 570 <= total_minutes < 900


# ------------------------------------------------------------
# 新鲜度检查
# ------------------------------------------------------------

def _effective_max_age(source_key: str, max_age_hours: float) -> float:
    """根据是否交易时段、是否重要数据源，调整 max_age。"""
    if is_market_hour() and source_key in IMPORTANT_SOURCES:
        return min(max_age_hours, 4.0)
    return max_age_hours


def check_source(source_key: str, max_age_hours: float = 24) -> bool:
    """检查指定数据源是否在阈值内更新。

    Args:
        source_key: 数据源 key
        max_age_hours: 最大允许未更新小时数

    Returns:
        True 表示数据新鲜，False 表示过期。
    """
    data = _load_status()
    sources = data.get("sources", {})

    # 别名查找：如果传入旧 key，自动重定向到新 key
    resolved_key = _LEGACY_KEY_MAP.get(source_key, source_key)
    if resolved_key not in sources:
        logger.info("数据源 %s（解析为 %s）不存在于状态文件中，视为过期", source_key, resolved_key)
        return False

    rec = sources[resolved_key]
    status = rec.get("status", "unknown")

    if status == "success_no_new":
        logger.debug("%s: status=success_no_new（无新数据但正常），视为 fresh", resolved_key)
        return True

    if status == "skipped":
        logger.debug("%s: status=skipped（安全跳过），视为 fresh", resolved_key)
        return True

    if status == "empty":
        logger.debug("%s: status=empty（爬虫正常但无数据），视为 fresh", resolved_key)
        return True

    if status == "degraded":
        logger.debug("%s: status=degraded（降级成功），视为 fresh", resolved_key)
        return True

    if status not in ("success", "success_no_new", "skipped", "empty", "degraded"):
        logger.info("%s: status=%s，视为异常/可疑，判定为 STALE", resolved_key, status)
        return False

    last_run_str = rec.get("last_run")
    if not last_run_str:
        return False

    try:
        last_run = _parse_ts(last_run_str)
        now = datetime.now(timezone(timedelta(hours=8)))
        age = now - last_run
        age_hours = age.total_seconds() / 3600
        effective_max = _effective_max_age(resolved_key, max_age_hours)
        is_fresh = age_hours <= effective_max
        logger.debug(
            "%s: age=%.1fh, max=%.1fh (is_market_hour=%s) → %s",
            resolved_key, age_hours, effective_max, is_market_hour(),
            "FRESH" if is_fresh else "STALE",
        )
        return is_fresh
    except Exception as exc:
        logger.warning("解析 %s 的 last_run 失败: %s", resolved_key, exc)
        return False


def check_all_sources(
    required_keys: list[str] | None = None,
    max_age_hours: float = 24,
) -> tuple[bool, list[str]]:
    """批量检查多个数据源是否全部新鲜。

    Returns:
        (all_ok, stale_sources)
    """
    if required_keys is None:
        required_keys = [
            key for key in DEFAULT_SOURCES.keys()
            if not key.endswith("_legacy")
        ]
    stale = [k for k in required_keys if not check_source(k, max_age_hours)]
    return (len(stale) == 0, stale)


def get_source_display_names(source_keys: list[str]) -> list[str]:
    """返回数据源的人类可读名称。"""
    data = _load_status()
    sources = data.get("sources", {})
    names: list[str] = []
    for source_key in source_keys:
        resolved_key = _LEGACY_KEY_MAP.get(source_key, source_key)
        source_info = sources.get(resolved_key, {})
        default_info = DEFAULT_SOURCES.get(resolved_key, {})
        names.append(
            source_info.get("name")
            or default_info.get("name")
            or resolved_key
        )
    return names


# ------------------------------------------------------------
# 状态更新
# ------------------------------------------------------------

def update_crawler_status(
    source_key: str,
    status: str,
    items_crawled: int = 0,
    error: Optional[str] = None,
    last_run_at: Optional[str] = None,
    note: Optional[str] = None,
) -> None:
    """更新指定数据源的运行状态。"""
    data = _load_status()
    sources = data.setdefault("sources", {})

    if source_key not in sources:
        sources[source_key] = DEFAULT_SOURCES.get(source_key, {
            "name": source_key,
            "last_run": None,
            "status": "unknown",
            "items_crawled": 0,
            "error": None,
        }).copy()

    rec = sources[source_key]
    rec["last_run"] = last_run_at or _now_iso()
    rec["status"] = status
    rec["items_crawled"] = items_crawled
    rec["error"] = error
    if note:
        rec["note"] = note

    if "name" not in rec and source_key in DEFAULT_SOURCES:
        rec["name"] = DEFAULT_SOURCES[source_key]["name"]

    if items_crawled == 0 and status == "success" and source_key not in ZERO_ITEMS_OK_SUCCESS_SOURCES:
        logger.warning("[crawler-status] %s: items=0, possible silent failure", source_key)

    _save_status(data)
    logger.info(
        "[crawler-status] %s → %s (items=%d, error=%s)",
        source_key, status, items_crawled, error,
    )


# ------------------------------------------------------------
# 告警
# ------------------------------------------------------------

def get_staleness_reason(source_key: str) -> str:
    """返回人类可读的超时原因描述。"""
    data = _load_status()
    sources = data.get("sources", {})
    if source_key not in sources:
        return f"{source_key} 未在状态文件中登记。"

    rec = sources[source_key]
    name = rec.get("name", source_key)
    last_run_str = rec.get("last_run")
    status = rec.get("status", "unknown")

    if last_run_str:
        try:
            last_run = _parse_ts(last_run_str)
            now = datetime.now(timezone(timedelta(hours=8)))
            age = now - last_run
            age_str = f"{age.days}天{age.seconds // 3600}小时" if age.days > 0 else f"{age.seconds // 3600}小时{age.seconds % 3600 // 60}分钟"
        except Exception:
            age_str = "未知"
    else:
        age_str = "未知"

    market_note = "（交易时段，重要数据源，建议≥4h 内更新）" if (is_market_hour() and source_key in IMPORTANT_SOURCES) else ""

    if rec.get("error"):
        return f"{name}（{source_key}）上次运行出错：{rec['error']}。请检查日志。"

    if status == "unknown":
        return f"{name}（{source_key}）从未成功运行过（status={status}）。"

    return (
        f"{name}（{source_key}）上次成功更新：{last_run_str}，"
        f"距今约 {age_str}，状态={status}{market_note}。"
        f"请检查爬虫是否正常运行。"
    )


def send_staleness_alert(stale_sources: list[str]) -> None:
    """当报告因数据不新鲜而跳过/降级时，发送飞书告警。"""
    if not stale_sources:
        return

    reasons = [get_staleness_reason(k) for k in stale_sources]
    lines = [f"⚠️ **数据不新鲜告警**（{_now_iso()}）"]
    for key, reason in zip(stale_sources, reasons):
        lines.append(f"\n• **{key}**：{reason}")

    msg = "\n".join(lines)

    try:
        _send_feishu_alert(msg)
    except Exception as exc:
        logger.warning("飞书告警发送失败: %s", exc)


def _send_feishu_alert(content: str) -> None:
    """通过飞书机器人 webhook 发送告警。"""
    webhook_url = os.environ.get("FEISHU_WEBHOOK_URL", "").strip()
    if not webhook_url:
        raise RuntimeError("FEISHU_WEBHOOK_URL 环境变量未设置")

    payload = {
        "msg_type": "text",
        "content": {"text": content},
    }
    try:
        import urllib.request
        with urllib.request.urlopen(
            urllib.request.Request(
                webhook_url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            ),
            timeout=10,
        ) as resp:
            logger.info("飞书告警响应: %s", resp.read().decode())
    except Exception as exc:
        logger.error("飞书告警请求失败: %s", exc)
        raise


# ------------------------------------------------------------
# CLI
# ------------------------------------------------------------

def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    print("=" * 60)
    print("数据源就绪状态检查")
    print("=" * 60)
    data = _load_status()
    print(f"状态文件: {STATUS_FILE}")
    print(f"最后更新: {data.get('last_updated', '未知')}")
    print(f"交易时段: {is_market_hour()}")
    print()
    _STATUS_ICONS = {
        "success":       "✅",
        "success_no_new": "🔸",
        "degraded":      "⚠️",
        "empty":         "⬜",
        "skipped":       "⏭️",
        "error":         "❌",
    }
    for key, rec in data.get("sources", {}).items():
        name = rec.get("name", key)
        last_run = rec.get("last_run", "从未")
        status = rec.get("status", "unknown")
        items = rec.get("items_crawled", 0)
        icon = _STATUS_ICONS.get(status, "❓")
        print(f"  {icon} [{status:>15}] {name}")
        print(f"      上次: {last_run} | 条目: {items}")
        if status == "success_no_new":
            print(f"      备注: 爬虫正常运行但未抓取到新数据")
        elif status == "empty":
            print(f"      备注: 爬虫正常但数据源为空")
        if rec.get("error"):
            print(f"      错误: {rec['error']}")
        reason = get_staleness_reason(key)
        print(f"      原因: {reason}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
