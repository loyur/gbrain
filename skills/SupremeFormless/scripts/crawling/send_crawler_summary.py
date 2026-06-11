#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内容爬虫跑完后，爬取各 crawler 日志，通过 Hermes 飞书通道推送摘要。

在 run_all.sh 的 print_summary 之后调用。

用法
----
    # 每跑完一个爬虫，调用一次 --label 记录
    python3 send_crawler_summary.py --label zsxq --status success --duration 42 --log /path/to/log
    python3 send_crawler_summary.py --label jiuyan --status success --duration 15 --log /path/to/log
    ...
    # 最后调用 --send，汇总推送飞书
    python3 send_crawler_summary.py --send
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("crawler_summary")

SUMMARIES: list[dict[str, Any]] = []

# 主公的飞书 open_id —— 通过 Hermes 飞书通道推送
FEISHU_TARGET = "user:ou_8968f16286b54723a71566fe6fc701a5"
HERMES_MESSAGE_CLI = os.environ.get("HERMES_MESSAGE_CLI", "/opt/homebrew/bin/hermes")

# 状态文件，用于跨进程保存 summary 记录
_STATE_DIR = Path("/tmp/hermes_crawler_summary")
_STATE_FILE = _STATE_DIR / "pending_summaries.json"
SUCCESS_STATUSES = {"success", "success_no_new", "ok", "degraded", "empty"}
SKIPPED_STATUSES = {"skipped"}


def _load_state() -> list[dict]:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return []


def _save_state(data: list[dict]) -> None:
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")


def _clear_state() -> None:
    if _STATE_FILE.exists():
        _STATE_FILE.unlink(missing_ok=True)


def parse_slot() -> str:
    """通过当前时间来推断时段名。"""
    h = datetime.now().hour
    if h < 7:
        return "午夜"
    if h < 11:
        return "早间"
    if h < 13:
        return "午间"
    if h < 15:
        return "盘中"
    if h < 18:
        return "盘后"
    return "晚间"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Send crawler summary to Feishu via Hermes")
    parser.add_argument("--label", help="Crawler label (e.g. zsxq, jiuyan)")
    parser.add_argument("--status", help="Status string (success / exit=N / skipped)")
    parser.add_argument("--duration", help="Duration in seconds")
    parser.add_argument("--log", help="Path to crawler log file")
    parser.add_argument("--send", action="store_true", help="Finalize and send summary")
    parser.add_argument("--emergency", action="store_true", help="Send emergency summary (used on signal interruption)")
    parser.add_argument("--completed", help="Comma-separated list of completed crawler labels")
    parser.add_argument("--failed", help="Comma-separated list of failed crawler labels")
    parser.add_argument("--error", help="Error description for emergency summary")
    return parser.parse_args()


def extract_items(log_path: str) -> dict[str, Any]:
    """从单个爬虫日志中提取关键数字。"""
    items: dict[str, Any] = {"crawled": 0, "saved": 0, "failed": 0, "status": "unknown"}
    if not log_path or not os.path.isfile(log_path):
        return items
    try:
        text = open(log_path, encoding="utf-8", errors="replace").read()
    except OSError:
        return items

    # 解析日志中的 JSON 汇总。部分 crawler 输出 pretty JSON，不能按单行处理。
    for data in _iter_json_objects(text):
        _merge_json_summary(items, data)

    # fallback: 如果没解析到 JSON，用正则提取
    if not items["crawled"]:
        m = re.search(r"crawled[=:]\s*(\d+)", text)
        if m:
            items["crawled"] = int(m.group(1))
    if not items["saved"]:
        m = re.search(r"saved[=:]\s*(\d+)", text)
        if m:
            items["saved"] = int(m.group(1))
    if not items["saved"]:
        m = re.search(r"items_saved[=:]*\s*(\d+)", text)
        if m:
            items["saved"] = int(m.group(1))

    return items


def _iter_json_objects(text: str) -> list[dict[str, Any]]:
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    pos = 0
    while True:
        start = text.find("{", pos)
        if start < 0:
            break
        try:
            data, end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(data, dict):
            objects.append(data)
        pos = start + max(end, 1)
    return objects


def _merge_json_summary(items: dict[str, Any], data: dict[str, Any]) -> None:
    status = data.get("status")
    if isinstance(status, str) and status:
        items["status"] = status

    crawled = _summary_count(
        data.get("items_crawled")
        or data.get("items_found")
        or data.get("crawled")
        or data.get("fetched")
        or 0
    )
    saved = _summary_count(
        data.get("items_saved")
        or data.get("saved")
        or data.get("written")
        or data.get("forwarded")
        or data.get("new")
        or 0
    )
    failed = _summary_count(data.get("items_failed") or data.get("failed") or 0)

    # forward_zsjx 输出嵌套汇总：{"zsxq": {...}, "jiuyan": {...}}。
    nested = [v for v in data.values() if isinstance(v, dict)]
    if nested:
        crawled += sum(
            _summary_count(v.get("items_crawled") or v.get("items_found") or v.get("fetched") or v.get("crawled") or 0)
            for v in nested
        )
        saved += sum(
            _summary_count(v.get("items_saved") or v.get("forwarded") or v.get("saved") or v.get("written") or 0)
            for v in nested
        )
        failed += sum(_summary_count(v.get("items_failed") or v.get("failed") or 0) for v in nested)

    items["crawled"] = max(int(items.get("crawled") or 0), crawled)
    items["saved"] = max(int(items.get("saved") or 0), saved)
    items["failed"] = max(int(items.get("failed") or 0), failed)


def _summary_count(value: Any) -> int:
    if isinstance(value, dict):
        return sum(_summary_count(v) for v in value.values())
    if isinstance(value, (list, tuple, set)):
        return sum(_summary_count(v) for v in value)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def build_summary_text(summaries: list[dict]) -> str:
    """构建飞书消息文本。"""
    slot = parse_slot()
    today = datetime.now().strftime("%Y-%m-%d")
    lines: list[str] = [f"📡 内容爬虫摘要 — {today} {slot}"]
    lines.append("")

    total_crawled = 0
    total_saved = 0
    failures = 0

    for s in summaries:
        label = s.get("label", "?")
        status = s.get("status", "unknown")
        duration = s.get("duration", "0")
        items = s.get("items", {})
        crawled = items.get("crawled", 0) or 0
        saved = items.get("saved", 0) or 0
        total_crawled += crawled
        total_saved += saved

        if status in SUCCESS_STATUSES:
            icon = "✅"
        elif status in SKIPPED_STATUSES:
            icon = "⏭️"
        else:
            icon = "❌"
        status_str = f"{icon} {status}"
        line = f"  {label:20s} {status_str:12s} {duration:>4s}s  crawled={crawled} saved={saved}"
        lines.append(line)

        if status not in SUCCESS_STATUSES and status not in SKIPPED_STATUSES:
            failures += 1

    lines.append("")
    if failures:
        lines.append(f"⚠️  {failures} 个子任务失败")
    else:
        lines.append(f"✅ 全部 {len(summaries)} 个子任务完成")

    lines.append(f"📊 共获取 {total_crawled} 条，新增 {total_saved} 条")
    return "\n".join(lines)


def send_via_hermes(text: str) -> bool:
    """通过 Hermes CLI 发送飞书消息。"""
    try:
        proc = subprocess.run(
            [
                HERMES_MESSAGE_CLI, "message", "send",
                "--channel", "feishu",
                "--target", FEISHU_TARGET,
                "--message", text,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        logger.info("hermes send rc=%d stderr=%s", proc.returncode, proc.stderr.strip())
        return proc.returncode == 0
    except subprocess.TimeoutExpired:
        logger.error("hermes send timed out")
        return False
    except FileNotFoundError:
        logger.error("hermes CLI not found at %s", HERMES_MESSAGE_CLI)
        return False
    except Exception as exc:
        logger.exception("hermes send failed: %s", exc)
        return False


def build_emergency_message(completed: str, failed: str, error: str) -> str:
    """Build an emergency summary message for Feishu."""
    slot = parse_slot()
    today = datetime.now().strftime("%Y-%m-%d")
    lines: list[str] = [f"⚠️ 紧急摘要（被中断）— {today} {slot}"]
    lines.append("")
    lines.append(f"🔴 原因：{error}")
    lines.append("")

    completed_list = [c.strip() for c in completed.split(",") if c.strip()]
    failed_list = [f.strip() for f in failed.split(",") if f.strip()]

    if completed_list:
        lines.append(f"✅ 已完成 ({len(completed_list)}): {', '.join(completed_list)}")
    if failed_list:
        lines.append(f"❌ 失败/未完成 ({len(failed_list)}): {', '.join(failed_list)}")
    if not completed_list and not failed_list:
        lines.append("ℹ️  无完成或失败记录（所有任务可能还在排队中）")

    lines.append("")
    lines.append("⚠️ 爬虫进程因外部信号被中断，部分数据可能缺失。后续时段爬虫将自动补齐。")
    return "\n".join(lines)


def main() -> int:
    args = parse_args()

    if args.emergency:
        # 紧急模式：直接构建摘要并推送飞书
        text = build_emergency_message(
            completed=args.completed or "",
            failed=args.failed or "",
            error=args.error or "unknown signal",
        )
        logger.warning("emergency summary triggered: %s", args.error)
        ok = send_via_hermes(text)
        if ok:
            _clear_state()
            print(json.dumps({"status": "ok", "message": "emergency summary sent"}, ensure_ascii=False))
            return 0
        else:
            print(json.dumps({"status": "error", "message": "emergency send failed"}, ensure_ascii=False))
            return 1

    if args.label and not args.send:
        # 记录单个子任务结果 → 写到状态文件
        item = {
            "label": args.label,
            "status": args.status or "unknown",
            "duration": args.duration or "0",
            "log": args.log or "",
            "items": extract_items(args.log) if args.log else {},
        }
        pending = _load_state()
        pending.append(item)
        _save_state(pending)
        logger.info("recorded %s: %s", args.label, args.status)
        print(json.dumps({"status": "recorded", "label": args.label}, ensure_ascii=False))
        return 0

    if args.send:
        # 收集所有记录 → 构建摘要 → 推送 → 清理状态
        pending = _load_state()
        if not pending:
            logger.warning("no pending summaries to send")
            print(json.dumps({"status": "skipped", "reason": "no_data"}, ensure_ascii=False))
            return 0

        # 如果状态文件中没有，但从 SUMMARIES 内存有数据，则用内存的
        summaries = pending or SUMMARIES
        text = build_summary_text(summaries)
        ok = send_via_hermes(text)
        if ok:
            _clear_state()
            logger.info("summary sent successfully")
            print(json.dumps({"status": "ok", "message": "summary sent"}, ensure_ascii=False))
            return 0
        else:
            logger.error("failed to send summary via hermes")
            print(json.dumps({"status": "error", "message": "send failed"}, ensure_ascii=False))
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
