#!/usr/bin/env python3
"""finance_industry_sweep.py — finance 行业 wiki 补强采集脚本（朱雀 v2 方案 Step 1 交付）

依据：朱雀 v2 方案 §4 + §6 + Q1/Q2/Q4 主公裁决
- v2 方案：~/.hermes/plans/finance-industry-wiki-supplement-20260622.md
- 矩阵配置：~/.hermes/scripts/rainevo_reading/industry_keyword_matrix.yaml

设计要点：
1. **6 重质量门**（§6.1，无人工 gate 兜底 → 必须严格执行）：
   ① 关键词命中段数 ≥ min_keyword_hits (默认 2)
   ② 机构白名单（11 家头部券商，默认开启 + --allow-all-orgs 可关）
   ③ paragraph summary 字数 ≥ min_summary_chars (默认 600)
   ④ MD5 去重（持久化到 state/rainevo_reading/industry_sweep_md5.json）
   ⑤ 时间窗（last6mon 补强 / last7day 增量；行业基本面研究跨组 last1year）
   ⑥ frontmatter 完整（6 必填字段）
2. **只 append 不覆盖**（§6.1.1）：
   - 写入前 Path.exists() 检查：若已存在 → 跳过 + log warn，**绝不覆盖**
   - 新条目独立 .md 文件，文件名 <industry>__<keyword>__<reportId>__<date>.md
   - 白名单外报告仍写入但 frontmatter confidence: low + status: seed-pending
3. **fxbaogao paragraph summary**（不抓 PDF 全文 — 主公 2026-06-22 决策）
4. **不写死硬代码**（MEMORY 红线）：路径走 env var → state file → default 三层解析
5. **不动现有 4 个 reading 模块**：finance_manifest.py / finance_daily_brief.sh /
   finance_today_brief.sh / finance_topic_report.py / finance_change_push.py
6. **不入 wiki / 不挂 cron / 不跑 sweep**（Step 1 边界）

用法：
    # Step 2 才会跑的调用（当前 Step 1 不执行）
    python3 finance_industry_sweep.py --mode initial --dry-run
    python3 finance_industry_sweep.py --mode initial --industry AI算力 --allow-all-orgs
    python3 finance_industry_sweep.py --mode incremental
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# Try to import yaml (required for matrix parsing)
try:
    import yaml
except ImportError:
    print("ERROR: PyYAML required (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)


# ============================================================================
# Parallelization primitives (玄武 2026-06-22 落地，朱雀方案 §1)
# ============================================================================
# 四把全局锁协调多线程并发安全：
# - PRINT_LOCK        ：stdout/stderr 多线程不交叉
# - MD5_LOCK          ：保护 md5_history.add()（CPython GIL 下原子但显式 Lock 兜底）
# - WRITE_LOCK        ：append-only 写入串行化（同 keyword 重复 / 跨 keyword reportId 冲突兜底）
# - RATE_LIMIT_LOCK   ：rate-limit sleep 串行化（35 路并发 → 全脚本共享同一节奏，server 友好）
PRINT_LOCK = threading.Lock()
MD5_LOCK = threading.Lock()
WRITE_LOCK = threading.Lock()
RATE_LIMIT_LOCK = threading.Lock()


def log(msg: str, lock: threading.Lock = PRINT_LOCK) -> None:
    """线程安全的 print（带时间戳前缀）。所有原 print(flush=True) 调用改用此函数。"""
    with lock:
        ts = datetime.now().strftime("%H:%M:%S")
        print(f"[{ts}] {msg}", flush=True)


# ============================================================================
# Path resolution — 3-tier (MEMORY 红线：不写死硬编码)
# ============================================================================
# Tier 1: 环境变量 (FINANCE_COMPILED_DIR / FINANCE_SWEEP_STATE_DIR)
# Tier 2: state/rainevo_reading/finance_paths.json 里的 key (compiled_dir / sweep_state_dir)
# Tier 3: 默认值（与现有 reading 模块保持一致）

def _find_workspace_root(start: Path) -> Path:
    """Find the Hermes home root from script location (same pattern as finance_manifest.py)."""
    for parent in (start, *start.parents):
        if (parent / "skills" / "rainevo").exists() and (parent / "scripts").exists():
            return parent
    raise RuntimeError(f"无法定位 workspace root: {start}")


def resolve_path(
    env_var: str,
    state_key: str,
    default: Path,
    state_file: Optional[Path] = None,
) -> Path:
    """三层路径解析：env var → state file → default.

    MEMORY 红线：不写死硬编码（端口/路径走三层解析）。

    Args:
        env_var: 环境变量名（Tier 1）
        state_key: state_file 里的 JSON key（Tier 2）
        default: 默认值（Tier 3）
        state_file: state JSON 文件路径；默认 None 时使用 WORKSPACE_ROOT/state/rainevo_reading/finance_paths.json

    Returns:
        解析后的绝对路径
    """
    # Tier 1: env var
    env_val = os.environ.get(env_var)
    if env_val:
        return Path(env_val).expanduser().resolve()

    # Tier 2: state file
    if state_file is None:
        state_file = WORKSPACE_ROOT / "state" / "rainevo_reading" / "finance_paths.json"
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and state_key in data and data[state_key]:
                return Path(data[state_key]).expanduser().resolve()
        except (json.JSONDecodeError, OSError):
            pass

    # Tier 3: default
    return default


# Module-level path constants (resolved lazily in main() to allow env override)
SCRIPT_PATH = Path(__file__).resolve()
WORKSPACE_ROOT = _find_workspace_root(SCRIPT_PATH)
STATE_DIR = WORKSPACE_ROOT / "state" / "rainevo_reading"
COMPILED_DIR = resolve_path(
    env_var="FINANCE_COMPILED_DIR",
    state_key="compiled_dir",
    default=WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "compiled",
)
SWEEP_STATE_DIR = resolve_path(
    env_var="FINANCE_SWEEP_STATE_DIR",
    state_key="sweep_state_dir",
    default=STATE_DIR,
)
MATRIX_PATH = SWEEP_STATE_DIR.parent.parent / "scripts" / "rainevo_reading" / "industry_keyword_matrix.yaml"
MD5_HISTORY_PATH = SWEEP_STATE_DIR / "industry_sweep_md5.json"
MANIFEST_PATH = STATE_DIR / "finance_compiled_manifest.json"
FXBAOGAO_BIN = os.environ.get("FXBAOGAO_BIN") or os.path.expanduser("~/.local/bin/fxbaogao")


# ============================================================================
# Quality gates (6 重门 — 与 industry_keyword_matrix.yaml 的 quality_gates 对齐)
# ============================================================================

def gate_keyword_hits(report: Dict[str, Any], keyword: str, min_hits: int = 2) -> bool:
    """门① 关键词命中段数 ≥ min_hits（去单段广告报告）."""
    paragraphs = report.get("paragraphs", []) or []
    hits = sum(1 for p in paragraphs if keyword in (p.get("content", "") or ""))
    return hits >= min_hits


def gate_org_whitelist(report: Dict[str, Any], whitelist: List[str], allow_all: bool) -> Tuple[bool, bool]:
    """门② 机构白名单（Q4 裁决默认开启；白名单外允许写入但标 confidence=low）.

    Returns:
        (passed, is_whitelist_org): passed=True 即使 allow_all 或 org 在白名单内。
        is_whitelist_org 用于决定 confidence 等级。
    """
    org = (report.get("orgName") or "").strip()
    if allow_all:
        return True, True  # 关闭白名单 → 全部当作白名单内
    in_list = org in whitelist
    return in_list, in_list  # 白名单外 → passed=False（脚本不会写入）


def gate_summary_length(summary: str, min_chars: int = 600) -> bool:
    """门③ paragraph summary 字数 ≥ min_chars（信噪比过低拒绝）."""
    # 清洗后的 summary 长度判断（去 <em>、去空白）
    cleaned = re.sub(r"\s+", "", summary or "")
    return len(cleaned) >= min_chars


def gate_md5_dedup(summary: str, md5_history: Set[str]) -> bool:
    """门④ MD5 去重（命中已有 → 拒绝；防重复入库）."""
    md5 = hashlib.md5((summary or "").encode("utf-8")).hexdigest()
    return md5 not in md5_history


def gate_time_window(report: Dict[str, Any], time_window: str) -> bool:
    """门⑤ 时间窗二次校验（--time 已过滤，这里再校验 pubTime 字段）.

    注：fxbaogao --time 已做主过滤；此函数作为兜底。
    """
    pub_time = report.get("pubTime")  # unix timestamp
    if not pub_time:
        return True  # 无 pubTime 字段，跳过（兜底放行）
    try:
        ts = int(float(pub_time))
    except (ValueError, TypeError):
        return True

    now_ts = int(datetime.now(tz=timezone.utc).timestamp())
    # 按 time_window 名映射最大跨度（秒）
    span_map = {
        "last1day": 86400,
        "last3day": 86400 * 3,
        "last7day": 86400 * 7,
        "last1mon": 86400 * 30,
        "last3mon": 86400 * 90,
        "last6mon": 86400 * 30 * 6,
        "last1year": 86400 * 365,
    }
    span = span_map.get(time_window, 86400 * 30 * 6)  # 默认 6 个月
    return (now_ts - ts) <= span


def gate_frontmatter(entry_text: str, required: List[str]) -> bool:
    """门⑥ frontmatter 完整度（6 必填字段）。"""
    # 只检查 frontmatter 区域（前 800 字符）
    head = entry_text[:800]
    for field in required:
        # 支持 "field:" 或 'field:'
        if not re.search(rf"^{re.escape(field)}\s*:", head, re.MULTILINE):
            return False
    return True


# ============================================================================
# fxbaogao wrapper
# ============================================================================

def run_fxbaogao(
    cmd_args: List[str],
    timeout: int = 30,
    max_retries: int = 3,
) -> Dict[str, Any]:
    """Run fxbaogao CLI and parse JSON output, with 300013 限速 retry.

    朱雀方案（2026-06-22）：限速触发后指数退避 2s/4s/8s，最多 3 次。
    - 仅针对 fxbaogao code 300013（"请求超速"）做 retry；
    - 其他 code 错误仍 fast-fail（保留原有行为）。
    - retry 节奏：2^(attempt+1) 秒，第 1/2/3 次 retry 分别为 2/4/8 秒。

    主公 2026-06-22 决策：走 paragraph summary，不抓 PDF 全文（避免付费/限流）。
    """
    if not Path(FXBAOGAO_BIN).exists():
        raise FileNotFoundError(f"fxbaogao CLI not found: {FXBAOGAO_BIN}")

    # 必须有 FXBAOGAO_API_KEY，否则 fxbaogao 返回 300011（参考 SKILL.md）
    if not os.environ.get("FXBAOGAO_API_KEY"):
        raise EnvironmentError("FXBAOGAO_API_KEY not set (required for fxbaogao CLI)")

    last_error: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        proc = subprocess.run(
            [FXBAOGAO_BIN, *cmd_args, "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=os.environ.copy(),
        )

        # 解析 stdout（即使 returncode != 0 也尝试解析，以便识别 300013）
        result: Optional[Dict[str, Any]] = None
        if proc.stdout:
            try:
                result = json.loads(proc.stdout)
            except json.JSONDecodeError:
                result = None

        # 300013 限速触发 → 指数退避重试
        if isinstance(result, dict) and result.get("code") == 300013:
            if attempt >= max_retries:
                # retry 次数耗尽，抛错
                raise RuntimeError(
                    f"fxbaogao {' '.join(cmd_args)} code=300013 retries exhausted ({max_retries} retries)"
                )
            wait_seconds = 2 ** (attempt + 1)  # 2s / 4s / 8s
            log(
                f"  fxbaogao retry {attempt + 1}/{max_retries}: code=300013 (rate-limit) → sleep {wait_seconds}s"
            )
            time.sleep(wait_seconds)
            last_error = RuntimeError(f"fxbaogao code=300013 after {attempt + 1} retries")
            continue

        # 非 300013 错误：CLI returncode != 0 → fast-fail（保留原行为）
        if proc.returncode != 0:
            err_msg = proc.stderr.strip() or proc.stdout.strip()
            raise RuntimeError(f"fxbaogao {' '.join(cmd_args)} failed: {err_msg[:200]}")

        # returncode==0 但 stdout 非 JSON（兜底）
        if not isinstance(result, dict):
            raise RuntimeError(f"fxbaogao returned no JSON: {proc.stdout[:200]}")

        return result

    # 理论不会到这里；兜底
    raise last_error or RuntimeError(f"fxbaogao {' '.join(cmd_args)} retries exhausted")


def fxbaogao_search(keyword: str, time_window: str, orgs: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """fxbaogao search --keyword --time [--org]. Returns list of report dicts."""
    cmd = ["search", keyword, "--time", time_window]
    if orgs:
        cmd.extend(["--org", ",".join(orgs)])
    result = run_fxbaogao(cmd)
    if result.get("code") != 0:
        raise RuntimeError(f"fxbaogao search returned code={result.get('code')}: {result}")
    return result.get("data", []) or []


def fxbaogao_paragraph(report_id: str, keyword: str) -> Dict[str, Any]:
    """fxbaogao paragraph <reportId> --keyword. Returns {'paragraphs': [...], 'summary': ...}.

    主公决策：使用 paragraph summary 优于 PDF 全文（2026-06-22）。
    """
    cmd = ["paragraph", str(report_id), "--keyword", keyword]
    result = run_fxbaogao(cmd)
    if result.get("code") != 0:
        raise RuntimeError(f"fxbaogao paragraph returned code={result.get('code')}: {result}")
    return result.get("data", {}) or {}


# ============================================================================
# Summary cleaning (参考 fxbaogao-research SKILL.md 的清洗规则)
# ============================================================================

# HTML 标签 + 免责声明 + 水印
DISCLAIMER_PATTERNS = [
    re.compile(r"请仔细阅读本报告末页声明.*?(?=\n|$)", re.MULTILINE),
    re.compile(r"本公司具备证券投资咨询业务资格.*?(?=\n|$)", re.MULTILINE),
    re.compile(r"本报告仅供.*?(?=\n|$)", re.MULTILINE),
    re.compile(r"风险提示及法律声明.*?(?=\n|$)", re.MULTILINE),
]
EM_TAG_RE = re.compile(r"</?em>", re.IGNORECASE)
PAGE_NUM_RE = re.compile(r"^\s*P\.\d+\s*$", re.MULTILINE)
GSZQ_WATERMARK_RE = re.compile(r"^.*gszqdatemark.*$", re.MULTILINE)


def clean_summary_text(raw_text: str) -> str:
    """清洗 paragraph summary：strip <em>、去免责声明、去水印、合并空行."""
    if not raw_text:
        return ""
    text = raw_text
    # 1. strip <em></em>
    text = EM_TAG_RE.sub("", text)
    # 2. 去页码 / 水印
    text = PAGE_NUM_RE.sub("", text)
    text = GSZQ_WATERMARK_RE.sub("", text)
    # 3. 去免责声明（多次匹配）
    for pat in DISCLAIMER_PATTERNS:
        text = pat.sub("", text)
    # 4. 合并连续 3+ 空行为 2 个
    text = re.sub(r"\n{3,}", "\n\n", text)
    # 5. 去首尾空白
    text = text.strip()
    return text


def extract_summary_from_paragraphs(para_data: Dict[str, Any]) -> str:
    """从 fxbaogao paragraph 返回的 data 中提取 summary.

    优先取 'summary' 字段；若没有则拼接 'paragraphs[].content'。
    """
    if not isinstance(para_data, dict):
        return ""
    summary = para_data.get("summary")
    if summary and isinstance(summary, str):
        return summary
    # fallback：拼接所有 paragraphs 的 content
    paragraphs = para_data.get("paragraphs", []) or []
    return "\n\n".join((p.get("content", "") or "") for p in paragraphs)


# ============================================================================
# Matrix loader
# ============================================================================

def load_keyword_matrix(matrix_path: Path) -> Dict[str, Any]:
    """读 industry_keyword_matrix.yaml."""
    if not matrix_path.exists():
        raise FileNotFoundError(f"keyword matrix not found: {matrix_path}")
    with open(matrix_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"invalid matrix yaml: {matrix_path}")
    return data


def load_md5_history(md5_path: Path) -> Set[str]:
    """加载历史 MD5 去重集合."""
    if not md5_path.exists():
        return set()
    try:
        data = json.loads(md5_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "md5_set" in data:
            return set(data["md5_set"])
        if isinstance(data, list):
            return set(data)
    except (json.JSONDecodeError, OSError):
        pass
    return set()


def save_md5_history(md5_path: Path, md5_set: Set[str]) -> None:
    """持久化 MD5 去重集合."""
    md5_path.parent.mkdir(parents=True, exist_ok=True)
    md5_path.write_text(
        json.dumps(
            {
                "updated_at": datetime.now(tz=timezone.utc).isoformat(),
                "count": len(md5_set),
                "md5_set": sorted(md5_set),
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )


# ============================================================================
# Wiki entry builder
# ============================================================================

def build_wiki_entry(
    industry: str,
    subcategory: str,
    keyword: str,
    report_meta: Dict[str, Any],
    summary: str,
    time_window_used: str,
    in_whitelist: bool,
) -> Tuple[str, str]:
    """生成 yaml frontmatter + body 的 markdown.

    Returns:
        (entry_text, filename) — filename 格式 <industry>__<keyword>__<reportId>__<date>.md
    """
    # report_id 安全转换（fxbaogao 报告 ID 是浮点数，如 5.484504e+06）
    try:
        report_id_int = int(float(report_meta.get("reportId", 0)))
        report_id_str = str(report_id_int)
    except (ValueError, TypeError):
        report_id_str = str(report_meta.get("reportId", "unknown"))

    # 报告日期
    pub_time_str = report_meta.get("pubTimeStr", "")
    pub_date = pub_time_str[:10] if pub_time_str else datetime.now().strftime("%Y-%m-%d")
    # 文件名日期用入库日期（pubTime 缺失时兜底）
    ingest_date = datetime.now().strftime("%Y-%m-%d")

    # 文件名
    safe_keyword = re.sub(r'[\\/:*?"<>|]', '_', keyword)
    safe_subcat = re.sub(r'[\\/:*?"<>|]', '_', subcategory) if subcategory else "default"
    filename = f"{industry}__{safe_keyword}__{report_id_str}__{ingest_date}.md"

    # frontmatter（6 必填字段 + 3 辅助）
    confidence = "medium" if in_whitelist else "low"
    status = "seed" if in_whitelist else "seed-pending"
    sources = [
        {
            "reportId": report_id_str,
            "org": report_meta.get("orgName", ""),
            "title": report_meta.get("title", ""),
            "pubTime": pub_time_str,
            "pubTimeUnix": report_meta.get("pubTime", 0),
            "industryName": report_meta.get("industryName", ""),
            "url": f"https://www.fxbaogao.com/detail?id={report_id_str}",
        }
    ]

    # ⚠️ 注意：keyword/industry 等值中可能含中文+特殊字符，yaml 用引号包
    frontmatter_lines = [
        "---",
        f'title: "{industry}/{safe_subcat} 行业研报 — {report_meta.get("orgName", "")} {pub_date}"',
        'type: "industry_sweep"',
        'domain: "finance"',
        f'category: "{industry}"',
        f'subcategory: "{safe_subcat}"',
        f'industry: "{industry}"',
        f"sources:",
        f"  - reportId: \"{report_id_str}\"",
        f'    org: "{report_meta.get("orgName", "")}"',
        f'    title: "{report_meta.get("title", "")}"',
        f'    pubTime: "{pub_time_str}"',
        f'    url: "https://www.fxbaogao.com/detail?id={report_id_str}"',
        f'confidence: "{confidence}"',
        f'status: "{status}"',
        f'updated: "{ingest_date}"',
        f'created: "{ingest_date}"',
        'generated_by: "finance_industry_sweep"',
        f'sweep_mode: "initial"',
        f'keyword: "{keyword}"',
        f'time_window: "{time_window_used}"',
        "---",
        "",
    ]
    frontmatter = "\n".join(frontmatter_lines)

    # body
    body_lines = [
        f"# {industry}/{safe_subcat} — {report_meta.get('orgName', '?')} 研报",
        "",
        f"> 来源：fxbaogao paragraph summary | reportId={report_id_str} | 关键词={keyword} | 时间窗={time_window_used}",
        f"> 机构：{report_meta.get('orgName', '?')} | 报告日期：{pub_date}",
        "",
        "## 摘要",
        "",
        summary,
        "",
        "## 元信息",
        "",
        f"- **行业**: {industry}",
        f"- **子赛道**: {safe_subcat}",
        f"- **关键词**: {keyword}",
        f"- **机构**: {report_meta.get('orgName', '?')}",
        f"- **报告标题**: {report_meta.get('title', '?')}",
        f"- **发布日期**: {pub_time_str or '?'}",
        f"- **报告 ID**: {report_id_str}",
        f"- **确定性**: {confidence} ({'白名单内' if in_whitelist else '🟡 白名单外'})",
        f"- **入库模式**: 候补 wiki（独立文件；finance_manifest.py rglob 自动纳入）",
        "",
        "<!-- AUTO-GENERATED:INDUSTRY-SWEEP START -->",
        "<!-- 由 finance_industry_sweep.py 生成（朱雀 v2 方案 Step 1 交付）",
        "     只 append 不覆盖；如需修改请新建条目或修改 matrix 后重新 sweep -->",
        "<!-- AUTO-GENERATED:INDUSTRY-SWEEP END -->",
        "",
    ]
    body = "\n".join(body_lines)

    return frontmatter + body, filename


# ============================================================================
# Append-only writer (§6.1.1 关键保护)
# ============================================================================

def write_candidate(
    industry: str,
    filename: str,
    entry_text: str,
    dry_run: bool = False,
) -> Optional[Path]:
    """候补 wiki 直接写入 compiled/<industry>/（v2 裁决，无隔离区）.

    **append-only 保护**：
    1. 写入前 Path.exists() 检查；若已存在 → 跳过 + log warn
    2. **绝不覆盖**现有文件（即使 path 完全相同）
    3. 新条目独立 .md 文件（不是 append 到现有 .md）
    """
    target_dir = COMPILED_DIR / industry
    target_path = target_dir / filename

    # 1. 检查路径在 compiled dir 内（防 path traversal）
    try:
        target_path.resolve().relative_to(COMPILED_DIR.resolve())
    except ValueError:
        raise RuntimeError(f"unsafe path outside compiled dir: {target_path}")

    # 2. **append-only 保护**：绝不覆盖
    if target_path.exists():
        print(
            f"  WARN: append-only protection — skip existing file: {target_path.relative_to(WORKSPACE_ROOT)}",
            file=sys.stderr,
        )
        return None

    if dry_run:
        print(f"  [dry-run] would write: {target_path.relative_to(WORKSPACE_ROOT)} ({len(entry_text)} chars)")
        return target_path  # 不实际写

    # 3. 写入
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path.write_text(entry_text, encoding="utf-8")
    print(f"  wrote: {target_path.relative_to(WORKSPACE_ROOT)} ({len(entry_text)} chars)")
    return target_path


# ============================================================================
# Sweep one (industry, keyword) pair
# ============================================================================

def sweep_keyword(
    industry: str,
    subcategory: str,
    keyword: str,
    time_window: str,
    gates_config: Dict[str, Any],
    org_whitelist: List[str],
    allow_all_orgs: bool,
    md5_history: Set[str],
    dry_run: bool,
    rate_limit_ms: int,
) -> List[Dict[str, Any]]:
    """对单个 (industry, keyword, time_window) 做 sweep，返回写入的 entry meta 列表.

    并行安全：所有共享资源（stdout / 磁盘写 / MD5 set / rate-limit）都加 Lock.
    """
    written: List[Dict[str, Any]] = []

    # 1. fxbaogao search
    orgs = None if allow_all_orgs else org_whitelist
    try:
        reports = fxbaogao_search(keyword, time_window, orgs=orgs)
    except Exception as e:
        log(f"  ERROR: fxbaogao search failed for keyword='{keyword}': {e}")
        return written

    log(f"  search '{keyword}' ({time_window}) → {len(reports)} reports")

    # 2. 6 重门筛选
    min_hits = gates_config.get("min_keyword_hits", 2)
    min_chars = gates_config.get("min_summary_chars", 600)

    for report in reports:
        # 门① 关键词命中
        if not gate_keyword_hits(report, keyword, min_hits=min_hits):
            continue
        # 门② 机构白名单（passed=False 不写入）
        passed, in_whitelist = gate_org_whitelist(report, org_whitelist, allow_all_orgs)
        if not passed:
            continue
        # 门⑤ 时间窗二次校验
        if not gate_time_window(report, time_window):
            continue

        report_id_raw = report.get("reportId")
        if not report_id_raw:
            continue

        # 3. fxbaogao paragraph 获取 summary
        # 朱雀方案关键修复：RATE_LIMIT_LOCK 包裹整个 paragraph 调用（含 subprocess.run + 1.0s sleep 节奏），
        # 而不是只锁 sleep。原实现只锁 sleep → 35 路并发 subprocess.run 同时打 server 触发 300013。
        try:
            with RATE_LIMIT_LOCK:
                para_data = fxbaogao_paragraph(str(report_id_raw), keyword)
                # 锁内补 sleep 节奏（rate_limit_ms 默认 1000ms = 1 QPS，server 容忍线内）
                if rate_limit_ms > 0:
                    time.sleep(rate_limit_ms / 1000.0)
        except Exception as e:
            log(f"  WARN: fxbaogao paragraph failed for reportId={report_id_raw}: {e}")
            continue

        raw_summary = extract_summary_from_paragraphs(para_data)
        summary = clean_summary_text(raw_summary)

        # 门③ summary 长度
        if not gate_summary_length(summary, min_chars=min_chars):
            log(f"  SKIP: reportId={report_id_raw} summary too short ({len(summary)} chars)")
            continue

        # 门④ MD5 去重
        if not gate_md5_dedup(summary, md5_history):
            log(f"  SKIP: reportId={report_id_raw} duplicate MD5")
            continue

        # 4. 构建 wiki entry
        entry_text, filename = build_wiki_entry(
            industry=industry,
            subcategory=subcategory,
            keyword=keyword,
            report_meta=report,
            summary=summary,
            time_window_used=time_window,
            in_whitelist=in_whitelist,
        )

        # 门⑥ frontmatter 完整度（写入前最后校验）
        if not gate_frontmatter(entry_text, gates_config.get("frontmatter_required", [])):
            log(f"  SKIP: reportId={report_id_raw} frontmatter incomplete")
            continue

        # 5. **append-only 写入**（WRITE_LOCK 保护 exists 检查 + write 串行化）
        with WRITE_LOCK:
            written_path = write_candidate(industry, filename, entry_text, dry_run=dry_run)
        # 6. 更新 MD5 历史（仅实际写入时；dry-run 不污染 MD5 history，否则实跑会被门④全部标 duplicate）
        if written_path is not None and not dry_run:
            md5 = hashlib.md5(summary.encode("utf-8")).hexdigest()
            with MD5_LOCK:
                md5_history.add(md5)
            written.append({
                "industry": industry,
                "keyword": keyword,
                "reportId": report.get("reportId"),
                "filename": filename,
                "path": str(written_path.relative_to(WORKSPACE_ROOT)) if not dry_run else f"[dry-run] {filename}",
            })

        # rate limit 已移到 fxbaogao_paragraph 调用处（在 RATE_LIMIT_LOCK 内），
        # 这样 sleep 节奏与 subprocess.run 共享同一锁，server 端只见 1 QPS。
        # （朱雀方案 §1 修复点 3）

    return written


def sweep_one_industry(
    industry: str,
    industry_config: Dict[str, Any],
    matrix_meta: Dict[str, Any],
    args: argparse.Namespace,
    gates_config: Dict[str, Any],
    org_whitelist: List[str],
    md5_history: Set[str],
) -> List[Dict[str, Any]]:
    """对单个 industry 做全 keyword sweep（关键词层 ThreadPoolExecutor 并行）.

    中层并发：ThreadPoolExecutor(max_workers=5)。
    单 keyword 内 report 串行（朱雀方案 §1.2 推荐；不开第三层 ThreadPoolExecutor）。
    关键词级异常隔离：一个 keyword 失败不影响同维度其他 keyword。
    """
    main_kw = industry_config.get("main_keywords", []) or []
    supp_kw = industry_config.get("supplement_keywords", []) or []
    all_keywords = main_kw + supp_kw

    # 时间窗选择：initial → strengthen；incremental → incremental
    tw_config = industry_config.get("time_window", {}) or {}
    if args.mode == "initial":
        time_window = tw_config.get("strengthen", "last6mon")
    else:
        time_window = tw_config.get("incremental", "last7day")

    # 子赛道：优先用 subcategory 参数；否则用 sub_tracks 第一项；都没有用 "default"
    sub_tracks = industry_config.get("sub_tracks", []) or []
    if args.subcategory:
        subcategory = args.subcategory
    elif sub_tracks:
        subcategory = sub_tracks[0]
    else:
        subcategory = "default"

    log(f"[{industry}] mode={args.mode} time_window={time_window} keywords={len(all_keywords)} subcategory={subcategory}")

    written: List[Dict[str, Any]] = []
    # 中层并发：单维度内 keyword 并行
    # 朱雀方案：max_workers 5 → 3（35 路 → 6 路，配合顶层 2 路 = 6 路总并发，RATE_LIMIT_LOCK 包裹整个 paragraph 后 server 端只见 1 QPS）
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix=f"kw-{industry}-") as kw_ex:
        futures = {
            kw_ex.submit(
                sweep_keyword,
                industry,
                subcategory,
                kw,
                time_window,
                gates_config,
                org_whitelist,
                args.allow_all_orgs,
                md5_history,
                args.dry_run,
                args.rate_limit_ms,
            ): kw
            for kw in all_keywords
        }
        for fut in as_completed(futures):
            kw = futures[fut]
            try:
                kw_written = fut.result(timeout=120)  # 单关键词硬超时 120s
                written.extend(kw_written)
            except Exception as e:
                log(f"  KEYWORD FAILED [{industry}/{kw}]: {type(e).__name__}: {e}")

    log(f"[{industry}] wrote {len(written)} candidates")
    return written


# ============================================================================
# Main
# ============================================================================

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Finance industry wiki sweep — 朱雀 v2 方案 Step 1 交付（青龙执行）"
    )
    parser.add_argument(
        "--mode",
        choices=["initial", "incremental"],
        default="initial",
        help="initial=补强（last6mon/last1year）；incremental=增量（last7day）",
    )
    parser.add_argument(
        "--industry",
        default="all",
        help="目标行业（all=7 维度并行）；可选: AI算力, 周期行业, 新能源, 消费医药, 行业基本面研究, 金融地产, 高端制造",
    )
    parser.add_argument(
        "--subcategory",
        default=None,
        help="子赛道名（可选；默认取 sub_tracks[0]）",
    )
    parser.add_argument(
        "--allow-all-orgs",
        action="store_true",
        help="关闭机构白名单（默认 11 家头部开启）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只计算候选数量，不实际写入",
    )
    parser.add_argument(
        "--rate-limit-ms",
        type=int,
        default=1000,
        help="每次 fxbaogao paragraph 调用间隔（ms），防 rate limit（默认 1000，朱雀方案 QPS=1.0）",
    )
    parser.add_argument(
        "--report-path",
        default=os.environ.get("INDUSTRY_SWEEP_REPORT_PATH"),
        help="把 Sweep Summary 同时写入此文件（兜底防 stdout 丢失；默认从 INDUSTRY_SWEEP_REPORT_PATH env 读）",
    )
    return parser.parse_args()


def main() -> int:
    t0 = time.time()
    args = parse_args()

    # 加载矩阵
    matrix = load_keyword_matrix(MATRIX_PATH)
    industries = matrix.get("industries", {}) or {}

    # 加载 MD5 历史（去重）
    md5_history = load_md5_history(MD5_HISTORY_PATH)
    log(f"Loaded MD5 history: {len(md5_history)} hashes (path: {MD5_HISTORY_PATH.relative_to(WORKSPACE_ROOT)})")

    # 机构白名单
    org_wl_config = matrix.get("org_whitelist", {}) or {}
    if org_wl_config.get("default_enabled", True) and not args.allow_all_orgs:
        org_whitelist = org_wl_config.get("brokers", []) or []
        log(f"Org whitelist: {len(org_whitelist)} brokers (default ON; --allow-all-orgs to disable)")
    else:
        org_whitelist = []
        log(f"Org whitelist: DISABLED (--allow-all-orgs or default_enabled=false)")

    # 6 重门配置
    gates_config = matrix.get("quality_gates", {}) or {}

    # 选择 industries
    if args.industry == "all":
        target_industries = list(industries.keys())
    elif args.industry in industries:
        target_industries = [args.industry]
    else:
        log(f"ERROR: unknown industry '{args.industry}'. Available: {list(industries.keys())}")
        return 2

    log(f"Target industries: {target_industries}")
    log(f"Mode: {args.mode} | Dry-run: {args.dry_run} | Rate-limit: {args.rate_limit_ms}ms")
    log(f"Compiled dir: {COMPILED_DIR.relative_to(WORKSPACE_ROOT)}")
    log(f"State dir:    {SWEEP_STATE_DIR.relative_to(WORKSPACE_ROOT)}")

    # 跑 sweep — 顶层并发：维度并行
    # 朱雀方案：max_workers 7 → 2（35 路 → 6 路，瞬时并发下降，避免 300013 限速）
    all_written: List[Dict[str, Any]] = []
    max_workers = 2 if args.industry == "all" else 1   # 单维度时不浪费线程
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="industry-") as ex:
        futures = {
            ex.submit(
                sweep_one_industry,
                ind,
                industries[ind],
                matrix.get("metadata", {}),
                args,
                gates_config,
                org_whitelist,
                md5_history,
            ): ind
            for ind in target_industries
        }
        for fut in as_completed(futures):
            ind = futures[fut]
            try:
                written = fut.result(timeout=540)  # 单维度硬超时 540s，留 60s 给汇总
                all_written.extend(written)
            except Exception as e:
                log(f"INDUSTRY FAILED [{ind}]: {type(e).__name__}: {e}")

    # 持久化 MD5 历史（dry-run 不持久化：避免污染；只有实跑才记录实际入库的去重指纹）
    if not args.dry_run:
        save_md5_history(MD5_HISTORY_PATH, md5_history)

    elapsed = time.time() - t0

    # ====== 汇总（必须执行）======
    by_industry: Dict[str, int] = {}
    by_keyword: Dict[str, int] = {}
    for w in all_written:
        by_industry[w["industry"]] = by_industry.get(w["industry"], 0) + 1
        by_keyword[f"{w['industry']}/{w['keyword']}"] = by_keyword.get(
            f"{w['industry']}/{w['keyword']}", 0
        ) + 1

    summary_lines = [
        "=== Sweep Summary ===",
        f"Mode: {args.mode}",
        f"Dry-run: {args.dry_run}",
        f"Rate-limit: {args.rate_limit_ms}ms",
        f"Industries swept: {len(target_industries)}",
        f"Candidates written: {len(all_written)}",
        f"MD5 history size: {len(md5_history)}",
        f"Elapsed: {elapsed:.1f}s",
        "By industry:",
    ]
    for ind, n in sorted(by_industry.items()):
        summary_lines.append(f"  - {ind}: {n}")
    if not by_industry:
        summary_lines.append("  - (none)")
    summary_lines.append("By keyword (top 20):")
    for k, n in sorted(by_keyword.items(), key=lambda x: -x[1])[:20]:
        summary_lines.append(f"  - {k}: {n}")
    if not by_keyword:
        summary_lines.append("  - (none)")

    summary_text = "\n".join(summary_lines)

    # 1) stdout（务必输出，便于直接抓取）
    print(summary_text, flush=True)

    # 2) tmp 文件（防止 stdout 丢失兜底）—— 玄武 2026-06-22 落地（朱雀方案 §7.2 改进）
    if args.report_path:
        try:
            report_path = Path(args.report_path)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(summary_text + "\n", encoding="utf-8")
            log(f"Report also written to: {report_path}")
        except Exception as e:
            log(f"WARN: failed to write report to {args.report_path}: {e}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())