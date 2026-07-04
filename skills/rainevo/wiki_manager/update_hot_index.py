"""
update_hot_index.py — 编译完成后更新 hot.md 和 index.md

适用于 ai / finance / reading 三个知识库。
每次 wiki 编译完成后调用，自动扫描 compiled 目录统计文件数，
更新 hot.md（热点速览）和 index.md（目录索引）。

调用方式：
    python3 wiki_manager/update_hot_index.py --domain finance
    
用法：
    --domain ai|finance|reading  指定知识域（必填）
    --dry-run                    只预览不写入
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .run_report import RunReport

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent.parent

_RUN_REPORTS_DIR = Path.home() / ".hermes" / "state" / "run_reports"

def _strip_provenance(path: Path) -> None:
    """macOS Sequoia+ 安全属性：移除 com.apple.provenance 以允许 Python 写入。"""
    if sys.platform != "darwin":
        return
    for attempt in range(3):
        try:
            subprocess.run(
                ["xattr", "-d", "com.apple.provenance", str(path)],
                capture_output=True, timeout=5,
            )
            result = subprocess.run(
                ["xattr", str(path)], capture_output=True, timeout=5, text=True
            )
            if "provenance" not in result.stdout:
                return
        except Exception:
            pass
        import time
        time.sleep(0.3)


def _write_with_fallback(path: Path, content: str) -> None:
    """写入文件，遇到 PermissionError 时通过 tmp+rename 绕过。"""
    _strip_provenance(path)
    try:
        path.write_text(content, encoding="utf-8")
    except PermissionError:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.rename(path)



def _domain_root(domain: str) -> Path:
    """macwiki/<domain>（compiled 根，去掉 compiled 层）。"""
    return WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macwiki" / domain


def _collect_stats(compiled_dir: Path) -> dict[str, int]:
    """扫描 compiled 目录下的子目录，返回 {子目录名: 文件数}"""
    stats: dict[str, int] = {}
    if not compiled_dir.exists():
        return stats
    for entry in sorted(compiled_dir.iterdir()):
        if entry.is_dir():
            md_count = len(list(entry.rglob("*.md")))
            if md_count > 0:
                stats[entry.name] = md_count
    return stats


def _collect_raw_stats(raw_dir: Path) -> dict[str, int]:
    """扫描 raw 根目录下的子目录"""
    stats: dict[str, int] = {}
    if not raw_dir.exists():
        return stats
    for entry in sorted(raw_dir.iterdir()):
        if entry.is_dir():
            md_count = len(list(entry.rglob("*.md")))
            if md_count > 0:
                stats[entry.name] = md_count
    return stats


def _get_recent_files(compiled_dir: Path, limit: int = 10) -> list[Path]:
    """获取最近修改的文件"""
    files = sorted(compiled_dir.rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [f for f in files if f.parent.name != "index" and not f.name.startswith("index")][:limit]


def _load_recent_reports(domain: str, limit: int = 10) -> list[dict]:
    """从 state/run_reports/ 加载该域最近 N 条 RunReport JSON。

    RunReport 文件名格式: {domain}-{timestamp}.json 或 wiki-route-{domain}-*.json。
    按文件修改时间倒序（最近编译排在前面）。
    """
    if not _RUN_REPORTS_DIR.exists():
        return []

    reports: list[dict] = []
    for f in sorted(_RUN_REPORTS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not f.is_file() or not f.name.endswith(".json"):
            continue
        # 匹配 domain 前缀：精确匹配 "finance-"、"ai-"、"reading-"
        # 以及 wiki-route-* 中间含 domain 且不含 stock_merge 的格式
        if not (f.name.startswith(f"{domain}-") or f"-{domain}-" in f.name):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(data, dict) or "run_id" not in data:
            continue
        reports.append(data)
        if len(reports) >= limit:
            break

    return reports


def _write_log(domain: str, recent_reports: list[dict]) -> None:
    """写域根 log.md —— wiki 库进化历史。

    由 build_indexes 重建基础结构（板块数/日期），本函数在编译后追加编译记录。
    这里只写编译记录段；基础结构由 build_indexes 统一生成。
    """
    domain_root = _domain_root(domain)
    log_path = domain_root / "log.md"
    # 构建进化历史正文：编译记录
    lines = [f"# {domain.upper()} 知识库进化历史", ""]
    if recent_reports:
        lines.append("## 📋 最近编译记录")
        lines.append("")
        for report_data in recent_reports:
            trigger_val = report_data.get("trigger", "unknown")
            items_val = report_data.get("compiled_items", None)
            lines.append(_format_compile_record(report_data, trigger=trigger_val, compiled_items=items_val))
            lines.append("---")
            lines.append("")
    else:
        lines.append("（暂无编译记录）")
        lines.append("")
    content = "\n".join(lines)
    _write_with_fallback(log_path, content)
    print(f"[WRITE] {log_path} ({len(content)} 字符)")


def _format_compile_record(
    report_data: dict,
    trigger: str = "unknown",
    compiled_items: list[dict] | None = None,
) -> str:
    """将单条 RunReport 格式化为 Markdown 摘要段落。

    格式参见方案文档 wiki-index-auto-update.md 示例。
    """
    run_id = report_data.get("run_id", "unknown")
    started_at = report_data.get("started_at", "")
    duration = report_data.get("duration_seconds", 0)
    compiled_count = report_data.get("compiled_count", 0)
    skipped_count = report_data.get("skipped_count", 0)
    failed_count = report_data.get("failed_count", 0)
    compiled_files = report_data.get("compiled_files", []) or []
    failed_files = report_data.get("failed_files", []) or []
    fallback_summary = report_data.get("fallback_summary", {}) or {}
    trigger_field = report_data.get("trigger", trigger) or trigger

    # 解析时间戳 -> CST
    ts_str = started_at
    label = run_id
    try:
        if started_at:
            dt = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            dt_cst = dt.astimezone(timezone(timedelta(hours=8)))
            ts_str = dt_cst.strftime("%Y-%m-%d %H:%M CST")
    except (ValueError, TypeError):
        pass

    # LLM provider 成功率字符串
    llm_parts: list[str] = []
    by_provider = fallback_summary.get("by_provider", {}) or {}
    for pname, pdata in by_provider.items():
        sr = pdata.get("success_rate", 0)
        llm_parts.append(f"{pname}: {sr * 100:.0f}%")
    llm_str = ", ".join(llm_parts) if llm_parts else "N/A"

    md = ""
    trigger_badge = f" `[{trigger_field}]`" if trigger_field != "unknown" else ""
    md += f"### {ts_str} · `{run_id}`{trigger_badge}\n\n"
    md += "| 指标 | 值 |\n"
    md += "|------|------|\n"
    md += f"| 耗时 | {duration:.1f}s |\n"
    md += f"| 编译 | {compiled_count} |\n"
    md += f"| 跳过 | {skipped_count} |\n"
    md += f"| 失败 | {failed_count} |\n"
    md += f"| LLM | {llm_str} |\n"
    md += "\n"

    if compiled_files:
        md += "**更新页面**：\n"
        # 取相对路径（已相对 finance/compiled/xxx）
        # compiled_files 中的路径类似 "finance/compiled/个股分析/xxx.md"
        for fp in compiled_files[:20]:  # 最多显示 20 条
            md += f"- `{fp}`\n"
        if len(compiled_files) > 20:
            md += f"- ...（共 {len(compiled_files)} 页）\n"
        md += "\n"

    if compiled_items:
        classified = _classify_items(compiled_items)
        parts = []
        if classified["new"]:
            parts.append(f"🆕 新增 {len(classified['new'])} 页")
        if classified["modified"]:
            parts.append(f"📝 更新 {len(classified['modified'])} 页")
        if classified["skipped"]:
            parts.append(f"⏭ 跳过 {len(classified['skipped'])} 页")
        if classified["failed"]:
            parts.append(f"❌ 失败 {len(classified['failed'])} 页")
        if parts:
            md += "**分类**：" + "，".join(parts) + "\n\n"
            for group_name, group_label in [("new", "🆕 新增"), ("modified", "📝 更新")]:
                items = classified[group_name]
                if items:
                    md += f"**{group_label}**：\n"
                    for fp in items[:10]:
                        md += f"- `{fp}`\n"
                    if len(items) > 10:
                        md += f"- ...（共 {len(items)} 项）\n"
                    md += "\n"

    if failed_files:
        md += "**失败/跳过项**：\n"
        for ff in failed_files:
            path = ff.get("path", "?")
            err = ff.get("error", "?")
            md += f"- `{path}` → 失败：{err[:80]}\n"
        md += "\n"

    return md


def generate_hot_md(domain: str, compiled_stats: dict[str, int],
                     raw_stats: dict[str, int]) -> str:
    """生成 hot.md 内容"""
    now = datetime.now(timezone(timedelta(hours=8)))
    compiled_root = _domain_root(domain)
    total_compiled = sum(compiled_stats.values())
    total_raw = sum(raw_stats.values())

    domain_label = {"ai": "AI", "finance": "金融", "reading": "阅读"}.get(domain, domain.upper())

    md = f"""---
type: meta
title: " 🔥 Hot Cache — {domain_label}域"
updated: {now.strftime('%Y-%m-%dT%H:%M:%S%z')}
generated_by: wiki_compile
---

# 🔥 Hot Cache — {domain_label}域

> 更新于 {now.strftime('%Y-%m-%d %H:%M')} CST | compiled {total_compiled} 页面, raw {total_raw} 页面

## 📂 compiled 子目录

| 子目录 | 文件数 |
|---|---|
"""
    for name, count in compiled_stats.items():
        md += f"| {name} | {count} |\n"

    if raw_stats:
        md += "\n## 📂 raw 子目录\n\n| 子目录 | 文件数 |\n|---|---|\n"
        for name, count in raw_stats.items():
            md += f"| {name} | {count} |\n"

    recent_files = _get_recent_files(compiled_root)
    if recent_files:
        md += "\n## 🔄 最近更新\n\n"
        for f in recent_files:
            rel = f.relative_to(WORKSPACE_ROOT)
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone(timedelta(hours=8)))
            md += f"- `{rel}` ({mtime.strftime('%m-%d %H:%M')})\n"

    md += f"\n## 🔗 索引\n\n- [[{domain}/DIRECTORY.md|{domain_label} 目录说明]]\n"
    return md


def generate_index_md(
    domain: str,
    compiled_stats: dict[str, int],
    recent_reports: list[dict] | None = None,
) -> str:
    """生成 index.md 内容"""
    now = datetime.now(timezone(timedelta(hours=8)))
    domain_label = {"ai": "AI", "finance": "金融", "reading": "阅读"}.get(domain, domain.upper())

    md = f"""---
title: "{domain_label.upper()} 知识库索引"
type: "index"
domain: "{domain}"
created: "{now.strftime('%Y-%m-%d')}"
updated: "{now.strftime('%Y-%m-%d')}"
status: "published"
generated_by: "wiki_compile"
---
# {domain_label.upper()} 知识库索引

## 编译板块

"""
    for name, count in compiled_stats.items():
        category_index = "README.md" if domain == "finance" else "index.md"
        md += f"- [[{name}/{category_index}|{name}]]（{count}篇）\n"

    md += f"\n## 原始素材\n\n原始文档存放在独立的 `macraw/{domain}/raw/` 目录（不在本 vault 内）。\n"

    # 追加最近编译记录：优先使用传入的 recent_reports（当次编译实时数据）
    if recent_reports is None:
        recent_reports = _load_recent_reports(domain, limit=10)
    if recent_reports:
        md += "\n## 📋 最近编译记录\n\n"
        for report_data in recent_reports:
            trigger_val = report_data.get("trigger", "unknown")
            items_val = report_data.get("compiled_items", None)
            md += _format_compile_record(report_data, trigger=trigger_val, compiled_items=items_val)
            md += "---\n\n"

    return md


def _classify_items(items: list[dict]) -> dict[str, list[str]]:
    """将 compiled_items 分为 new/modified/skipped/failed 四组。"""
    new: list[str] = []
    modified: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []
    for item in items or []:
        if item.get("error"):
            failed.append(str(item.get("compiled") or item.get("raw") or "?"))
        elif item.get("skipped"):
            skipped.append(str(item.get("compiled") or item.get("raw") or "?"))
        elif item.get("is_new"):
            new.append(str(item.get("compiled") or "?"))
        else:
            modified.append(str(item.get("compiled") or "?"))
    return {"new": new, "modified": modified, "skipped": skipped, "failed": failed}


def update_domain(
    domain: str,
    dry_run: bool = False,
    run_report: RunReport | None = None,
    compile_trigger: str = "unknown",
    compiled_items: list[dict] | None = None,
) -> int:
    domain_root = _domain_root(domain)
    if not domain_root.exists():
        print(f"[SKIP] {domain} 域不存在: {domain_root}")
        return 0

    compiled_dir = domain_root  # macwiki/<domain>（compiled 层已去除）
    raw_dir = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "macraw" / domain / "raw"

    if not compiled_dir.exists():
        print(f"[SKIP] {domain} compiled 目录不存在")
        return 0

    compiled_stats = _collect_stats(compiled_dir)
    raw_stats = _collect_raw_stats(raw_dir) if raw_dir.exists() else {}

    if not compiled_stats:
        print(f"[SKIP] {domain} compiled 为空")
        return 0

    total = sum(compiled_stats.values())
    print(f"[INFO] {domain}: compiled {total} pages in {len(compiled_stats)} dirs")

    # hot.md 已废弃；index.md 由 maintenance.build_indexes 统一生成（含目录冻结声明 + raw/compiled 清单）
    from .maintenance import build_indexes
    from ._shared import get_domain_config
    build_indexes(get_domain_config(domain))
    index_path = domain_root / "index.md"
    print(f"[WRITE] {index_path} (via build_indexes)")

    # 记录当次编译到 log.md（wiki 库进化历史）
    # 注意：build_indexes() 会把 log.md 重写成空模板，因此必须调用 _write_log()
    # 来恢复历史编译记录（取最近 9 条 + 当前条目，全量重写，有界不膨胀）。
    # 即使本次没有新 run_report（如 recompile_promote），也要用磁盘历史重写 log，
    # 否则 log.md 会停留在 build_indexes 写入的空模板，造成编译历史丢失。
    recent_entry: dict | None = None
    if run_report is not None:
        report_dict = run_report.to_dict()
        report_dict["trigger"] = compile_trigger
        report_dict["compiled_items"] = compiled_items or []
        recent_entry = report_dict
    if not dry_run:
        all_reports = _load_recent_reports(domain, limit=9)
        if recent_entry:
            all_reports = [recent_entry] + all_reports
        _write_log(domain, all_reports)

    return 1


def main():
    parser = argparse.ArgumentParser(description="更新知识库 hot.md 和 index.md")
    parser.add_argument("--domain", choices=["ai", "finance", "reading", "all"],
                        default="all", help="知识域，默认 all 更新所有")
    parser.add_argument("--dry-run", action="store_true", help="仅预览不写入")
    args = parser.parse_args()

    domains = ["ai", "finance", "reading"] if args.domain == "all" else [args.domain]
    updated = 0
    for domain in domains:
        updated += update_domain(domain, args.dry_run)

    if updated > 0:
        print(f"\n✅ 已更新 {updated} 个知识域的 hot/index 文件")
    else:
        print("\n⚠️ 无需更新")


if __name__ == "__main__":
    main()
