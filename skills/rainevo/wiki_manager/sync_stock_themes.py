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

缓存：state/rainevo/tushare_ths_members.json —— 缓存格式 v2 (envelope)
  --refresh-cache: 全量重拉 tushare，写 tmp，校验后 os.replace
  --cache-only: 只刷新缓存，不 process wiki
  --no-refresh: 禁止访问 tushare；缓存不存在/不完整直接失败

用法：
    python3 sync_stock_themes.py                      # dry-run
    python3 sync_stock_themes.py --apply              # 实际写入
    python3 sync_stock_themes.py --apply --refresh-cache  # 强制重拉 + 写入
    python3 sync_stock_themes.py --cache-only          # 只刷新缓存
    python3 sync_stock_themes.py --apply --no-refresh  # 只读缓存进行 apply
    python3 sync_stock_themes.py --only 000001.SZ-平安银行.md  # 调试
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────

WORKSPACE = Path(os.environ.get("WORKSPACE", "/Users/loyuruan/.hermes"))
STOCK_DIR = WORKSPACE / "skills" / "rainevo" / "memory" / "macwiki" / "finance" / "个股分析"
STATE_DIR = WORKSPACE / "state" / "rainevo"
CACHE_FILE = STATE_DIR / "tushare_ths_members.json"
ENV_FILE = Path.home() / ".hermes" / ".env"

TODAY = date.today().isoformat()
CALL_INTERVAL = 0.12
MAX_RETRIES = 3
RETRY_SLEEP = 2

CODE_RE = re.compile(r"(\d{6}\.(?:SZ|SH|BJ))")

# ── Cache schema v2 ──────────────────────────────────────────────────────

CACHE_SCHEMA_VERSION = 2


def _make_cache_envelope(data: dict, concept_total: int, errors: list[dict]) -> dict:
    """Build v2 envelope around raw concept data."""
    tz = datetime.now(timezone.utc).astimezone().tzinfo
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "concept_total": concept_total,
        "fetched_count": len(data),
        "completed": True,
        "errors": errors,
        "data": data,
    }


def _load_cache(path: Path) -> dict | None:
    """Load cache, auto-upgrade v1 → v2 internal repr. Returns {ts_code: {name, members}} or None."""
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

    # v1: flat {ts_code: {name, members}}
    if "schema_version" not in raw:
        # v1 → wrap internally but keep as-is on disk
        return raw

    # v2 envelope
    if not raw.get("completed", False):
        return None
    return raw.get("data")


def _load_cache_with_meta(path: Path) -> dict | None:
    """Load full v2 envelope. Returns None for v1 or missing/incomplete."""
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if "schema_version" not in raw:
        return None  # v1, no envelope
    return raw


def _cache_is_valid_v2(path: Path) -> bool:
    """Check if cache exists, is v2, and marked complete."""
    meta = _load_cache_with_meta(path)
    if meta is None:
        return False
    return (
        meta.get("completed") is True
        and meta.get("fetched_count", 0) == meta.get("concept_total", 0)
        and meta.get("schema_version") == CACHE_SCHEMA_VERSION
    )


def _load_partial_cache(path: Path) -> dict | None:
    """读取中断的 v2 部分缓存 (completed:false)，返回其 data 用于断点续传。

    completed:true 的成功缓存返回 None（强制 refresh 时应全量重拉）；
    v1 无 envelope，返回 None。
    """
    meta = _load_cache_with_meta(path)
    if meta is None:
        return None
    if meta.get("completed") is True:
        return None
    return meta.get("data") or {}


def _cache_age_days(path: Path) -> float | None:
    """返回缓存年龄(天)。v2 优先用 created_at，否则兜底文件 mtime。"""
    meta = _load_cache_with_meta(path)
    if meta and meta.get("created_at"):
        try:
            created = datetime.fromisoformat(meta["created_at"])
            now = datetime.now(created.tzinfo)
            return (now - created).total_seconds() / 86400
        except (ValueError, TypeError):
            pass
    try:
        return (time.time() - os.path.getmtime(path)) / 86400
    except OSError:
        return None


# ── tushare 拉取 ──────────────────────────────────────────────────────────

def _load_token() -> str:
    with open(ENV_FILE, encoding="utf-8") as f:
        for line in f:
            if line.startswith("TUSHARE_TOKEN"):
                return line.split("=", 1)[1].strip()
    raise RuntimeError(f"TUSHARE_TOKEN not found in {ENV_FILE}")


def fetch_concept_members(refresh_cache: bool) -> dict:
    """返回 {ts_code: {"name": str, "members": [con_code, ...]}}。
    refresh_cache=False 时优先用缓存；否则全量重拉。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    if not refresh_cache:
        cached = _load_cache(CACHE_FILE)
        if cached is not None:
            print(f"[cache] 复用缓存: {len(cached)} 个概念题材 ({CACHE_FILE})", file=sys.stderr)
            return cached
        print("[cache] 缓存不存在或不完整，需 refresh", file=sys.stderr)

    import tushare as ts

    token = _load_token()
    ts.set_token(token)
    pro = ts.pro_api()

    # 概念题材列表：885xxx 开头
    df = pro.ths_index()
    concept = df[df["ts_code"].str.startswith("885")].reset_index(drop=True)
    total = len(concept)
    print(f"[fetch] 待拉取概念题材: {total}（--refresh-cache={refresh_cache}）", file=sys.stderr)

    result: dict[str, dict] = {}
    errors: list[dict] = []

    # 断点续传：refresh 时复用上次中断的部分缓存（completed:false），
    # 只重拉尚未成功的概念。completed:true 的成功缓存不作为续传基础，
    # 因为本函数被调用即代表强制 refresh（见上方非 refresh 分支已提前 return）。
    partial = _load_partial_cache(CACHE_FILE)
    if partial:
        result = partial
        print(f"[cache] 续传: 复用 {len(result)} 个已完成概念，重拉剩余",
              file=sys.stderr)

    todo = [(r["ts_code"], r["name"]) for _, r in concept.iterrows() if r["ts_code"] not in result]

    # 写入临时文件：pid 后缀避免冲突
    tmp_path = CACHE_FILE.with_suffix(f".json.tmp.{os.getpid()}")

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
                errors.append({"ts_code": tc, "name": nm, "error": str(e)[:80]})
                ok = True  # 非超时错误跳过不重试
                break
        if not ok:
            errors.append({"ts_code": tc, "name": nm, "error": "3次超时"})
        # 进度落盘（写 tmp 文件）
        if (i + 1) % 50 == 0 or i + 1 == len(todo):
            envelope = _make_cache_envelope(result, total, errors)
            envelope["completed"] = False  # 中间状态
            tmp_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[fetch] 进度 {i + 1}/{len(todo)} | 已缓存 {len(result)} | 错误 {len(errors)}",
                  file=sys.stderr, flush=True)
        time.sleep(CALL_INTERVAL)

    print(f"[fetch] 完成: 概念 {len(result)} | 错误 {len(errors)}", file=sys.stderr)
    if errors:
        print(f"[fetch] 错误样本: {errors[:3]}", file=sys.stderr)

    # ---- 最终校验与原子替换 ----
    # 有错误则拒绝替换正式缓存
    if errors:
        # 保存为 .tmp 但不 replace
        envelope = _make_cache_envelope(result, total, errors)
        envelope["completed"] = False
        tmp_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[fetch] 存在错误 ({len(errors)})，不替换正式缓存。tmp 保留于 {tmp_path}", file=sys.stderr)
    else:
        envelope = _make_cache_envelope(result, total, errors)
        envelope["completed"] = True
        # 写入最终 tmp
        tmp_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
        # 校验：completed && fetched_count == concept_total && len(data) == concept_total
        if (envelope["completed"]
                and envelope["fetched_count"] == envelope["concept_total"]
                and len(envelope["data"]) == envelope["concept_total"]):
            tmp_path.replace(CACHE_FILE)
            print(f"[fetch] 缓存校验通过，已原子替换 {CACHE_FILE}", file=sys.stderr)
        else:
            print(f"[fetch] 缓存校验失败: completed={envelope['completed']}, "
                  f"fetched={envelope['fetched_count']}, total={envelope['concept_total']}, "
                  f"data_len={len(envelope['data'])}", file=sys.stderr)
            # 不 replace，保留 tmp 用于排查

    # 清理本次 tmp（若成功 replace 则 tmp 已不存在或 rename 了）
    if tmp_path.exists():
        try:
            tmp_path.unlink()
        except OSError:
            pass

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
    parser.add_argument("--cache-only", action="store_true",
                        help="only refresh cache, do not process wiki")
    parser.add_argument("--no-refresh", action="store_true",
                        help="refuse to access tushare; fail if cache missing/incomplete")
    parser.add_argument("--cache-max-age-days", type=float, default=8.0, metavar="N",
                        help="apply warns if cache older than N days (default: 8)")
    parser.add_argument("--only", nargs="+", metavar="FILE", help="only process these files (debug)")
    parser.add_argument("--json", action="store_true", help="output report as JSON")
    args = parser.parse_args(argv)

    # ── --no-refresh 校验 ──
    if args.no_refresh and not _cache_is_valid_v2(CACHE_FILE):
        # 尝试兼容 v1
        v1_data = _load_cache(CACHE_FILE)
        if v1_data is None:
            print("[--no-refresh] 缓存不存在或不完整 (exit=75 TEMPFAIL)", file=sys.stderr)
            return 75  # TEMPFAIL — 可重试语义
        # 有 v1 缓存但没升级到 v2，仍然允许用（shell 已前置说明兼容）
        print("[--no-refresh] 警告: 缓存为 v1 格式，未升级到 v2 envelope", file=sys.stderr)

    # ── cache age 告警（apply 复用旧缓存时的可观测性）──
    if args.no_refresh and CACHE_FILE.exists():
        age = _cache_age_days(CACHE_FILE)
        if age is not None:
            if age > args.cache_max_age_days:
                # 超阈值不阻断 apply（仍可幂等写入），但输出明确 warning 供 cron 告警捕获
                print(f"[--no-refresh] 警告: 缓存已过期 {age:.1f} 天 "
                      f"(> {args.cache_max_age_days} 天阈值)，请检查 refresh job 是否正常",
                      file=sys.stderr)
            else:
                print(f"[--no-refresh] 缓存年龄 {age:.1f} 天 (阈值 {args.cache_max_age_days} 天)",
                      file=sys.stderr)

    # ── --cache-only ──
    if args.cache_only:
        if not args.refresh_cache:
            print("[--cache-only] 需要 --refresh-cache 一起使用才能刷新缓存", file=sys.stderr)
            return 1
        concepts = fetch_concept_members(refresh_cache=True)
        meta = _load_cache_with_meta(CACHE_FILE)
        report = {
            "date": TODAY,
            "action": "cache-only",
            "schema_version": CACHE_SCHEMA_VERSION,
            "concept_total": meta.get("concept_total", 0) if meta else 0,
            "fetched_count": meta.get("fetched_count", 0) if meta else len(concepts),
            "completed": meta.get("completed", False) if meta else True,
            "errors": meta.get("errors", []) if meta else [],
        }
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"[cache-only] 完成: concept_total={report['concept_total']}, "
              f"fetched={report['fetched_count']}, completed={report['completed']}, "
              f"errors={len(report['errors'])}", file=sys.stderr)
        return 0 if not report["errors"] else 1

    # ── 正常流程 ──
    refresh = args.refresh_cache
    if args.no_refresh:
        refresh = False

    concepts = fetch_concept_members(refresh_cache=refresh)
    mapping = build_code_to_themes(concepts)

    # 输出反向映射缓存（供 normalizers.py 路径A使用）
    state_dir = STATE_DIR
    state_dir.mkdir(parents=True, exist_ok=True)
    stock_concept_file = state_dir / "tushare_stock_concept_map.json"
    serializable = {k: sorted(v) if isinstance(v, set) else v for k, v in mapping.items()}
    with open(stock_concept_file, 'w', encoding='utf-8') as f:
        json.dump(serializable, f, ensure_ascii=False)
    print(f"[INFO] 反向映射已写入 {stock_concept_file} ({len(mapping)} stocks)")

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
