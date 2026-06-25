#!/usr/bin/env python3
"""
Sync stock concept theme tags from tushare into individual stock wiki frontmatter.

策略（全量同步，幂等）：
1. 从 tushare 拉取 885xxx 概念题材列表（约 303 个）及成分股
2. 反向建立 {股票代码 → [题材]} 映射
3. 遍历 macwiki/finance/个股分析/*.md：
   - 无 frontmatter：新建（结构对齐现有模板，type=stock_wiki，不伪造 provenance）
   - 有 frontmatter：题材追加到现有 tags，去重保序（已有的在前，新增的在后）
4. 输出结构化 JSON 报告到 stdout（供 cron 投递）

缓存：state/rainevo/tushare_ths_members.json —— 加速断点续传，不参与正确性
（无缓存或 --refresh-cache 时全量重拉；有缓存时直接复用）。

用法：
    python3 sync_stock_themes.py                  # dry-run，只打印将改动
    python3 sync_stock_themes.py --apply          # 实际写入
    python3 sync_stock_themes.py --apply --refresh-cache   # 强制重拉 tushare
    python3 sync_stock_themes.py --only 000001.SZ-平安银行.md  # 调试：只处理指定文件
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────

WORKSPACE = Path(os.environ.get("WORKSPACE", "/Users/loyuruan/.hermes"))
STOCK_DIR = WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "个股分析"
STATE_DIR = WORKSPACE / "state" / "rainevo"
CACHE_FILE = STATE_DIR / "tushare_ths_members.json"
ENV_FILE = Path.home() / ".hermes" / ".env"

TODAY = date.today().isoformat()
# 限频：每调用间隔 0.12s；超时重试 3 次，间隔 2s
CALL_INTERVAL = 0.12
MAX_RETRIES = 3
RETRY_SLEEP = 2

CODE_RE = re.compile(r"(\d{6}\.(?:SZ|SH|BJ))")


# ── tushare 拉取 ──────────────────────────────────────────────────────────

def _load_token() -> str:
    """从 ~/.hermes/.env 读 TUSHARE_TOKEN（cron 环境可靠，对齐 concept-page-workflow.md）。"""
    with open(ENV_FILE, encoding="utf-8") as f:
        for line in f:
            if line.startswith("TUSHARE_TOKEN"):
                return line.split("=", 1)[1].strip()
    raise RuntimeError(f"TUSHARE_TOKEN not found in {ENV_FILE}")


def fetch_concept_members(refresh_cache: bool) -> dict:
    """返回 {ts_code: {"name": str, "members": [con_code, ...]}}。
    refresh_cache=False 时优先用缓存；否则全量重拉。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    if not refresh_cache and CACHE_FILE.exists():
        cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        print(f"[cache] 复用缓存: {len(cached)} 个概念题材 ({CACHE_FILE})", file=sys.stderr)
        return cached

    import tushare as ts

    token = _load_token()
    ts.set_token(token)
    pro = ts.pro_api()

    # 概念题材列表：885xxx 开头（排除 8833 宽基指数、行业/地域分类）
    df = pro.ths_index()
    concept = df[df["ts_code"].str.startswith("885")].reset_index(drop=True)
    total = len(concept)
    print(f"[fetch] 待拉取概念题材: {total}（--refresh-cache={refresh_cache}）", file=sys.stderr)

    result: dict[str, dict] = {}
    errors: list[tuple] = []
    # 断点续传：非 refresh 时复用已有缓存，只拉缺失的
    if CACHE_FILE.exists() and not refresh_cache:
        result = json.loads(CACHE_FILE.read_text(encoding="utf-8"))

    todo = [(r["ts_code"], r["name"]) for _, r in concept.iterrows() if r["ts_code"] not in result]
    # 原子写入：refresh 时先写临时文件，全部成功后再替换，避免中途失败污染缓存
    write_target = CACHE_FILE
    if refresh_cache:
        write_target = CACHE_FILE.with_suffix(".json.tmp")
    for i, (tc, nm) in enumerate(todo):
        ok = False
        for attempt in range(MAX_RETRIES):
            try:
                m = pro.ths_member(ts_code=tc)
                members = m["con_code"].tolist()
                result[tc] = {"name": nm, "members": members}
                ok = True
                break
            except Exception as e:
                if "timeout" in str(e).lower() or "timed out" in str(e).lower():
                    time.sleep(RETRY_SLEEP)
                    continue
                errors.append((tc, nm, str(e)[:50]))
                ok = True  # 非超时错误跳过不重试
                break
        if not ok:
            errors.append((tc, nm, "3次超时"))
        # 进度落盘（refresh 写临时文件，断点续传写正式文件）
        if (i + 1) % 50 == 0 or i + 1 == len(todo):
            write_target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[fetch] 进度 {i + 1}/{len(todo)} | 已缓存 {len(result)} | 错误 {len(errors)}",
                  file=sys.stderr, flush=True)
        time.sleep(CALL_INTERVAL)

    # refresh 模式：全部拉完后原子替换正式缓存
    if refresh_cache and write_target.exists():
        write_target.replace(CACHE_FILE)
    print(f"[fetch] 完成: 概念 {len(result)} | 错误 {len(errors)}", file=sys.stderr)
    if errors:
        print(f"[fetch] 错误样本: {errors[:3]}", file=sys.stderr)
    return result


def build_code_to_themes(concepts: dict) -> dict[str, set[str]]:
    """{股票代码 → {题材名}}"""
    mapping: dict[str, set[str]] = defaultdict(set)
    for tc, info in concepts.items():
        nm = info["name"]
        for code in info["members"]:
            mapping[code].add(nm)
    return dict(mapping)


# ── frontmatter 回填 ──────────────────────────────────────────────────────

def split_frontmatter(text: str) -> tuple[str | None, str]:
    """返回 (fm_text, body)；无 FM 则 fm_text=None。"""
    if not text.startswith("---"):
        return None, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None, text
    return parts[1], parts[2]


def extract_name_from_filename(fn: str) -> str:
    m = re.match(r"\d{6}\.(?:SZ|SH|BJ)-(.+)\.md$", fn)
    return m.group(1) if m else fn


def make_new_frontmatter(code: str, name: str, themes: set[str]) -> str:
    """无 FM 文件新建 frontmatter。结构对齐现有模板，type=stock_wiki，不伪造 provenance。"""
    lines = [
        "---",
        f'title: "{name}"',
        'type: "stock_wiki"',
        'domain: "finance"',
        'category: "个股分析"',
        f'stock_code: "{code}"',
        f'stock_name: "{name}"',
    ]
    tag_items = ["个股"] + sorted(themes)
    lines.append("tags:")
    for t in tag_items:
        lines.append(f'  - "{t}"')
    lines.append(f'created: "{TODAY}"  # tag回填日期，原文无frontmatter')
    lines.append(f'updated: "{TODAY}"')
    lines.append("---")
    return "\n".join(lines) + "\n"


def merge_tags_into_fm(fm_text: str, themes: set[str]) -> str:
    """题材追加到现有 tags，去重保序（已有在前，新增在后）。"""
    lines = fm_text.split("\n")
    out: list[str] = []
    i = 0
    inserted = False
    while i < len(lines):
        line = lines[i]
        # tags: 多行列表
        if re.match(r"^tags:\s*$", line) and not inserted:
            out.append(line)
            existing: set[str] = set()
            existing_order: list[str] = []
            j = i + 1
            while j < len(lines) and re.match(r"^\s+-\s", lines[j]):
                m = re.search(r'-\s*"?([^"\n]+)"?', lines[j])
                if m:
                    v = m.group(1).strip()
                    if v not in existing:
                        existing.add(v)
                        existing_order.append(v)
                j += 1
            new_themes = sorted(t for t in themes if t not in existing)
            for t in existing_order:
                out.append(f'  - "{t}"')
            for t in new_themes:
                out.append(f'  - "{t}"')
            i = j
            inserted = True
            continue
        # tags: [a, b] 行内
        m_inline = re.match(r"^tags:\s*\[(.*)\]\s*$", line)
        if m_inline and not inserted:
            existing_list = [x.strip().strip('"').strip() for x in m_inline.group(1).split(",") if x.strip()]
            seen: set[str] = set()
            merged: list[str] = []
            for x in existing_list + sorted(themes):
                if x not in seen:
                    seen.add(x)
                    merged.append(x)
            out.append("tags: [" + ", ".join(merged) + "]")
            i += 1
            inserted = True
            continue
        out.append(line)
        i += 1
    # 若整个 frontmatter 无 tags 字段，在 category 后插入
    if not inserted:
        new_out: list[str] = []
        for line in out:
            new_out.append(line)
            if re.match(r"^category:", line):
                new_out.append("tags:")
                for t in sorted(themes):
                    new_out.append(f'  - "{t}"')
        out = new_out
    return "\n".join(out)


# ── 主流程 ────────────────────────────────────────────────────────────────

def process(mapping: dict[str, set[str]], dry_run: bool, only: set[str] | None) -> dict:
    """返回结构化报告。"""
    # 现有个股文件
    stock_files: dict[str, Path] = {}
    for f in STOCK_DIR.glob("*.md"):
        m = re.match(r"(\d{6}\.(?:SZ|SH|BJ))", f.name)
        if m:
            stock_files[m.group(1)] = f

    report = {
        "date": TODAY,
        "stock_wiki_total": len(stock_files),
        "tushare_codes_total": len(mapping),
        "covered_by_tushare": 0,
        "changed_new_fm": 0,
        "changed_merge": 0,
        "no_change": 0,
        "errors": [],
        "samples": [],
    }

    for code, themes in sorted(mapping.items()):
        path = stock_files.get(code)
        if not path:
            continue
        if only and path.name not in only:
            continue
        report["covered_by_tushare"] += 1
        fn = path.name
        try:
            text = path.read_text(encoding="utf-8")
            fm_text, body = split_frontmatter(text)
            if fm_text is None:
                name = extract_name_from_filename(fn)
                new_fm = make_new_frontmatter(code, name, themes)
                new_text = new_fm + body.lstrip("\n")
                action = "NEW_FM"
            else:
                new_fm = merge_tags_into_fm(fm_text, themes)
                new_text = "---" + new_fm + "---" + body
                if new_fm == fm_text:
                    report["no_change"] += 1
                    continue
                action = "MERGE"
            if dry_run:
                report["samples"].append({"action": action, "file": fn, "code": code,
                                          "themes": sorted(themes)[:6]})
            else:
                path.write_text(new_text, encoding="utf-8")
                if action == "NEW_FM":
                    report["changed_new_fm"] += 1
                else:
                    report["changed_merge"] += 1
        except Exception as e:
            report["errors"].append({"file": fn, "error": str(e)[:80]})

    report["coverage_pct"] = round(report["covered_by_tushare"] * 100 / max(report["stock_wiki_total"], 1), 1)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync stock concept theme tags from tushare")
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    parser.add_argument("--refresh-cache", action="store_true",
                        help="force re-fetch tushare (default: reuse cache if present)")
    parser.add_argument("--only", nargs="+", metavar="FILE", help="only process these files (debug)")
    parser.add_argument("--json", action="store_true", help="output report as JSON")
    args = parser.parse_args(argv)

    concepts = fetch_concept_members(refresh_cache=args.refresh_cache)
    mapping = build_code_to_themes(concepts)
    only = set(args.only) if args.only else None
    report = process(mapping, dry_run=not args.apply, only=only)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        mode = "APPLY" if args.apply else "DRY-RUN"
        print(f"[{mode}] 覆盖 {report['covered_by_tushare']}/{report['stock_wiki_total']} "
              f"({report.get('coverage_pct', 0)}%)")
        print(f"  新建FM: {report['changed_new_fm']} | merge: {report['changed_merge']} "
              f"| 无变化: {report['no_change']} | 错误: {len(report['errors'])}")
        if report["errors"]:
            print(f"  错误样本: {report['errors'][:3]}")

    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
