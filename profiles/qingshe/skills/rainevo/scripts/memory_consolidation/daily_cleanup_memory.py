#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
daily_cleanup_memory.py — memory/ 目录日清理脚本

功能：按子目录设定保留期，对超期文件进行归档或删除。

用法：
    python3 skills/rainevo/scripts/memory_consolidation/daily_cleanup_memory.py [--dry-run] [--force]

作者：项羽（实现）| 白起（设计）
日期：2026-04-25
"""

import argparse
import datetime
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Optional

# ── 配置 ──────────────────────────────────────────────────────────────
WORKSPACE = Path("/Users/loyuruan/.hermes/workspace")

# 保留策略：子目录（相对于 WORKSPACE）→ {days: 保留天数, action: "archive"|"delete"}
POLICIES = {
    "memory/daily":           {"days": 30, "action": "archive"},
    "memory/debate/backfill": {"days": 7,  "action": "delete"},
    "memory/debate/results":  {"days": 90, "action": "archive"},
    "memory/dreaming":        {"days": 14, "action": "archive"},
    "memory/sessions":        {"days": 30, "action": "delete"},
    "logs":                   {"days": 7,  "action": "delete"},
    "memory/topic":           {"days": 14, "action": "archive"},
}

# 排除目录（不递归处理）
EXCLUDED_DIRS = {
    "memory/archive",
    "skills/rainevo/memory/MacClaw",
    "memory/knowledge",
    "memory/learning",
    "memory/reviews",
    "memory/tasks",
}

# 日期正则：匹配 YYYY-MM-DD 或 YYYYMMDD
DATE_PATTERNS = [
    re.compile(r"(\d{4})-(\d{2})-(\d{2})"),
    re.compile(r"(\d{4})(\d{2})(\d{2})"),
]

# ── 工具函数 ──────────────────────────────────────────────────────────

def log(msg: str) -> None:
    """统一日志格式：级别 [时间] 内容"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[INFO] [{now}] {msg}")


def extract_date_from_filename(filename: str) -> Optional[datetime.date]:
    """从文件名提取日期，优先 YYYY-MM-DD，其次 YYYYMMDD。"""
    for pattern in DATE_PATTERNS:
        m = pattern.search(filename)
        if m:
            try:
                return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    return None


def get_file_date(filepath: Path) -> datetime.date:
    """获取文件日期：优先文件名，其次 mtime。"""
    date = extract_date_from_filename(filepath.name)
    if date:
        return date
    mtime = os.path.getmtime(filepath)
    return datetime.datetime.fromtimestamp(mtime).date()


def is_excluded(rel_path: Path) -> bool:
    """检查路径是否在排除列表中。"""
    path_str = str(rel_path).replace("\\", "/")
    for excluded in EXCLUDED_DIRS:
        if path_str == excluded or path_str.startswith(excluded + "/"):
            return True
    return False


def archive_file(src: Path, dest: Path, dry_run: bool) -> None:
    """归档文件：若目标已存在则重命名。"""
    if dry_run:
        log(f"{src.relative_to(WORKSPACE)} → 将归档到 {dest.relative_to(WORKSPACE)}")
        return

    dest.parent.mkdir(parents=True, exist_ok=True)

    final_dest = dest
    if dest.exists():
        timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        stem = dest.stem
        suffix = dest.suffix
        final_dest = dest.parent / f"{stem}_{timestamp}{suffix}"
        log(f"目标已存在，重命名为 {final_dest.name}")

    shutil.move(str(src), str(final_dest))
    log(f"{src.relative_to(WORKSPACE)} → 已归档到 {final_dest.relative_to(WORKSPACE)}")


def delete_file(filepath: Path, dry_run: bool) -> None:
    """删除文件。"""
    rel = filepath.relative_to(WORKSPACE)
    if dry_run:
        log(f"{rel} → 将删除")
        return
    filepath.unlink()
    log(f"{rel} → 已删除")


def remove_empty_dirs(root: Path, dry_run: bool) -> None:
    """清理空目录（保留 archive/ 根目录）。"""
    removed = []
    # 自底向上遍历
    for dirpath, dirnames, filenames in os.walk(str(root), topdown=False):
        dpath = Path(dirpath)
        # 跳过 archive 根目录及其子目录
        archive_root = WORKSPACE / "memory" / "archive"
        if dpath == archive_root or str(dpath).startswith(str(archive_root) + os.sep):
            continue
        try:
            # 若目录为空则删除
            if dpath.exists() and not any(dpath.iterdir()):
                if not dry_run:
                    dpath.rmdir()
                removed.append(dpath.relative_to(WORKSPACE))
        except OSError:
            pass

    if removed and not dry_run:
        for r in removed:
            log(f"空目录已删除: {r}")


# ── 主逻辑 ────────────────────────────────────────────────────────────

def process_policy(rel_dir: str, policy: dict, today: datetime.date, dry_run: bool) -> int:
    """处理单个策略，返回处理的文件数。"""
    src_dir = WORKSPACE / rel_dir
    if not src_dir.exists():
        return 0

    days = policy["days"]
    action = policy["action"]
    cutoff = today - datetime.timedelta(days=days)
    count = 0

    # 遍历目录下所有文件（递归处理 dreaming 的子目录）
    for filepath in src_dir.rglob("*"):
        if not filepath.is_file():
            continue

        rel_path = filepath.relative_to(WORKSPACE)

        # 排除检查
        if is_excluded(rel_path):
            continue

        # 日期判定
        file_date = get_file_date(filepath)
        if file_date > cutoff:
            continue

        count += 1

        if action == "archive":
            # 归档目标：memory/archive/{子目录}/{文件名}
            # 保持 dreaming 等子目录结构
            sub_rel = filepath.relative_to(src_dir)
            dest = WORKSPACE / "memory" / "archive" / rel_dir / sub_rel
            archive_file(filepath, dest, dry_run)
        else:
            delete_file(filepath, dry_run)

    return count


def main() -> int:
    parser = argparse.ArgumentParser(description="memory/ 目录日清理脚本")
    parser.add_argument("--dry-run", action="store_true", help="仅输出待处理清单，不执行")
    parser.add_argument("--force", action="store_true", help="跳过确认直接执行")
    args = parser.parse_args()

    today = datetime.date.today()
    dry_run = args.dry_run
    force = args.force

    # 统计待处理文件
    total_files = 0
    preview = []
    for rel_dir, policy in POLICIES.items():
        src_dir = WORKSPACE / rel_dir
        if not src_dir.exists():
            continue
        days = policy["days"]
        cutoff = today - datetime.timedelta(days=days)
        action = policy["action"]
        for filepath in src_dir.rglob("*"):
            if not filepath.is_file():
                continue
            rel_path = filepath.relative_to(WORKSPACE)
            if is_excluded(rel_path):
                continue
            file_date = get_file_date(filepath)
            if file_date > cutoff:
                continue
            total_files += 1
            preview.append((rel_path, file_date, days, action))

    if total_files == 0:
        log("没有需要清理的文件。")
        return 0

    # 预览输出
    log(f"发现 {total_files} 个待处理文件：")
    for rel_path, file_date, days, action in preview:
        action_str = "归档" if action == "archive" else "删除"
        log(f"  {rel_path} (日期: {file_date}) → 超过{days}天，将{action_str}")

    if dry_run:
        log("--dry-run 模式，未执行任何操作。")
        return 0

    # 确认
    if not force:
        try:
            confirm = input(f"\n确认执行清理？({total_files} 个文件) [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirm = "n"
        if confirm not in ("y", "yes"):
            log("用户取消，未执行任何操作。")
            return 0

    # 执行清理
    log("开始执行清理...")
    for rel_dir, policy in POLICIES.items():
        process_policy(rel_dir, policy, today, dry_run=False)

    # 清理空目录
    for rel_dir in POLICIES.keys():
        src_dir = WORKSPACE / rel_dir
        if src_dir.exists():
            remove_empty_dirs(src_dir, dry_run=False)

    log("清理完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
