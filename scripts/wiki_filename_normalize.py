#!/usr/bin/env python3
"""wiki_filename_normalize.py — 规范化 macwiki AI 目录里不可读的机器文件名。

为什么需要这个脚本
-------------------
session_archive / crystallize / review_gate 等流水线偶尔产出文件名只含
日期+UUID/时间戳的 wiki 页面（如 ``20260611_cron_<uuid>_<seq>.md``、
``crystallization-20260623_210.md``、``20260623_210.md``），在文件系统/终端里
完全看不出内容。本脚本读取每个文件的 frontmatter title / 正文 H1 / 摘要，
生成 ``<前缀>-<日期>-<主题>.md`` 形式的可读名，并在冲突时追加时间/序号后缀。

使用方式
--------
    # 只扫描出报告（默认，安全）
    python3 scripts/wiki_filename_normalize.py --dry-run

    # 实际执行重命名（先 dry-run 复核）
    python3 scripts/wiki_filename_normalize.py --apply

安全约定
--------
- **白名单**：只处理 ``ai/`` 下的「事件归档类」命名模式。
- **严格排除时序目录**：``finance/每日信息汇总``、``finance/每日简报``、
  ``finance/散户情绪``、``ai/自动进化``、``ai/AI技术与模型``、以及任何
  ``YYYY-MM-DD.md`` 形式的每日学习日志——它们的日期命名是正确的。
- 重命名前自动 tar 备份目标文件到 ``state/wiki-archive/``。
- 目标名已存在时：仅当差异在 provenance 元数据时覆盖（新版更优），否则跳过。

退出码：0=正常 / 1=有冲突未处理 / 2=脚本自身故障。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tarfile
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

# --- 路径约定 ---
HERMES_HOME = Path(os.environ.get("HERMES_HOME", "/Users/loyuruan/.hermes"))
MACWIKI_ROOT = HERMES_HOME / "skills/rainevo/memory/macwiki"
BACKUP_DIR = HERMES_HOME / "state/wiki-archive"

# --- 时序白名单：这些目录/模式的日期命名是正确的，绝不触碰 ---
TIMESERIES_EXCLUDE_DIRS = {
    "finance/每日信息汇总", "finance/每日简报", "finance/散户情绪",
    "ai/自动进化", "ai/AI技术与模型",
}
# 每日学习日志（YYYY-MM-DD.md，含 GitHub爬虫学习/AI自我进化学习 系列）
TIMESERIES_EXCLUDE_PATTERNS = [
    re.compile(r"^ai/[^/]+/2026-\d{2}-\d{2}\.md$"),
    re.compile(r"^ai/[^/]+/learnings__.*\.md$"),
]


# ---------------------------------------------------------------------------
# 读取 frontmatter / 正文
# ---------------------------------------------------------------------------

def read_head(path: Path, n: int = 6000) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read(n)
    except Exception:
        return ""


def split_fm(content: str) -> str:
    """行级解析 frontmatter，返回 body。兼容无闭合 --- 的损坏 frontmatter。"""
    lines = content.split("\n")
    if not lines or lines[0].strip() != "---":
        return content
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[i + 1:])
    # 无闭合：跳过 yaml 字段行
    body_start = 1
    for i in range(1, len(lines)):
        s = lines[i].strip()
        if s == "" or re.match(r"^[\w_-]+\s*:", s) or s.startswith(("-", '"', "'")):
            body_start = i + 1
        else:
            break
    return "\n".join(lines[body_start:])


def get_field(head: str, field: str) -> str:
    m = re.search(rf'^{field}:\s*"?(.+?)"?\s*$', head, re.M)
    return m.group(1).strip() if m else ""


def get_h1(body: str) -> str:
    m = re.search(r"^#\s+(.+?)$", body, re.M)
    return m.group(1).strip() if m else ""


def extract_topic_from_body(body: str) -> str:
    """优先 ## 摘要 后内容，否则首个实质性段。"""
    lines = body.split("\n")
    in_summary = False
    for line in lines:
        s = line.strip()
        if re.match(r"^##\s*(摘要|关键信息|总结)", s):
            in_summary = True
            continue
        if in_summary:
            if s.startswith("##"):
                break
            if s and not s.startswith(("|", "<!--", "-")):
                return s[:100]
    for line in lines:
        s = line.strip()
        if not s or s.startswith(("#", "<!--", "|", "-")):
            continue
        return s[:100]
    return ""


# ---------------------------------------------------------------------------
# slug 工具
# ---------------------------------------------------------------------------

def slugify(s: str, maxlen: int = 55) -> str:
    s = re.sub(r'[\\/:*?"<>|\s,，。；：！？（）()【】「」""\'`]+', "-", s)
    s = re.sub(r"[—–-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-·.")
    s = re.sub(r"#\d+", "", s).strip("-")
    if len(s) > maxlen:
        s = s[:maxlen].rstrip("-")
    return s or "untitled"


def is_uuid_like(s: str) -> bool:
    return bool(re.search(r"[0-9a-f]{6,}", s))


# ---------------------------------------------------------------------------
# 命名规则：每类不可读模式 → 可读新名
# ---------------------------------------------------------------------------

def derive_new_name(rel_path: str, fname: str, head: str) -> tuple[str, str] | None:
    """返回 (kind, new_filename) 或 None（非目标/已可读）。

    kind 用于报告分类；new_filename 不含目录。
    """
    body = split_fm(head)
    title = get_field(head, "title")
    h1 = get_h1(body)

    # A. 双时间戳 / cron uuid session-archive（记忆系统）
    #    形如 20260611_20260611_<ts>_<hash>.md / 20260611_cron_<uuid>_<seq>.md / 20260629_*.md
    if "记忆系统" in rel_path and re.match(r"^2026\d{4}_", fname):
        date_str = _normalize_date(fname)
        topic = re.sub(r'^Session Archive\s+2026-\d{2}-\d{2}\s*[—–-]\s*', '', title)
        topic = re.sub(r'\s*·\s*\w+\s*\d+\s+\d{2}:\d{2}.*$', '', topic)  # · Jul 04 09:15
        topic = re.sub(r'\s*·\s*$', '', topic)
        if not topic or is_uuid_like(topic):
            topic = extract_topic_from_body(body)
            topic = re.sub(r'^(本次|该|本)\s*(Session|session|会话)?\s*(记录了)?', '', topic)
            topic = re.sub(r'^\s*\d{4}-\d{2}-\d{2}.*?(晚间的?一次|一次|关于)', r'\1', topic)
            topic = re.sub(r'^\s*(晚间的?一次|一次)\s*', '', topic)
            topic = re.split(r'[，。；]', topic)[0]
        return ("session-archive", f"session-archive-{date_str}-{slugify(topic)}.md")

    # B. Turn 记录（YYYYMMDD_NNN.md）
    if "Agent运行经验" in rel_path and re.match(r"^2026\d{4}_\d+\.md$", fname):
        date_str = _normalize_date(fname)
        h1_meaningful = h1 and not re.match(r"^Turn\s+\d+\s*\(", h1)
        if h1_meaningful:
            topic = re.sub(r"^Agent运行经验[:：]\s*", "", h1)
            topic = re.sub(r"\s*[（(]\s*2026-\d{2}-\d{2}\s*[）)]\s*$", "", topic)
            return ("turn", f"turn-{date_str}-{slugify(topic, maxlen=45)}.md")
        # 无主题：用文件名时间编码
        m = re.search(r"_(\d{3,4})\.md$", fname)
        return ("turn", f"turn-{date_str}-{m.group(1) if m else 'unknown'}.md")

    # C. crystallization-旧式（crystallization-YYYYMMDD_NNN.md）
    if re.match(r"^crystallization-\d{8}_", fname):
        date_str = _normalize_date(fname)
        raw = extract_topic_from_body(body)
        topic = re.sub(r'^(本次|该|本)\s*(Session|session|会话)?\s*(记录了|围绕|中|进一步)?', '', raw)
        topic = re.split(r'[，,。；;]', topic)[0]
        topic = re.sub(r'^(2026年\d{1,2}月\d{1,2}日?|前次|白虎|朱雀|青龙|当前会话内无待办)', '', topic)
        topic = topic.strip('，, ')[:35]
        if not topic or len(topic) < 4:
            topic = re.split(r'[，,。；;]', raw)[0][:30]
        return ("crystallization", f"crystallization-{date_str}-{slugify(topic, maxlen=35)}.md")

    # D. conclusion-超长slug（conclusion-date-auto-...，或字节长度>90）
    #    用字节长度判断：中文每字 3 字节，文件系统真实限制是字节
    if re.match(r"^conclusion-\d{4}-\d{2}-\d{2}-auto[-:].*", fname) or (
        re.match(r"^conclusion-\d{4}-\d{2}-\d{2}-", fname) and len(fname.encode("utf-8")) > 90
    ):
        date_str = re.match(r"^conclusion-(\d{4}-\d{2}-\d{2})-", fname).group(1)
        task = re.sub(r'^任务经验结晶[:：]\s*', '', title)
        return ("conclusion", f"conclusion-{date_str}-{_conclusion_task_slug(task)}.md")

    return None


def _normalize_date(fname: str) -> str:
    """从文件名提取 YYYYMMDD → YYYY-MM-DD。"""
    m = re.search(r"(2026\d{4})", fname)
    if not m:
        return "unknown"
    d = m.group(1)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def _conclusion_task_slug(task: str) -> str:
    """conclusion 专用 slug：保留中文、剥噪声前缀、限长 40。"""
    raw = str(task or "").strip()
    raw = re.sub(r"^(auto\s*[:：]\s*)?(feat|fix|chore|docs|refactor|test)\s*[\(（][^)）]*[\)）]\s*[:：]\s*", "", raw)
    raw = re.sub(r"^(auto\s*[:：]\s*)?", "", raw)
    raw = re.sub(r"^(scripts|skills|config|rules)/+", "", raw)
    raw = re.sub(r"^cron/no_agent/+", "", raw)
    raw = re.sub(r"\.(sh|py|md|yaml|yml)$", "", raw.strip())
    slug = re.sub(r"[^\w\u4e00-\u9fff]+", "-", raw, flags=re.UNICODE).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug[:40].strip("-") or "task"


# ---------------------------------------------------------------------------
# 白名单过滤
# ---------------------------------------------------------------------------

def is_timeseries(rel_path: str) -> bool:
    """是否为按日期命名的时序文件（应排除，不规范化）。"""
    for d in TIMESERIES_EXCLUDE_DIRS:
        if rel_path.startswith(d + "/"):
            return True
    for pat in TIMESERIES_EXCLUDE_PATTERNS:
        if pat.match(rel_path):
            return True
    return False


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def collect_targets(scan_root: Path) -> list[Path]:
    """扫描 ai/ 下所有 .md，返回需要规范化的候选（排除时序白名单）。"""
    candidates = []
    ai_root = scan_root / "ai"
    if not ai_root.is_dir():
        return candidates
    for p in ai_root.rglob("*.md"):
        # 只检查 macwiki 内部的隐藏目录（.git/.obsidian），排除绝对路径里的 .hermes 等
        try:
            rel_to_ai = p.relative_to(ai_root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in rel_to_ai.parts):
            continue
        rel = str(p.relative_to(scan_root))
        if is_timeseries(rel):
            continue
        candidates.append(p)
    return candidates


def build_rename_map(targets: Iterable[Path], root: Path) -> list[dict]:
    """为每个目标生成新路径。返回 list of dict(old, new, kind, title)。"""
    rows = []
    for p in sorted(targets):
        rel = str(p.relative_to(root))
        head = read_head(p)
        result = derive_new_name(rel, p.name, head)
        if not result:
            continue
        kind, new_name = result
        new_path = p.parent / new_name
        rows.append({
            "old_path": p, "new_path": new_path, "kind": kind,
            "title": get_field(head, "title"),
        })
    return rows


def resolve_conflicts(rows: list[dict]) -> list[dict]:
    """同 new_path 多个文件时，加时间/序号后缀消歧。"""
    groups = defaultdict(list)
    for r in rows:
        groups[str(r["new_path"])].append(r)

    resolved = []
    for r in rows:
        key = str(r["new_path"])
        if len(groups[key]) > 1:
            idx = next(i for i, x in enumerate(groups[key]) if x is r)
            # 从 title 提取时间，否则用序号
            tm = re.search(r"·\s*Jun\s*\d+\s+(\d{2}:\d{2})", r["title"])
            suffix = tm.group(1).replace(":", "") if tm else str(idx + 1)
            stem = r["new_path"].stem
            r = {**r, "new_path": r["new_path"].parent / f"{stem}-{suffix}.md"}
        resolved.append(r)
    return resolved


def plan_backup(rows: list[dict], root: Path) -> Path:
    """tar 备份所有 old_path 到 state/wiki-archive/。"""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = BACKUP_DIR / f"normalize-backup-{stamp}.tar"
    with tarfile.open(backup_path, "w") as tar:
        for r in rows:
            if r["old_path"].exists():
                try:
                    arcname = str(r["old_path"].relative_to(root))
                except ValueError:
                    arcname = r["old_path"].name
                tar.add(r["old_path"], arcname=arcname)
    return backup_path


def execute(rows: list[dict]) -> tuple[int, int, int]:
    """执行重命名。返回 (renamed, overwritten, skipped)。

    目标已存在时：仅当除 provenance 外正文一致才覆盖（新版更优），否则跳过。
    """
    renamed = overwritten = skipped = 0
    for r in rows:
        old, new = r["old_path"], r["new_path"]
        if old == new:
            continue
        if new.exists():
            old_text = read_head(old, n=20000)
            new_text = read_head(new, n=20000)
            old_body = re.sub(r'provenance[：:].*?(?=\n\w+:)', '', old_text, flags=re.S)
            new_body = re.sub(r'provenance[：:].*?(?=\n\w+:)', '', new_text, flags=re.S)
            if old_body.strip() == new_body.strip():
                new.unlink()
                old.rename(new)
                overwritten += 1
                renamed += 1
            else:
                print(f"  [跳过-正文差异] {old.name} → {new.name}")
                skipped += 1
        else:
            old.rename(new)
            renamed += 1
    return renamed, overwritten, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="实际执行重命名（默认 dry-run）")
    parser.add_argument("--dry-run", action="store_true", help="只扫描出报告，不改文件")
    parser.add_argument("--root", default=str(MACWIKI_ROOT), help="macwiki 根目录")
    args = parser.parse_args()

    root = Path(args.root)
    if args.apply and args.dry_run:
        print("错误：--apply 与 --dry-run 互斥", file=sys.stderr)
        return 2
    apply_mode = args.apply

    targets = collect_targets(root)
    rows = build_rename_map(targets, root)
    if not rows:
        print("[wiki_filename_normalize] 无需规范化的文件。")
        return 0

    rows = resolve_conflicts(rows)

    # 最终冲突检测
    final_paths = [str(r["new_path"]) for r in rows]
    dup = defaultdict(int)
    for p in final_paths:
        dup[p] += 1
    conflicts = [r for r in rows if dup[str(r["new_path"])] > 1 and r["old_path"] != r["new_path"]]

    print("=" * 80)
    print(f"{'旧文件名':<55} → 新文件名")
    print("=" * 80)
    for r in rows:
        o, n = r["old_path"].name, r["new_path"].name
        flag = ""
        if r["old_path"] == r["new_path"]:
            flag = " [无变化]"
        elif dup[str(r["new_path"])] > 1:
            flag = " [!!冲突]"
        elif r["new_path"].exists() and r["old_path"] != r["new_path"]:
            flag = " [目标已存在]"
        print(f"{o[:55]:<55} → {n}{flag}")
        if r["title"]:
            print(f"    title: {r['title'][:90]}")
    print("=" * 80)

    n_unchanged = sum(1 for r in rows if r["old_path"] == r["new_path"])
    print(f"总计: {len(rows)} | 冲突: {len(conflicts)} | 无变化: {n_unchanged}")

    if conflicts:
        print("\n⚠️ 仍有冲突，需人工处理：", file=sys.stderr)
        for r in conflicts:
            print(f"  {r['old_path'].name} → {r['new_path'].name}", file=sys.stderr)
        return 1

    if not apply_mode:
        print("\n[DRY-RUN] 未改文件。加 --apply 执行。")
        return 0

    # apply：先备份
    backup = plan_backup(rows, root)
    print(f"\n>>> 备份: {backup}")
    renamed, overwritten, skipped = execute(rows)
    print(f">>> 完成: 重命名 {renamed}（覆盖新版 {overwritten}），跳过 {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
