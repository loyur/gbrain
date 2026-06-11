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
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent.parent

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
    return WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / domain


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


def generate_hot_md(domain: str, compiled_stats: dict[str, int],
                     raw_stats: dict[str, int]) -> str:
    """生成 hot.md 内容"""
    now = datetime.now(timezone(timedelta(hours=8)))
    compiled_root = _domain_root(domain) / "compiled"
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


def generate_index_md(domain: str, compiled_stats: dict[str, int]) -> str:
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
        md += f"- [[{domain}/compiled/{name}/{category_index}|{name}]]（{count}篇）\n"

    md += f"\n## 原始素材\n\n- [[{domain}/raw/|{domain_label} raw 目录]]\n"
    return md


def update_domain(domain: str, dry_run: bool = False) -> int:
    domain_root = _domain_root(domain)
    if not domain_root.exists():
        print(f"[SKIP] {domain} 域不存在: {domain_root}")
        return 0

    compiled_dir = domain_root / "compiled"
    raw_dir = domain_root / "raw"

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

    # 更新 hot.md
    hot_content = generate_hot_md(domain, compiled_stats, raw_stats)
    hot_path = domain_root / "hot.md"
    if dry_run:
        print(f"[DRY-RUN] 将写入 {hot_path} ({len(hot_content)} 字符)")
    else:
        _write_with_fallback(hot_path, hot_content)
        print(f"[WRITE] {hot_path} ({len(hot_content)} 字符)")

    # 更新 index.md
    index_content = generate_index_md(domain, compiled_stats)
    index_path = domain_root / "index.md"
    if dry_run:
        print(f"[DRY-RUN] 将写入 {index_path} ({len(index_content)} 字符)")
    else:
        _write_with_fallback(index_path, index_content)
        print(f"[WRITE] {index_path} ({len(index_content)} 字符)")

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
