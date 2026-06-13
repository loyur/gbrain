#!/usr/bin/env python3
"""
scripts/audit_crystallization_coverage.py — 只读审计脚本

检测最近 N 个 commits 中是否有 Rainevo crystallize 关联。
Rainevo 侧通过模糊 recall 判断 commit 是否已被结晶覆盖。

用法:
  python3 scripts/audit_crystallization_coverage.py
  python3 scripts/audit_crystallization_coverage.py --since 2026-06-12
  python3 scripts/audit_crystallization_coverage.py --since 2026-06-13 --json
  python3 scripts/audit_crystallization_coverage.py --limit 50

输出:
  默认: 人类可读摘要
  --json: JSON 结构
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import date, datetime


def git_log(since: str, limit: int) -> list[dict]:
    """获取 git commit 列表"""
    cmd = [
        "git", "log",
        f"--since={since}",
        f"--max-count={limit}",
        "--format=%H||%s||%ci",
        "--no-merges",
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=__file__ and None,  # 用系统 cwd
    )
    if result.returncode != 0:
        print(f"WARN: git log failed: {result.stderr.strip()}", file=sys.stderr)
        return []

    commits = []
    for line in result.stdout.strip().split("\n"):
        if not line.strip():
            continue
        parts = line.split("||", 2)
        if len(parts) != 3:
            continue
        sha, message, ci_time = parts
        # 提取日期部分
        commit_date = ci_time.split(" ")[0] if " " in ci_time else ci_time[:10]
        commits.append({
            "sha": sha[:7],
            "full_sha": sha,
            "message": message.strip(),
            "date": commit_date,
            "ci_time": ci_time,
        })
    return commits


def query_recall(query: str) -> bool:
    """通过 Rainevo recall 检查是否已有结晶关联，返回 True 表示有匹配"""
    safe_query = query.strip()
    if not safe_query:
        return False

    recall_cmd = [
        sys.executable, "-m", "skills.rainevo.cli", "recall", safe_query,
    ]

    try:
        result = subprocess.run(
            recall_cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        print(f"  WARN: recall timeout for '{safe_query[:40]}...'", file=sys.stderr)
        return False
    except FileNotFoundError:
        # skills.rainevo.cli 可能不存在或模块未安装
        print(f"  WARN: skills.rainevo.cli not available", file=sys.stderr)
        return False

    stdout = result.stdout.strip()
    stderr = result.stderr.strip()

    # 判断是否有实质结果
    # recall 输出格式通常是 YAML 或 text，包含 crystallize 字段
    if not stdout:
        if stderr and "error" in stderr.lower():
            print(f"  WARN: recall error: {stderr[:120]}", file=sys.stderr)
        return False

    # 检查输出中是否有实质内容
    # crystallize 通常有 task / verdict / conclusions 字段
    keywords = ["task:", "verdict:", "conclusions:", "crystallize"]
    has_content = any(kw in stdout.lower() for kw in keywords)

    # 如果输出只有几行无意义内容，也认为无匹配
    if not has_content and len(stdout.split("\n")) < 3:
        return False

    return has_content


RECALL_UNAVAILABLE = False


def is_recall_available() -> bool:
    """检查 Rainevo recall 是否可用"""
    global RECALL_UNAVAILABLE
    if RECALL_UNAVAILABLE:
        return False
    try:
        result = subprocess.run(
            [sys.executable, "-m", "skills.rainevo.cli", "recall", "ping"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        stdout = result.stdout.strip()
        stderr = result.stderr.strip()
        if "No brain configured" in stdout or "No brain configured" in stderr:
            RECALL_UNAVAILABLE = True
            return False
        # 也检查是否有模块找不到
        if result.returncode != 0 and "No module" in stderr:
            RECALL_UNAVAILABLE = True
            return False
        return True
    except (subprocess.TimeoutExpired, FileNotFoundError):
        RECALL_UNAVAILABLE = True
        return False


def check_pending_fusion_writes(sha: str, message: str) -> bool:
    """Fallback: 检查 pending_fusion_write.jsonl 中是否已有 commit SHA 或 message 匹配"""
    import os

    # 多个可能的路径
    pending_paths = [
        os.path.expanduser("~/.hermes/state/rainevo/pending_fusion_write.jsonl"),
        os.path.join(os.path.dirname(__file__) or ".", "..", "state/rainevo/pending_fusion_write.jsonl"),
    ]

    for path in pending_paths:
        resolved = os.path.abspath(path)
        if not os.path.isfile(resolved):
            continue
        try:
            with open(resolved, "r") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    text = ""
                    if "text" in entry:
                        text = entry["text"]
                    elif "atoms" in entry:
                        text = ";".join(
                            a.get("content", "") for a in entry["atoms"]
                        )
                    elif "task" in entry:
                        text = entry["task"]
                    # 检查 SHA
                    if sha in text:
                        return True
                    # 检查 message 关键词
                    if message and message in text:
                        return True
                    # 检查 message 的前几个关键词
                    msg_keywords = [
                        w for w in message.split()
                        if len(w) > 4 and not w.startswith("(") and not w.endswith(")")
                    ]
                    for kw in msg_keywords[:3]:
                        if kw in text:
                            return True
        except OSError:
            continue
    return False


def check_commit_crystallized(commit: dict) -> bool:
    """检查单个 commit 是否已被结晶

    使用双重匹配: commit SHA + commit message 关键词。
    Rainevo recall 不可用时 fallback 到 pending_fusion_write.jsonl 扫描。
    """
    sha = commit["sha"]
    full_sha = commit["full_sha"]
    msg = commit["message"]

    # 判断 recall 是否可用
    recall_ok = is_recall_available()

    if recall_ok:
        # 策略 1: 用 SHA 前 7 位查
        if query_recall(sha):
            return True

        # 策略 2: 用完整 SHA 查
        if full_sha:
            if query_recall(full_sha):
                return True

        # 策略 3: 提取 commit message 关键词（前 3 个有意义的词）
        words = msg.split()
        meaningful = [w for w in words if len(w) > 2 and not w.startswith("(") and not w.endswith(")")]
        for chunk_size in [3, 5]:
            keywords = meaningful[:chunk_size]
            if keywords and query_recall(" ".join(keywords)):
                return True

        # 策略 4: 用 commit message 完整前 50 字符
        short_msg = msg[:50]
        if len(short_msg) > 10:
            if query_recall(short_msg):
                return True

        return False
    else:
        # Fallback: 检查 pending_fusion_write.jsonl
        return check_pending_fusion_writes(sha, msg)


def audit(since: str, limit: int, json_output: bool) -> int:
    """执行审计并输出结果"""
    # 1. 获取 commits
    commits = git_log(since, limit)
    if not commits:
        print(f"No commits found since {since}")
        return 0

    # 2. 检查每个 commit
    checked = []
    for c in commits:
        crystallized = check_commit_crystallized(c)
        checked.append({
            "sha": c["sha"],
            "message": c["message"],
            "date": c["date"],
            "crystallized": crystallized,
        })

    # 3. 统计
    total = len(checked)
    covered = sum(1 for c in checked if c["crystallized"])
    missing = total - covered
    missing_commits = [c["sha"] for c in checked if not c["crystallized"]]

    result = {
        "checked_commits": checked,
        "total": total,
        "covered": covered,
        "missing": missing,
        "missing_commits": missing_commits,
    }

    # 4. 输出
    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Crystallization Coverage Audit (since={since}, limit={limit})")
        print(f"{'='*60}")
        print(f"Total commits:  {total}")
        print(f"Crystallized:   {covered}")
        print(f"Missing:        {missing}")
        if missing_commits:
            print(f"\nMissing commits:")
            for c in checked:
                if not c["crystallized"]:
                    print(f"  {c['sha']}  {c['message'][:72]}")
        print()
        coverage_pct = (covered / total * 100) if total > 0 else 0
        print(f"Coverage: {covered}/{total} ({coverage_pct:.0f}%)")
        if coverage_pct >= 100:
            print("✓ All commits crystallized.")
        else:
            print(f"✗ {missing} commit(s) missing crystallization.")

    return missing


def main():
    parser = argparse.ArgumentParser(
        description="Audit crystallization coverage for recent commits",
    )
    today = date.today().isoformat()
    parser.add_argument(
        "--since",
        default=today,
        help=f"Git since filter (default: {today})",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output JSON format",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Max commits to check (default: 20)",
    )
    args = parser.parse_args()

    missing_count = audit(args.since, args.limit, args.json)
    if missing_count > 0:
        sys.exit(0 if args.json else 1)

    sys.exit(0)


if __name__ == "__main__":
    main()
