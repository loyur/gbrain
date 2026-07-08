#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
concept_research_sweep.py — 每日随机抽 3 个同花顺概念指数，fxbaogao 搜研报入 macraw/concept-stock。

调度：20 7 * * *（no_agent wrapper 调用本脚本）
流程：
  1. 从 state/rainevo/tushare_ths_members.json 取 303 个 885xxx 概念
  2. random.seed(今日日期) → random.sample(3)  # 同日幂等，不同日不同采样
  3. 每个概念：fxbaogao search <概念名> --time last1year --json
  4. reportId 三层去重：concept_report_seen.json + 文件名扫描 + 概念内最多 3 篇
  5. fxbaogao paragraph <rid> --keyword <概念名> --json 取摘要+段落（≥1.6s 间隔避超速）
  6. 生成 raw md（frontmatter 对齐 finance_industry_sweep）写入 macraw/finance/concept-stock/
  7. 成功静默（无 stdout），失败 echo 【ERROR】到 stdout

去重：
  - concept_report_seen.json：reportId → {concept, title, ingested_at}，跨日去重，滚动 90 天
  - 文件名含 reportId，落盘前扫描目录确认无同名
  - 编译层去重由 wiki_manager 的 content-hash + compile-marker 负责（不在此处理）

幂等：同日重跑若 concept-stock/ 已有当日 crawled_at 文件，跳过当日采样。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

# ── 路径常量 ──────────────────────────────────────────────────────────────
HERMES_HOME = Path(os.environ.get("HERMES_HOME", "/Users/loyuruan/.hermes"))
CONCEPT_CACHE = HERMES_HOME / "state/rainevo/tushare_ths_members.json"
SEEN_DB = HERMES_HOME / "state/rainevo/concept_report_seen.json"
MACRAW_CONCEPT_STOCK = (
    HERMES_HOME / "skills/rainevo/memory/macraw/finance/concept-stock"
)
FXBAOGAO_BIN = os.environ.get("FXBAOGAO_BIN", "fxbaogao")

# 采样与配额
SAMPLE_SIZE = 3          # 每日随机抽 3 个概念
MAX_REPORTS_PER_CONCEPT = 3  # 每个概念最多取 3 篇新研报
SEARCH_TIME_WINDOW = "last1year"
PARAGRAPH_SLEEP_SEC = 1.6   # paragraph API 限速，≥1500ms 避 300013
SEEN_RETENTION_DAYS = 90

# ── 工具函数 ──────────────────────────────────────────────────────────────
_EM_RE = re.compile(r"</?em>")
# fxbaogao summary 常以 ```markdown ... ``` 围栏包裹，需剥离避免 Obsidian 渲染异常
_FENCE_RE = re.compile(r"^\s*```[a-zA-Z]*\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL)


def strip_em(text: str) -> str:
    """剥离 fxbaogao 返回里的 <em>高亮</em> 标签。"""
    return _EM_RE.sub("", text or "")


def strip_fence(text: str) -> str:
    """剥离 fxbaogao summary 自带的 ```markdown ... ``` 围栏。

    summary 常以 ```markdown 开头、``` 结尾，直接嵌进 raw md 会导致
    Obsidian 渲染异常、wiki_manager 编译层 LLM 被代码块干扰。
    仅剥离最外层围栏，保留内部内容。
    """
    if not text:
        return text
    m = _FENCE_RE.match(text)
    return m.group(1).strip() if m else text


def clean_pubtime(raw: str) -> str:
    """清洗 fxbaogao pubTimeStr 脏值（如 '2026/05/25/' → '2026-05-25'）。

    fxbaogao 返回的日期常带尾斜杠或非标准格式，统一归一为 YYYY-MM-DD。
    无法解析时原样返回（宁留脏值不留空）。
    """
    if not raw:
        return ""
    # 取前10字符尝试解析（YYYY/MM/DD 或 YYYY-MM-DD）
    s = raw.strip().rstrip("/")
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return raw.strip().rstrip("/")


def yaml_escape(value: str) -> str:
    """yaml 双引号字符串转义：值里的 " 和 \\ 需转义，保证 frontmatter 可解析。"""
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def normalize_report_id(raw) -> int | None:
    """fxbaogao reportId 可能是浮点科学计数（5.486602e+06），归一为 int。"""
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return None


def run_fxbaogao(args: list[str]) -> dict:
    """调用 fxbaogao CLI，返回解析后的 JSON dict。失败返回 {"code": -1, "msg": ...}。"""
    cmd = [FXBAOGAO_BIN] + args
    # search 查全库较慢给 90s，paragraph 取单篇给 45s
    timeout = 90 if args and args[0] == "search" else 45
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired:
        return {"code": -1, "msg": f"timeout: {' '.join(args)}"}
    except FileNotFoundError:
        return {"code": -1, "msg": f"fxbaogao binary not found: {FXBAOGAO_BIN}"}
    if r.returncode != 0:
        return {"code": -1, "msg": f"exit={r.returncode} stderr={r.stderr[:300]}"}
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"code": -1, "msg": f"non-json stdout: {r.stdout[:200]}"}


# ── 概念列表加载 ──────────────────────────────────────────────────────────
def load_concepts() -> list[dict]:
    """从 tushare_ths_members.json 加载概念列表。

    缓存格式：{ "885311.TI": {"name": "智能电网", "members": [...]}, ... }
    返回 [{"ts_code": ..., "name": ...}, ...]
    """
    if not CONCEPT_CACHE.exists():
        raise RuntimeError(f"概念缓存不存在：{CONCEPT_CACHE}")
    data = json.loads(CONCEPT_CACHE.read_text(encoding="utf-8"))
    concepts = []
    for ts_code, info in data.items():
        name = info.get("name") if isinstance(info, dict) else None
        if name:
            concepts.append({"ts_code": ts_code, "name": name})
    return concepts


# ── 去重状态管理 ──────────────────────────────────────────────────────────
def load_seen() -> dict:
    """加载已抓取 reportId 记录。"""
    if not SEEN_DB.exists():
        return {}
    try:
        return json.loads(SEEN_DB.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_seen(seen: dict) -> None:
    """保存 seen 记录，滚动保留最近 90 天。"""
    SEEN_DB.parent.mkdir(parents=True, exist_ok=True)
    cutoff = datetime.now() - timedelta(days=SEEN_RETENTION_DAYS)
    cleaned = {}
    for rid, info in seen.items():
        ingested_at = info.get("ingested_at", "")
        try:
            dt = datetime.fromisoformat(ingested_at)
        except (ValueError, TypeError):
            cleaned[rid] = info  # 格式异常的保留
            continue
        if dt >= cutoff:
            cleaned[rid] = info
    SEEN_DB.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def scan_existing_report_ids() -> set[int]:
    """扫描 concept-stock/ 下已有文件名里的 reportId，做第二层去重。"""
    ids = set()
    if not MACRAW_CONCEPT_STOCK.exists():
        return ids
    for p in MACRAW_CONCEPT_STOCK.glob("*.md"):
        # 文件名 ...-<reportId>.md
        m = re.search(r"-(\d+)\.md$", p.name)
        if m:
            ids.add(int(m.group(1)))
    return ids


def has_today_files() -> bool:
    """同日幂等：concept-stock/ 下是否已有今日 crawled_at 的文件。"""
    today = datetime.now().strftime("%Y-%m-%d")
    if not MACRAW_CONCEPT_STOCK.exists():
        return False
    for p in MACRAW_CONCEPT_STOCK.glob("*.md"):
        try:
            head = p.read_text(encoding="utf-8")[:800]
        except OSError:
            continue
        if f'crawled_at: "{today}' in head or f"crawled_at: '{today}" in head:
            return True
    return False


# ── raw md 生成（对齐 finance_industry_sweep.py frontmatter 约定） ────────
def build_raw_md(
    concept_name: str,
    report: dict,
    summary: str,
    paragraphs: list[dict],
) -> tuple[str, str]:
    """生成 raw md 内容 + 文件名。

    Returns: (content, filename)
    """
    rid = normalize_report_id(report.get("reportId")) or 0
    now = datetime.now()
    stamp = now.strftime("%Y%m%d_%H%M%S")
    today = now.strftime("%Y-%m-%d")

    org = report.get("orgName", "")
    title = strip_em(report.get("title", ""))
    pub_time = clean_pubtime(report.get("pubTimeStr", ""))
    pub_date = pub_time if pub_time else today
    industry = report.get("industryName", "")
    url = f"https://www.fxbaogao.com/detail?id={rid}"

    # 安全文件名：概念名去特殊字符
    safe_concept = re.sub(r'[\\/:*?"<>|]', "_", concept_name)
    safe_title = re.sub(r'[\\/:*?"<>|]', "_", title)[:40]
    filename = f"{stamp}-概念研报-{safe_concept}-{safe_title}-{rid}.md"

    # 段落预览（按 pageNum 排序，合并去重）
    seen_hashes: dict[str, str] = {}
    para_list = []
    for p in paragraphs:
        raw = p.get("content", "")
        clean = strip_em(raw)
        h = hashlib.md5(clean.strip().encode("utf-8")).hexdigest()
        if h not in seen_hashes and clean.strip():
            seen_hashes[h] = clean
            para_list.append({"content": clean, "pageNum": p.get("pageNum", 0)})
    para_list.sort(key=lambda x: x.get("pageNum", 0))
    para_preview = "\n\n".join(p["content"] for p in para_list[:8])  # 最多预览 8 段

    # frontmatter（对齐 finance_industry_sweep 的字段集）
    # category 留空：concept_name 是概念名（如"安防"）不是板块名（如"高端制造"），
    # 填概念名会导致 _finance_normalize_category 返回空 → 落 __pending__。
    # 留空让 _finance_concept_candidate 从正文自动识别概念+板块，路由到正确概念页。
    # concept 字段保留概念名做溯源。
    fm = [
        "---",
        f'title: "概念研报 — {concept_name} — {org} {pub_date}"',
        'type: "concept_research"',
        'domain: "finance"',
        'category: ""',
        f'concept: "{yaml_escape(concept_name)}"',
        f'keyword: "{yaml_escape(concept_name)}"',
        f'crawl_window: "concept-sweep-daily"',
        f'crawled_at: "{now.strftime("%Y-%m-%d %H:%M:%S")}"',
        "sources:",
        f'  - reportId: "{rid}"',
        f'    org: "{yaml_escape(org)}"',
        f'    title: "{yaml_escape(title)}"',
        f'    pubTime: "{yaml_escape(pub_time)}"',
        f'    industryName: "{yaml_escape(industry)}"',
        f'    url: "{url}"',
        f'confidence: "medium"',
        f'status: "seed"',
        f'updated: "{today}"',
        f'created: "{today}"',
        'generated_by: "concept_research_sweep"',
        "---",
        "",
    ]

    body = [
        f"# {concept_name} — {org or '?'} 研报",
        "",
        f"> 来源：fxbaogao concept-sweep | reportId={rid} | 关键词={concept_name}",
        f"> 机构：{org or '?'} | 报告日期：{pub_date}",
        "",
        "## 摘要",
        "",
        summary.strip() if summary else "（无摘要）",
        "",
        "## 内容预览",
        "",
        para_preview if para_preview else "（无段落）",
        "",
        "## 元信息",
        "",
        f"- **概念**: {concept_name}",
        f"- **机构**: {org or '?'}",
        f"- **报告标题**: {title or '?'}",
        f"- **发布日期**: {pub_time or '?'}",
        f"- **报告 ID**: {rid}",
        f"- **行业**: {industry or '?'}",
        "",
        "<!-- AUTO-GENERATED:CONCEPT-SWEEP START -->",
        "<!-- 由 concept_research_sweep.py 生成；只 append 不覆盖 -->",
        "<!-- AUTO-GENERATED:CONCEPT-SWEEP END -->",
        "",
    ]

    return "\n".join(fm) + "\n".join(body), filename


# ── 单概念处理 ────────────────────────────────────────────────────────────
def process_concept(
    concept: dict,
    seen: dict,
    existing_ids: set[int],
    dry_run: bool,
) -> dict:
    """处理一个概念：搜索 → 去重 → 取详情 → 落盘。

    Returns: stats dict {concept, searched, new_reports, written, skipped_dup, errors}
    """
    name = concept["name"]
    stats = {
        "concept": name,
        "searched": 0,
        "new_reports": 0,
        "written": 0,
        "skipped_dup": 0,
        "errors": 0,
    }

    # Stage 1: search
    resp = run_fxbaogao(
        ["search", name, "--time", SEARCH_TIME_WINDOW, "--json"]
    )
    if resp.get("code") != 0:
        print(
            f"  [WARN] 概念 '{name}' search 失败: {resp.get('msg', '')}",
            file=sys.stderr,
        )
        stats["errors"] += 1
        return stats

    items = resp.get("data") or []
    stats["searched"] = len(items)

    # Stage 2: 去重 + 限量
    candidates = []
    for item in items:
        rid = normalize_report_id(item.get("reportId"))
        if rid is None:
            continue
        rid_str = str(rid)
        if rid_str in seen or rid in existing_ids:
            stats["skipped_dup"] += 1
            continue
        candidates.append(item)
        if len(candidates) >= MAX_REPORTS_PER_CONCEPT:
            break

    stats["new_reports"] = len(candidates)

    if dry_run:
        if candidates:
            rids = [normalize_report_id(c.get("reportId")) for c in candidates]
            print(f"  [DRY-RUN] {name}: 将抓 {len(candidates)} 篇, rids={rids}")
        else:
            print(f"  [DRY-RUN] {name}: 搜索 {len(items)} 篇，无新研报")
        return stats

    if not candidates:
        return stats

    # Stage 3: 逐篇取 paragraph 详情 + 落盘
    MACRAW_CONCEPT_STOCK.mkdir(parents=True, exist_ok=True)
    for item in candidates:
        rid = normalize_report_id(item.get("reportId"))
        rid_str = str(rid)

        # paragraph API（限速）
        para_resp = run_fxbaogao(
            ["paragraph", rid_str, "--keyword", name, "--json"]
        )
        time.sleep(PARAGRAPH_SLEEP_SEC)

        if para_resp.get("code") != 0:
            print(
                f"  [WARN] {name} rid={rid_str} paragraph 失败: "
                f"{para_resp.get('msg', '')}",
                file=sys.stderr,
            )
            # paragraph 失败不阻断：用 search 结果里的 paragraphs 兜底
            data = {}
        else:
            data = para_resp.get("data") or {}

        summary = strip_fence(strip_em(data.get("summary") or ""))
        paragraphs = data.get("paragraphs") or []

        # search 结果自带的 paragraphs 兜底（已含 <em>，会再 strip 一次）
        if not paragraphs:
            paragraphs = item.get("paragraphs") or []

        # 兜底 summary：search 结果无 summary 时用标题+机构拼一句
        if not summary:
            summary = f"{item.get('title', '')}（{item.get('orgName', '')}）"

        content, filename = build_raw_md(name, item, summary, paragraphs)
        out_path = MACRAW_CONCEPT_STOCK / filename

        # 落盘前最后确认无同名（并发安全）
        if out_path.exists():
            stats["skipped_dup"] += 1
            continue

        out_path.write_text(content, encoding="utf-8")
        stats["written"] += 1

        # 记入 seen
        seen[rid_str] = {
            "concept": name,
            "title": strip_em(item.get("title", "")),
            "ingested_at": datetime.now().isoformat(timespec="seconds"),
        }

    return stats


# ── 主流程 ────────────────────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(description="每日随机概念研报扫描")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印采样结果和将抓的 reportId，不落盘不抓 paragraph",
    )
    args = parser.parse_args()

    # 幂等：同日已有当日文件则跳过
    if not args.dry_run and has_today_files():
        print(
            f"[SKIP] concept-stock/ 已有今日({datetime.now():%Y-%m-%d})文件，跳过",
            file=sys.stderr,
        )
        return 0

    # 1. 加载概念
    try:
        concepts = load_concepts()
    except Exception as e:
        print(f"【ERROR】加载概念列表失败: {e}")
        return 1

    if len(concepts) < SAMPLE_SIZE:
        print(f"【ERROR】概念列表不足 {SAMPLE_SIZE} 个（实际 {len(concepts)}）")
        return 1

    # 2. 每日种子采样（同日幂等）
    today_seed = int(datetime.now().strftime("%Y%m%d"))
    rng = random.Random(today_seed)
    sampled = rng.sample(concepts, SAMPLE_SIZE)

    print(
        f"[concept_research_sweep] {datetime.now():%Y-%m-%d %H:%M} "
        f"采样 {SAMPLE_SIZE} 概念: {[c['name'] for c in sampled]}",
        file=sys.stderr,
    )

    # 3. 去重状态
    seen = load_seen()
    existing_ids = scan_existing_report_ids()

    # 4. 逐概念处理
    # seen 是共享 dict（引用传递），process_concept 写入新 reportId 后，后续概念
    # 的 Stage2 去重（rid_str in seen）立即可见，天然防同次任务内重复。
    # existing_ids 仅用于跨进程/文件名层面的二重保险。
    all_stats = []
    for concept in sampled:
        s = process_concept(concept, seen, existing_ids, args.dry_run)
        all_stats.append(s)

    # 5. 保存 seen（滚动 90 天）
    if not args.dry_run:
        save_seen(seen)

    # 6. 汇总（stderr，不触发 cron 推送）
    total_written = sum(s["written"] for s in all_stats)
    total_skipped = sum(s["skipped_dup"] for s in all_stats)
    total_errors = sum(s["errors"] for s in all_stats)
    print(
        f"[concept_research_sweep] 完成: 写入 {total_written} 篇, "
        f"跳过重复 {total_skipped} 篇, 错误 {total_errors} 个概念",
        file=sys.stderr,
    )

    # 成功静默：无 stdout。只有严重失败才 echo 到 stdout 触发推送。
    # 判定失败：所有概念都出错（搜索全挂）
    if total_errors == SAMPLE_SIZE and total_written == 0 and not args.dry_run:
        print(
            f"【ERROR】concept-research-sweep: 全部 {SAMPLE_SIZE} 个概念搜索失败，"
            f"0 篇写入。stats={json.dumps(all_stats, ensure_ascii=False)}"
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
