#!/usr/bin/env python3
"""
harness_evolution_analysis.py

白起周度 Harness 进化分析脚本。
读取 state/harness_manifests/ 下的所有 Manifest 和 state/rainevo/skill_suggestions.jsonl，
分析失败模式分布、未验证 Manifest、技能建议状态，输出周度分析报告。

用法:
    python3 scripts/harness_evolution_analysis.py [--dry-run]
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 路径常量
# ---------------------------------------------------------------------------
WORKSPACE = Path("/Users/loyuruan/.hermes")
MANIFESTS_DIR = WORKSPACE / "state" / "harness_manifests"
SKILL_SUGGESTIONS_FILE = WORKSPACE / "state" / "rainevo" / "skill_suggestions.jsonl"
OUTPUT_DIR = WORKSPACE / "state" / "harness_evolution"

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def parse_iso_timestamp(ts: str) -> datetime:
    """解析 ISO 格式时间戳，兼容带 Z 和不带 Z 的情况。"""
    ts = ts.replace("Z", "+00:00")
    return datetime.fromisoformat(ts)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """加载 JSONL 文件，跳过空行和损坏行。"""
    records = []
    if not path.exists():
        return records
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def load_all_manifests(manifests_dir: Path) -> list[dict[str, Any]]:
    """加载 manifests 目录下所有 .json 文件。"""
    manifests = []
    if not manifests_dir.exists():
        return manifests
    for fp in sorted(manifests_dir.glob("*.json")):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
                data["_file"] = fp.name
                manifests.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return manifests


# ---------------------------------------------------------------------------
# 分析逻辑
# ---------------------------------------------------------------------------

def analyze_failure_patterns(manifests: list[dict]) -> list[dict[str, Any]]:
    """
    分析失败模式分布。
    从 manifest 的 processed_learnings_files / written_source_memory_ids 等字段推断。
    若 manifest 含 failure_log 或 status != success 则计为失败。
    """
    component_counter: Counter = Counter()
    total_failures = 0

    for m in manifests:
        status = m.get("status", "unknown")
        if status in ("success", "skipped", "ok"):
            continue

        total_failures += 1
        # 尝试从文件名或内部字段推断 component_tag
        file_name = m.get("_file", "")
        component = "unknown"

        # 文件名启发式
        if "distill" in file_name:
            component = "distill"
        elif "fusion" in file_name:
            component = "fusion"
        elif "skill" in file_name:
            component = "skill_card"
        elif "regression" in file_name:
            component = "regression_gate"
        elif "trajectory" in file_name:
            component = "trajectory"
        else:
            # 从 manifest 内部字段推断
            for key in m.keys():
                if "component" in key.lower():
                    component = str(m[key])
                    break

        component_counter[component] += 1

    if total_failures == 0:
        return []

    rows = []
    for component, count in component_counter.most_common():
        rows.append({
            "component": component,
            "failures": count,
            "percentage": round(count / total_failures * 100, 1),
        })
    return rows


def analyze_unverified_manifests(manifests: list[dict]) -> list[dict[str, Any]]:
    """
    找出未验证的 Manifest（status 为 pending / unknown / failed 或创建时间超过 7 天未更新）。
    """
    now = datetime.now(timezone.utc)
    unverified = []

    for m in manifests:
        status = m.get("status", "unknown")
        file_name = m.get("_file", "")

        # 判断是否为未验证
        is_unverified = status in ("pending", "unknown", "failed", "error")

        # 提取创建时间（尝试多种字段）
        created_at_str = m.get("created_at") or m.get("timestamp") or ""
        if not created_at_str:
            # 从文件名推断时间戳
            # 例如 distill-to-ontology-20260422T140000Z.json
            try:
                parts = file_name.replace(".json", "").split("-")
                # 找最后一个看起来像时间戳的部分
                for part in reversed(parts):
                    if "T" in part and len(part) >= 10:
                        created_at_str = part
                        break
            except Exception:
                pass

        created_at = None
        if created_at_str:
            try:
                created_at = parse_iso_timestamp(created_at_str)
            except (ValueError, TypeError):
                pass

        if is_unverified or (created_at and (now - created_at) > timedelta(days=7)):
            days_pending = "N/A"
            if created_at:
                days_pending = (now - created_at).days

            unverified.append({
                "id": m.get("id", file_name.replace(".json", "")),
                "file": file_name,
                "created_at": created_at_str or "unknown",
                "days_pending": days_pending,
                "status": status,
            })

    return sorted(unverified, key=lambda x: str(x["days_pending"]), reverse=True)


def analyze_skill_suggestions(suggestions: list[dict]) -> dict[str, Any]:
    """
    分析技能建议状态。
    期望每条建议含 status 字段：adopted / pending / expired / rejected
    """
    status_counter: Counter = Counter()
    total = len(suggestions)

    for s in suggestions:
        status = s.get("status", "pending")
        status_counter[status] += 1

    # 如果没有 status 字段，按是否有 adopted_at / rejected_at 推断
    if not any(k in status_counter for k in ("adopted", "pending", "expired", "rejected")):
        adopted = sum(1 for s in suggestions if s.get("adopted_at") or s.get("applied"))
        rejected = sum(1 for s in suggestions if s.get("rejected_at") or s.get("rejected"))
        expired = sum(1 for s in suggestions if s.get("expired_at"))
        pending = total - adopted - rejected - expired
        status_counter = Counter({
            "adopted": adopted,
            "pending": max(0, pending),
            "rejected": rejected,
            "expired": expired,
        })

    return {
        "total": total,
        "by_status": dict(status_counter),
    }


def generate_report(
    failure_patterns: list[dict],
    unverified_manifests: list[dict],
    skill_summary: dict,
) -> str:
    """生成 Markdown 格式的周度分析报告。"""
    today = datetime.now().strftime("%Y-%m-%d")

    lines = [
        f"# Harness 进化周报 {today}",
        "",
        "## 失败模式分布",
    ]

    if failure_patterns:
        lines.extend([
            "",
            "| 组件 | 失败次数 | 占比 |",
            "|------|---------|------|",
        ])
        for row in failure_patterns:
            lines.append(f"| {row['component']} | {row['failures']} | {row['percentage']}% |")
    else:
        lines.extend(["", "本周无失败记录。"])

    lines.extend(["", "## 未验证 Manifest"])
    if unverified_manifests:
        lines.extend([
            "",
            "| ID | 文件 | 创建时间 | 待验证天数 | 状态 |",
            "|----|------|---------|-----------|------|",
        ])
        for row in unverified_manifests:
            lines.append(
                f"| {row['id']} | {row['file']} | {row['created_at']} | {row['days_pending']} | {row['status']} |"
            )
    else:
        lines.extend(["", "所有 Manifest 均已验证或处于正常状态。"])

    lines.extend(["", "## 技能建议摘要"])
    total = skill_summary["total"]
    by_status = skill_summary["by_status"]
    lines.extend([
        f"- 总计: {total}",
        f"- 已被采纳: {by_status.get('adopted', 0)}",
        f"- 待评估: {by_status.get('pending', 0)}",
        f"- 已拒绝: {by_status.get('rejected', 0)}",
        f"- 过期: {by_status.get('expired', 0)}",
    ])

    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Harness 进化周度分析")
    parser.add_argument("--dry-run", action="store_true", help="仅打印报告，不写入文件")
    args = parser.parse_args()

    # 1. 加载数据
    manifests = load_all_manifests(MANIFESTS_DIR)
    suggestions = load_jsonl(SKILL_SUGGESTIONS_FILE)

    print(f"[INFO] 加载 {len(manifests)} 个 manifest，{len(suggestions)} 条 skill suggestion")

    # 2. 分析
    failure_patterns = analyze_failure_patterns(manifests)
    unverified = analyze_unverified_manifests(manifests)
    skill_summary = analyze_skill_suggestions(suggestions)

    # 3. 生成报告
    report = generate_report(failure_patterns, unverified, skill_summary)

    # 4. 输出
    if args.dry_run:
        print("\n--- DRY RUN 报告预览 ---\n")
        print(report)
        print("\n--- 未写入文件 ---")
    else:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        today = datetime.now().strftime("%Y-%m-%d")
        out_file = OUTPUT_DIR / f"weekly_analysis_{today}.md"
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"[INFO] 报告已写入: {out_file}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
