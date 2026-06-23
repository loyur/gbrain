#!/usr/bin/env python3
"""Heal Pitfall Recurrence Scanner.

扫描 heal 经验库 (cron-health-watcher + cron-ops 的 references/*.md 及其 SKILL.md),
按近 N 天的复发次数给 pitfall 类排序,产出 auto-evolution 可直接消费的 bugfix
候选列表。

闭环:heal 环的经验库 → 复发频率量化 → evolution 环的 target 排序 (Daily Flow 第 3 条
「Prefer healing-loop recurrences」, commit 74205dff)。

判定信号 (只抓结构化高/中可信度标记, 不抓内文裸日期 —— 那是 next_run_at 预测 /
last_error 引用 / 路径名日期等噪声):
  - markdown 标题  ^###\\s+(\\d{4}-\\d{2}-\\d{2})         → 1 hit (主要格式)
  - 正文           实战（(\\d{4}-\\d{2}-\\d{2})            → 1 hit
  - 文件名尾部     -(\\d{4}-\\d{2}-\\d{2})\\.md$           → 1 hit (同日去重)

归类键 = 文件路径去扩展名。第一版不做语义合并 (SIGKILL 散落多文件算多类), 宁可漏
合并也不要错合并导致朱雀误修; 跨文件同类留作 v2。

用法:
  python3 scripts/heal_pitfall_recurrence_scan.py [--days 7] [--min-hits 2] [--format json|md]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

HERMES_HOME = Path("/Users/loyuruan/.hermes")

# 扫描根 (heal 环经验库的两个 skill + 各自 SKILL.md 正文)
SCAN_DIRS = [
    HERMES_HOME / "skills/devops/hermes-cron-health-watcher/references",
    HERMES_HOME / "skills/devops/hermes-cron-ops/references",
]
SCAN_EXTRA_FILES = [
    HERMES_HOME / "skills/devops/hermes-cron-health-watcher/SKILL.md",
    HERMES_HOME / "skills/devops/hermes-cron-ops/SKILL.md",
]

# 结构化命中标记 (只抓这些, 不抓内文裸日期)
RE_HEADING_DATE = re.compile(r"^###\s+(\d{4}-\d{2}-\d{2})", re.MULTILINE)
RE_SHIZHAN_DATE = re.compile(r"实战（(\d{4}-\d{2}-\d{2})")
RE_FILENAME_DATE = re.compile(r"-(\d{4}-\d{2}-\d{2})\.md$")

DATE_FMT = "%Y-%m-%d"


@dataclass
class PitfallClass:
    """一个 pitfall 类 (v1 归类键 = 单个文件)。"""

    pitfall_class: str
    source_files: list[str] = field(default_factory=list)
    hits_in_window: int = 0
    last_hit_date: str = ""
    all_hit_dates: list[str] = field(default_factory=list)

    def to_dict(self, today: date) -> dict:
        d = asdict(self)
        d.pop("all_hit_dates", None)
        d["suggested_action"] = suggest_action(
            self.hits_in_window, self.last_hit_date, today
        )
        return d


def _parse_date(s: str) -> date | None:
    """宽松解析日期; 无效日期 (笔误如 2026-13-45) 返回 None 而非抛异常。"""
    try:
        return datetime.strptime(s, DATE_FMT).date()
    except ValueError:
        return None


def extract_hit_dates(path: Path) -> list[str]:
    """从一个文件提取结构化命中日期 (标题/实战/文件名), 同日去重, 无效日期过滤。"""
    hits: set[str] = set()

    # 文件名尾部日期
    m = RE_FILENAME_DATE.search(path.name)
    if m and _parse_date(m.group(1)):
        hits.add(m.group(1))

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    # markdown 标题日期 (主要格式: ### 2026-06-19 12:00 巡检)
    for m in RE_HEADING_DATE.finditer(text):
        if _parse_date(m.group(1)):
            hits.add(m.group(1))

    # 正文 实战（2026-06-19 标记
    for m in RE_SHIZHAN_DATE.finditer(text):
        if _parse_date(m.group(1)):
            hits.add(m.group(1))

    return sorted(hits)


def suggest_action(hits: int, last_hit: str, today: date) -> str:
    """根据命中次数 + 最近命中新鲜度给一句建议 (供朱雀 brief 参考)。"""
    days_since = (today - datetime.strptime(last_hit, DATE_FMT).date()).days
    if hits >= 4:
        return "高优先:根因仍反复命中, 修创建链路/plan 模板根治"
    if hits >= 2 and days_since <= 2:
        return "中:近 2 天仍复发, 查是否有未覆盖 job 或模板未修"
    if hits >= 2:
        return "中低:窗口内多次但近期趋缓, 验证是否已闭环"
    return "低:单次, 不优先"


def scan(days: int, min_hits: int) -> list[PitfallClass]:
    today = date.today()
    window_start = today - timedelta(days=days - 1)

    # 收集所有候选文件 (目录 + 额外单文件), 去重
    candidates: list[Path] = []
    for d in SCAN_DIRS:
        if d.is_dir():
            candidates.extend(sorted(d.glob("*.md")))
    for f in SCAN_EXTRA_FILES:
        if f.is_file():
            candidates.append(f)
    seen: set[Path] = set()
    deduped: list[Path] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            deduped.append(c)

    results: list[PitfallClass] = []
    for path in deduped:
        all_dates = extract_hit_dates(path)
        if not all_dates:
            continue
        # 过滤到窗口内 (extract_hit_dates 已过滤无效日期, 这里只比较)
        window_dates = [
            d for d in all_dates
            if window_start <= _parse_date(d) <= today
        ]
        if len(window_dates) < min_hits:
            continue
        pitfall_name = path.stem
        results.append(
            PitfallClass(
                pitfall_class=pitfall_name,
                source_files=[str(path.relative_to(HERMES_HOME))],
                hits_in_window=len(window_dates),
                last_hit_date=max(window_dates),
                all_hit_dates=window_dates,
            )
        )

    # 排序: 命中次数降序 → 最近命中日期降序
    results.sort(key=lambda r: (r.hits_in_window, r.last_hit_date), reverse=True)
    return results


def render_md(results: list[PitfallClass], days: int, min_hits: int) -> str:
    today = date.today()
    today_iso = today.isoformat()
    lines = [
        f"# Heal Pitfall Recurrence Report ({today_iso}, window={days}d, min_hits={min_hits})",
        "",
    ]
    if not results:
        lines.append("无命中 pitfall (窗口内复发均 < min_hits)。")
        return "\n".join(lines) + "\n"
    lines.append(
        "| 排名 | pitfall 类 | 文件 | 命中 | 最近命中 | 建议 |"
    )
    lines.append("|---|---|---|---|---|---|")
    for i, r in enumerate(results, 1):
        lines.append(
            f"| {i} | {r.pitfall_class} | {r.source_files[0]} | "
            f"{r.hits_in_window} | {r.last_hit_date} | {suggest_action(r.hits_in_window, r.last_hit_date, today)} |"
        )
    lines.append("")
    lines.append(
        f"> 归类键=文件路径(v1 不做语义合并); 共 {len(results)} 个 pitfall 类满足 window={days}d min_hits={min_hits}。"
    )
    return "\n".join(lines) + "\n"


def render_json(results: list[PitfallClass], days: int, min_hits: int) -> str:
    today = date.today()
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "window_days": days,
        "min_hits": min_hits,
        "count": len(results),
        "pitfalls": [r.to_dict(today) for r in results],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="扫描 heal 经验库, 按复发频率给 pitfall 类排序。"
    )
    parser.add_argument("--days", type=int, default=7, help="时间窗口天数 (默认 7)")
    parser.add_argument("--min-hits", type=int, default=2, help="最低命中次数 (默认 2)")
    parser.add_argument("--format", choices=["json", "md"], default="md", help="输出格式")
    args = parser.parse_args(argv)

    if args.days < 1 or args.min_hits < 1:
        print("error: --days and --min-hits must be >= 1", file=sys.stderr)
        return 2

    results = scan(args.days, args.min_hits)
    if args.format == "json":
        print(render_json(results, args.days, args.min_hits))
    else:
        print(render_md(results, args.days, args.min_hits))
    return 0


if __name__ == "__main__":
    sys.exit(main())
