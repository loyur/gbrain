#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skill_index_collector.py — Hermes Skill 综合评价 / 分类 / 报告器

独立运行:
    python3 ~/.hermes/scripts/skill_index_collector.py            # 默认 dry-run
    python3 ~/.hermes/scripts/skill_index_collector.py --apply    # 真正执行 disable/enable 移动

功能:
  1) 扫描 ~/.hermes/skills/ 下所有 SKILL.md (含 .disabled/ 子目录), 解析 frontmatter
     获取 name / description / tags / related_skills
  2) 读取 ~/.hermes/skills/.usage.json 获取 curator 计数
     (use_count / view_count / patch_count / pinned / 各类时间戳)
  3) 只读查询 ~/.hermes/state.db, 统计过去 30/90/365 天内 skill_view 调用次数
  4) 调用 skill_lint.py 对每个 skill 做静态质量检查 + broken reference 检测,
     计算 quality_score (0-100)
  5) 五档分类: core / occasional / standby / unused / cleanup
     —— 前四档基于使用频率; cleanup 在 unused 基础上叠加 (长期闲置 + 低质量 + 无依赖保护)
  6) 综合评分 = frequency_score + quality_score 归一化加权
  7) state.json 持久化每个 skill 连续 unused 期数 (跨次运行累计)
  8) 自动 disable (active + 连续 3 期 unused + 非 pinned) / 自动恢复
     (disabled 但 90d 内有 skill_view 命中)
     —— 默认 dry-run 只报告; 加 --apply 才真正移动目录
     —— cleanup 档永远只标记不执行 (遵守红线: 不自动删除)
  9) 输出 reports/skill-index/ 下:
       latest.json / YYYY-MM-DD.json / latest.md / diff-latest.md
"""

import os
import sys
import json
import sqlite3
import time
import re
import shutil
import argparse
import types
from datetime import datetime, timezone
from collections import defaultdict

try:
    import yaml  # frontmatter 解析 (环境自带 PyYAML 6.0.3)
except Exception:  # pragma: no cover
    yaml = None

# 复用同目录的 skill_lint.py 做静态质量门禁 (纯标准库, 无外部依赖)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from skill_lint import lint_skill  # noqa: E402
    _LINT_OK = True
    _LINT_IMPORT_ERR = None
except Exception as _e:  # pragma: no cover
    _LINT_OK = False
    _LINT_IMPORT_ERR = str(_e)


# ============================================================
# 路径与常量
# ============================================================
HOME = os.path.expanduser("~")
SKILLS_DIR = os.path.join(HOME, ".hermes", "skills")
USAGE_FILE = os.path.join(SKILLS_DIR, ".usage.json")
STATE_DB = os.path.join(HOME, ".hermes", "state.db")
REPORT_DIR = os.path.join(HOME, ".hermes", "reports", "skill-index")
STATE_FILE = os.path.join(REPORT_DIR, "state.json")
LATEST_JSON = os.path.join(REPORT_DIR, "latest.json")
LATEST_MD = os.path.join(REPORT_DIR, "latest.md")
DIFF_MD = os.path.join(REPORT_DIR, "diff-latest.md")

DAY = 86400.0
# 扫描时跳过的路径片段: 归档 / 缓存 / 测试脚手架, 都不是真实用户 skill
SKIP_PATH_TOKENS = (
    "/.archive/", "/.hub/", "/logs/", "/.curator_backups/",
    "/test/", "/fixtures/", "/examples/",
)

# cleanup 建议卸载阈值: unused 且连续闲置 >= 此期数 才进入 cleanup 候选 (默认 6 ≈ 6 周)
CLEANUP_UNUSED_THRESH = 6
# cleanup 候选的质量门槛: quality_score < 此值 或有 lint error 视为低质量
CLEANUP_QUALITY_THRESH = 40
# 新 skill 豁免阈值: 创建 <= 此天数的新 skill 即使零调用也不判 unused (归 standby)
# 避免 06-25 那批新建 skill 在尚未产生 skill_view 记录前被误判 unused → 3 期后被自动 disable
NEW_SKILL_GRACE_DAYS = 30

# cron 自动闭环识别: no_agent 脚本目录 (cron job 的 script 字段实际落点)
CRON_NO_AGENT_DIR = os.path.join(HOME, ".hermes", "scripts", "cron", "no_agent")
# 顶层脚本 → skill 的强关联映射 (cron 脚本调用顶层 scripts/*.py 时, 按此映射回填 skill 引用)
TOPLEVEL_SCRIPT_SKILL = {
    "postcrawl_refine.py": "news-data-refine",
    "wiki_compile_router.py": "rainevo",
    "github_ai_hotspots.py": "rainevo",
    "review_gate.sh": "hermes-review-gate",
}

# 质量分扣分权重 (quality_score 公式, base=100)
QUALITY_PENALTY = {
    "lint_error": 25,       # 每个 lint error 扣分
    "lint_warn": 5,         # 每个 lint warn 扣分
    "no_frontmatter": 30,   # 缺 frontmatter 重扣
    "no_description": 20,   # 缺 description
    "broken_ref": 8,        # 每个 broken reference
}

# lint opts (skill_lint.lint_skill 需要; allow_127=True 避免对内部 skill 误报内网地址)
_LINT_OPTS = types.SimpleNamespace(
    max_lines=500,
    max_tokens=5000,
    max_desc_len=300,
    max_code_lines=20,
    strict=False,
    allow_127=True,
)

# quality_score 计算时忽略的 lint code (这些是门禁专用, 不反映"可维护性质量"):
#   TOO_MANY_LINES — 大型核心 skill 行数高是正常的, 不扣质量分
#   SENSITIVE_KEYWORD / SENSITIVE_KEYWORD_CN / SENSITIVE_NETWORK — 常为反面教材示例, 误报多
QUALITY_IGNORE_CODES = {
    "TOO_MANY_LINES", "SENSITIVE_KEYWORD", "SENSITIVE_KEYWORD_CN", "SENSITIVE_NETWORK",
}

# 正文里相对路径引用的正则: references/xxx.md modules/yyy.md 等
_REF_PATH_RE = re.compile(r'\b(references|modules|scripts|docs)/([\w./-]+\.md)\b')

# 对外报告档位映射: 内部 5 档 (core/occasional/standby/unused/cleanup) → 报告 4 档。
# unused (长期未用但质量还行) 归并入 standby, 报告呈现「常用/偶尔用/备用/建议卸载」4 档。
# 注意: 内部 classify() 仍返回 unused — auto-disable / cleanup 判定依赖它,
# 仅在 build_report / write_md / 终端摘要 层用 report_class 归并。
def report_class(internal_cls):
    return "standby" if internal_cls == "unused" else internal_cls


# ============================================================
# 小工具
# ============================================================
def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def iso_to_epoch(s):
    """ISO8601 字符串 -> epoch 秒; 失败 / 空值返回 None"""
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def epoch_to_date(e):
    if not e:
        return "-"
    try:
        return datetime.fromtimestamp(e, tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return "-"


def short(s, n=80):
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# ============================================================
# 1) frontmatter 解析
# ============================================================
_FM_RE = re.compile(r"^---[ \t]*\n(.*?)\n---[ \t]*\n?", re.DOTALL | re.MULTILINE)


def parse_frontmatter(path):
    """解析 SKILL.md frontmatter, 返回 (name, description, tags, related_skills, automation_role)"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return None, None, [], [], None

    # 优先用 yaml 解析 frontmatter 块
    m = _FM_RE.search(text)
    if m and yaml:
        try:
            data = yaml.safe_load(m.group(1)) or {}
            if isinstance(data, dict):
                name = data.get("name")
                desc = data.get("description")
                meta = data.get("metadata") or {}
                hermes = meta.get("hermes") or {} if isinstance(meta, dict) else {}
                tags = hermes.get("tags") or data.get("tags") or []
                related = hermes.get("related_skills") or data.get("related_skills") or []
                if not isinstance(tags, list):
                    tags = [tags] if tags else []
                if not isinstance(related, list):
                    related = [related] if related else []
                role = data.get("automation_role") or hermes.get("automation_role")
                return name, desc, [str(t) for t in tags], [str(r) for r in related], role
        except Exception:
            pass  # 解析失败则走正则兜底

    # 正则兜底 (无 yaml 或 yaml 解析失败时, 至少抽出 name / description / automation_role)
    def gfirst(pat):
        mm = re.search(pat, text, re.MULTILINE)
        return mm.group(1).strip() if mm else None

    name = gfirst(r"^name:\s*(.+)$")
    desc = gfirst(r'^description:\s*"([^"\n]+)"') or gfirst(r"^description:\s*(.+)$")
    role = gfirst(r"^automation_role:\s*(.+)$")
    return name, desc, [], [], role


# ============================================================
# 1b) 静态质量评估 (复用 skill_lint.py) + broken reference 检测
# ============================================================
def lint_one(skill_md_path):
    """对单个 SKILL.md 跑 skill_lint, 返回质量维度 dict。
    若 skill_lint import 失败则返回空维度 (quality_score 走中性默认)。"""
    out = {
        "lint_errors": 0, "lint_warns": 0, "lint_issues": [],
        "qual_error_count": 0, "qual_warn_count": 0,
        "has_frontmatter": False, "frontmatter_keys": [],
        "lines": 0, "tokens_estimated": 0, "code_blocks": 0,
        "broken_ref_count": 0, "broken_refs": [],
        "has_description": False,
        "quality_score": 60,  # 中性默认 (无 lint 时给及格分)
    }
    if not _LINT_OK:
        return out
    try:
        with open(skill_md_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception:
        return out

    try:
        r = lint_skill(content, skill_md_path, _LINT_OPTS)
    except Exception:
        return out

    out["lint_errors"] = r.error_count
    out["lint_warns"] = r.warn_count
    # 只保留 error + warn 级别的 code (info 太多噪音)
    out["lint_issues"] = [
        {"code": i.code, "severity": i.severity}
        for i in r.issues if i.severity in ("error", "warn")
    ]
    # 质量评分用的 error/warn 计数: 排除门禁专用 code (行数/敏感词示例), 只保留结构性问题
    qual_issues = [i for i in r.issues
                   if i.code not in QUALITY_IGNORE_CODES and i.severity in ("error", "warn")]
    out["qual_error_count"] = sum(1 for i in qual_issues if i.severity == "error")
    out["qual_warn_count"] = sum(1 for i in qual_issues if i.severity == "warn")
    stats = r.stats or {}
    out["has_frontmatter"] = bool(stats.get("has_frontmatter"))
    out["frontmatter_keys"] = stats.get("frontmatter_keys", [])
    out["lines"] = stats.get("lines", 0)
    out["tokens_estimated"] = stats.get("tokens_estimated", 0)
    out["code_blocks"] = stats.get("code_blocks", 0)
    out["has_description"] = bool(_desc_from_content(content))

    # broken reference 检测: 扫正文里 references/x.md 等引用, 校验文件是否存在
    skill_dir = os.path.dirname(skill_md_path)
    for m in _REF_PATH_RE.finditer(content):
        rel = os.path.join(m.group(1), m.group(2))
        target = os.path.join(skill_dir, rel)
        if not os.path.isfile(target):
            out["broken_ref_count"] += 1
            if len(out["broken_refs"]) < 10:  # 最多记 10 个, 避免超大输出
                out["broken_refs"].append(rel)

    # quality_score 公式 (base=100, 逐项扣分, clamp [0,100])
    # 用过滤后的 qual_error_count/qual_warn_count (排除行数/敏感词示例等门禁专用项)
    q = 100
    q -= min(out["qual_error_count"], 3) * QUALITY_PENALTY["lint_error"]
    q -= min(out["qual_warn_count"], 4) * QUALITY_PENALTY["lint_warn"]
    if not out["has_frontmatter"]:
        q -= QUALITY_PENALTY["no_frontmatter"]
    if not out["has_description"]:
        q -= QUALITY_PENALTY["no_description"]
    # broken ref 扣分设上限 (集成类 skill 可能引用大量外部 docs, 避免单维度打穿)
    q -= min(out["broken_ref_count"], 5) * QUALITY_PENALTY["broken_ref"]
    out["quality_score"] = max(0, min(100, q))
    return out


def _desc_from_content(content):
    """从 frontmatter 或正文抽 description (用于质量判定)"""
    m = _FM_RE.search(content)
    if m and yaml:
        try:
            data = yaml.safe_load(m.group(1)) or {}
            if isinstance(data, dict) and data.get("description"):
                return data.get("description")
        except Exception:
            pass
    mm = re.search(r'^description:\s*(.+)$', content, re.MULTILINE)
    return mm.group(1).strip() if mm else None


# ============================================================
# 2) 扫描 skill 目录
# ============================================================
def scan_skills(skills_dir):
    """递归扫描 SKILL.md, 返回 skill 记录列表"""
    out = []
    if not os.path.isdir(skills_dir):
        return out
    for root, dirs, files in os.walk(skills_dir):
        rel = os.path.relpath(root, skills_dir)
        full_rel = "/" + rel.replace(os.sep, "/") + "/"
        # 命中跳过片段则整棵子树剪掉
        if any(tok in full_rel for tok in SKIP_PATH_TOKENS):
            dirs[:] = []
            continue
        if "SKILL.md" not in files:
            continue
        path = os.path.join(root, "SKILL.md")
        norm = path.replace(os.sep, "/")
        if any(tok in norm for tok in SKIP_PATH_TOKENS):
            continue

        name, desc, tags, related, automation_role = parse_frontmatter(path)
        dir_name = os.path.basename(root)
        if not name:
            name = dir_name  # 无 frontmatter 则用目录名

        disabled = "/.disabled/" in norm
        parts = rel.replace(os.sep, "/").split("/")
        category = parts[0] if parts and parts[0] != "." else ""

        out.append({
            "name": name,
            "name_lower": name.lower(),
            "dir_name": dir_name,
            "description": short(desc, 200) if isinstance(desc, str) else (short(str(desc), 200) if desc else ""),
            "tags": tags,
            "related_skills": related,
            "disabled": disabled,
            "category": category,
            "automation_role": automation_role,
            "path": os.path.relpath(root, HOME),
            "abs_path": root,
            "created_epoch": get_created_epoch(path),
        })
    return out


def dedup_skills(skills):
    """按 name_lower 去重: 同名 skill 保留路径最短者 (原始位置), 丢弃更深的镜像副本
    (典型场景: rainevo/gbrain/skills/ 是从 devops / software-development 等收获来的镜像)"""
    best = {}
    dropped = []
    for s in skills:
        nl = s["name_lower"]
        depth = len([p for p in s["path"].split("/") if p and p != "."])
        cur = best.get(nl)
        if cur is None or depth < cur[0]:
            if cur is not None:
                dropped.append((cur[1]["name"], cur[1]["path"]))
            best[nl] = (depth, s)
        else:
            dropped.append((s["name"], s["path"]))
    return [v[1] for v in best.values()], dropped


def filter_submodules(skills):
    """排除 path 是其他已收录 skill path 前缀的 submodule（父 skill 已收录时不重复 disable）

    背景: scan_skills 递归扫描会收录嵌套在父 skill 目录下的子模块（如 SupremeFormless/modules/strategies），
    而 dedup_skills 只按 name_lower 去重, 不同名子模块会保留, 导致 disable_list 同时包含父子 skill,
    _apply_disable 按 os.walk 顺序处理时先搬走父目录, 子目录 src 变悬挂触发 FileNotFoundError,
    甚至把整个父 skill 体系破坏。
    修复: 若某 skill 的 path 是另一个 skill path 的前缀子路径, 则视为 submodule 排除。
    """
    paths = [s["path"] for s in skills]
    out = []
    for s in skills:
        is_sub = any(
            p != s["path"] and s["path"].startswith(p.rstrip("/") + "/")
            for p in paths
        )
        if not is_sub:
            out.append(s)
    return out


# ============================================================
# 3) .usage.json (curator 计数)
# ============================================================
def _norm_usage_entry(e):
    return {
        "use_count": e.get("use_count") or 0,
        "view_count": e.get("view_count") or 0,
        "patch_count": e.get("patch_count") or 0,
        "pinned": bool(e.get("pinned")),
        "state": e.get("state"),
        "last_used_at": e.get("last_used_at"),
        "last_viewed_at": e.get("last_viewed_at"),
        "last_patched_at": e.get("last_patched_at"),
        "created_at": e.get("created_at"),
    }


def load_usage():
    """读取 .usage.json, 按小写名合并 (处理大小写变体如 SupremeFormless / supremeformless)"""
    if not os.path.isfile(USAGE_FILE):
        return {}
    try:
        raw = json.load(open(USAGE_FILE, "r", encoding="utf-8"))
    except Exception:
        return {}
    merged = {}
    for key, e in raw.items():
        lk = key.lower()
        entry = _norm_usage_entry(e if isinstance(e, dict) else {})
        if lk in merged:
            cur = merged[lk]
            cur["use_count"] += entry["use_count"]
            cur["view_count"] += entry["view_count"]
            cur["patch_count"] += entry["patch_count"]
            cur["pinned"] = cur["pinned"] or entry["pinned"]
            # 各类时间取更晚者
            for f in ("last_used_at", "last_viewed_at", "last_patched_at", "created_at"):
                a, b = iso_to_epoch(cur.get(f)), iso_to_epoch(entry.get(f))
                if b and (a is None or b > a):
                    cur[f] = entry.get(f)
            if cur.get("state") != "active" and entry.get("state") == "active":
                cur["state"] = "active"
        else:
            merged[lk] = entry
    return merged


# ============================================================
# 4) state.db skill_view 调用统计 (只读)
# ============================================================
_NAME_RE = re.compile(r'"name"\s*:\s*"([^"]+)"')


def load_session_usage(db_path, now):
    """只读查询 state.db, 统计每个 skill 在 30/90/365 天内的 skill_view 次数与最近命中时间"""
    usage = defaultdict(lambda: {"use30": 0, "use90": 0, "use365": 0, "last_ts": 0.0})
    if not os.path.isfile(db_path):
        return {}, "state.db 不存在"
    cutoff365 = now - 365 * DAY
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True, timeout=10)
        rows = con.execute(
            "SELECT content, timestamp FROM messages "
            "WHERE tool_name='skill_view' AND timestamp >= ?",
            (cutoff365,),
        ).fetchall()
        con.close()
    except Exception as e:
        return {}, "state.db 查询失败: %s" % e

    n_total = n_ok = n_fail = 0
    for content, ts in rows:
        n_total += 1
        name = None
        if content:
            try:
                name = json.loads(content).get("name")
            except Exception:
                mm = _NAME_RE.search(content)  # content 被截断时正则兜底
                name = mm.group(1) if mm else None
        if not name:
            n_fail += 1
            continue
        n_ok += 1
        u = usage[name.lower()]
        dt = now - ts
        if dt <= 30 * DAY:
            u["use30"] += 1
        if dt <= 90 * DAY:
            u["use90"] += 1
        u["use365"] += 1
        if ts > u["last_ts"]:
            u["last_ts"] = ts
    return dict(usage), "ok (rows=%d ok=%d fail=%d)" % (n_total, n_ok, n_fail)


# ============================================================
# 4b) cron 自动闭环引用扫描 (识别哪些 skill 进了自动闭环)
# ============================================================
# 匹配 cron 脚本里的 skill 路径引用: skills/<X>/ 或 skills/<X>/<Y>/
_CRON_SKILL_PATH_RE = re.compile(r'skills/([\w.\-]+)(?:/([\w.\-]+))?/')


def scan_cron_skill_refs(skills_dir=SKILLS_DIR):
    """扫描 cron no_agent 脚本, 统计每个 skill 被自动闭环引用的次数

    cron 脚本通过路径引用 skill (如 skills/SupremeFormless/scripts/...),
    不经过 skill_view 计数。本函数补这个盲区。

    返回 {skill_path: ref_count}, key 形如 .hermes/skills/SupremeFormless
    (与 scan_skills 的 path 字段对齐, 便于 enrich 直接匹配)。"""
    refs = defaultdict(int)
    if not os.path.isdir(CRON_NO_AGENT_DIR):
        return dict(refs)
    skills_root = os.path.join(HOME, ".hermes", "skills")
    # 预构建 name_lower → path 索引 (供顶层脚本映射表回填)
    name_to_path = _build_name_to_path(skills_root) if TOPLEVEL_SCRIPT_SKILL else {}

    for fname in os.listdir(CRON_NO_AGENT_DIR):
        if not fname.endswith(".sh"):
            continue
        fpath = os.path.join(CRON_NO_AGENT_DIR, fname)
        try:
            text = open(fpath, "r", encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        # 1) skills/<X>/<Y>/ 路径引用
        for seg1, seg2 in _CRON_SKILL_PATH_RE.findall(text):
            # 判定 skill 归属: 若 skills/<X>/SKILL.md 存在 → X 是顶层 skill;
            # 否则 X 是分类目录 (如 local-imports), 取前两段 skills/<X>/<Y>
            if os.path.isfile(os.path.join(skills_root, seg1, "SKILL.md")):
                skill_path = os.path.relpath(
                    os.path.join(skills_root, seg1), HOME)
            elif seg2 and os.path.isfile(os.path.join(skills_root, seg1, seg2, "SKILL.md")):
                skill_path = os.path.relpath(
                    os.path.join(skills_root, seg1, seg2), HOME)
            else:
                continue  # 非已知 skill 引用 (如分类目录遍历), 跳过
            refs[skill_path] += 1
        # 2) 顶层脚本调用 → 按映射表回填 skill
        # 用词边界匹配避免子串误匹配 (如 review_gate.sh 不该命中 codex_review_gate.sh)
        for script_name, skill_name in TOPLEVEL_SCRIPT_SKILL.items():
            if _script_referenced(text, script_name):
                sp = name_to_path.get(skill_name.lower())
                if sp:
                    refs[sp] += 1
    return dict(refs)


def _script_referenced(text, script_name):
    """判断脚本是否被引用: 要求 script_name 前面是非单词字符(路径分隔/引号/空白/行首),
    避免子串误匹配 (review_gate.sh 不命中 codex_review_gate.sh)。"""
    # 转义 script_name 中的正则元字符, 前加 (?<![\w]) 负向后行断言
    pat = r'(?<![\w])' + re.escape(script_name)
    return re.search(pat, text) is not None


def _build_name_to_path(skills_root):
    """构建 name_lower → skill path 索引 (供顶层脚本映射表回填)

    与 dedup_skills 一致: 同名 skill 取路径最短的原始位置,
    避免镜像副本 (如 rainevo/gbrain/skills/) 覆盖原始位置。"""
    idx = {}
    for root, dirs, files in os.walk(skills_root):
        rel = os.path.relpath(root, skills_root)
        full_rel = "/" + rel.replace(os.sep, "/") + "/"
        if any(tok in full_rel for tok in SKIP_PATH_TOKENS):
            dirs[:] = []
            continue
        if "SKILL.md" not in files:
            continue
        path = os.path.join(root, "SKILL.md")
        norm = path.replace(os.sep, "/")
        if any(tok in norm for tok in SKIP_PATH_TOKENS):
            continue
        name, _, _, _, _ = parse_frontmatter(path)
        if not name:
            name = os.path.basename(root)
        nl = name.lower()
        cand_path = os.path.relpath(root, HOME)
        cur = idx.get(nl)
        # 取路径最短者 (与 dedup_skills 的 depth 比较一致)
        cur_depth = len([p for p in cur.split("/") if p and p != "."]) if cur else None
        cand_depth = len([p for p in cand_path.split("/") if p and p != "."])
        if cur is None or cand_depth < cur_depth:
            idx[nl] = cand_path
    return idx


# ============================================================
# 5) 分类与评分
# ============================================================
def get_created_epoch(path):
    """取 skill 的创建时间 (SKILL.md 的 birth time)
    macOS 支持 st_birthtime; 不支持的平台回退 st_mtime (保守起见用修改时间)"""
    try:
        st = os.stat(path)
        bt = getattr(st, "st_birthtime", None)
        return bt if bt else st.st_mtime
    except OSError:
        return None


def recency_bonus(last_epoch, now):
    """近期加分: <=7d:+8 / <=30d:+4 / <=90d:+1 / >180d:-2 / 其余 0"""
    if not last_epoch:
        return 0
    days = (now - last_epoch) / DAY
    if days <= 7:
        return 8
    if days <= 30:
        return 4
    if days <= 90:
        return 1
    if days > 180:
        return -2
    return 0


def compute_refs_and_core(skills):
    """计算 core 集合, 以及每个 skill 是否被 core skill 引用"""
    # 第一遍: core 判定 (不依赖引用关系)
    core_set = set()
    for s in skills:
        if s["pinned"] or s["use90"] >= 8 or s["use30"] >= 3:
            core_set.add(s["name_lower"])
    # related_skills 反向索引
    referenced_by = defaultdict(set)
    for s in skills:
        for r in s["related_skills"]:
            referenced_by[r.strip().lower()].add(s["name_lower"])
    for s in skills:
        refs = referenced_by.get(s["name_lower"], set())
        s["referenced_by"] = sorted(refs)
        s["referenced_by_core"] = any(r in core_set for r in refs)
    return core_set


def has_unique_capability(s, active_tag_union):
    """disabled skill 是否具独特能力: 被任意 skill 引用, 或拥有 active skill 都没有的 tag"""
    if s.get("referenced_by"):
        return True
    for t in s["tags"]:
        if t.lower() not in active_tag_union:
            return True
    return False


def classify(s):
    """五档分类 (first-match): core > occasional > standby > unused
    cleanup 不在此判定, 由 maybe_cleanup() 在 unused 基础上叠加 override"""
    if s["pinned"] or s["use90"] >= 8 or s["use30"] >= 3:
        return "core"
    if (2 <= s["use90"] <= 7) or (1 <= s["use30"] <= 2):
        return "occasional"
    if s["use90"] == 0 and s["use365"] >= 1:
        return "standby"
    if s["disabled"] and (s["unique_capability"] or s["referenced_by_core"]):
        return "standby"
    # 新 skill 豁免: 创建 <= 阈值的 active skill 即使零调用也不判 unused (归 standby)
    # 新 skill 尚无 skill_view 历史, use365==0 属正常, 不应被当作长期闲置
    if s.get("is_new_skill") and not s["disabled"]:
        return "standby"
    if s["use365"] == 0 and not s["pinned"] and not s["referenced_by_core"]:
        return "unused"
    return "standby"  # 兜底: 不明确则保守保留, 避免误判 unused


def maybe_cleanup(s, thresh=CLEANUP_UNUSED_THRESH, qthresh=CLEANUP_QUALITY_THRESH):
    """建议卸载清理判定 (只标记不执行):
       unused + 长期闲置 + 低质量 + 无依赖保护 → cleanup 候选

    闲置度取 max(consecutive_unused, disabled_age_periods):
      - consecutive_unused: active 状态下连续 unused 期数 (驱动 auto-disable)
      - disabled 且 use365==0: 已被 disable 且一年内无任何 skill_view 命中,
        是典型可清理对象 (这些 skill 的 consecutive_unused 因被 disable 而归零,
        不能只看它)

    保护条件 (任一满足则不清理): pinned / referenced_by_core / unique_capability"""
    if s["classification"] != "unused":
        return False
    if s["pinned"] or s["referenced_by_core"] or s["unique_capability"]:
        return False
    # 闲置度: active 连续未用 OR 已 disabled 且一年内零命中
    idle = s.get("consecutive_unused", 0)
    if s["disabled"] and s["use365"] == 0:
        idle = max(idle, thresh)  # disabled + 零命中直接视为达闲置阈值
    if idle < thresh:
        return False
    # 低质量: quality_score < 阈值 (quality_score 已综合 lint error/warn/broken ref 扣分,
    # 不单独用 lint_errors>0 判定 — 集成类 skill 常有 API key 示例等误报敏感词,
    # 单个 error 不代表 skill 不可用)
    return s.get("quality_score", 60) < qthresh


def compute_frequency_score(s, now):
    """频率分 (原 score 公式, 保持不变): 5*use30d + 2*use90d + recency + pinned - disabled"""
    base = 5 * s["use30"] + 2 * s["use90"]
    base += recency_bonus(s["last_activity_epoch"], now)
    base += 100 if s["pinned"] else 0
    base += -5 if s["disabled"] else 0
    return base


def enrich(skills, usage_map, session_map, now, cron_refs=None):
    """把 usage / session 数据挂到每个 skill 上, 计算 last_activity / 分类 / 评分
    cron_refs: {skill_path: ref_count} 来自 scan_cron_skill_refs, 仅用于标记展示"""
    active_tag_union = set()
    cron_refs = cron_refs or {}
    for s in skills:
        u = usage_map.get(s["name_lower"], {})
        ses = session_map.get(s["name_lower"], {"use30": 0, "use90": 0, "use365": 0, "last_ts": 0.0})
        s["pinned"] = u.get("pinned", False)
        s["use_count"] = u.get("use_count", 0)
        s["view_count"] = u.get("view_count", 0)
        s["patch_count"] = u.get("patch_count", 0)
        s["curator_state"] = u.get("state")
        s["use30"], s["use90"], s["use365"] = ses["use30"], ses["use90"], ses["use365"]
        # last_activity = max(session 最近命中, curator 各时间戳)
        cand = [ses["last_ts"]] if ses["last_ts"] else []
        for f in ("last_used_at", "last_viewed_at", "last_patched_at"):
            e = iso_to_epoch(u.get(f))
            if e:
                cand.append(e)
        s["last_activity_epoch"] = max(cand) if cand else None
        # 新 skill 判定: 创建 <= 阈值即视为新 skill (供 classify 豁免 unused)
        ce = s.get("created_epoch")
        s["is_new_skill"] = bool(ce) and (now - ce) / DAY <= NEW_SKILL_GRACE_DAYS
        if not s["disabled"]:
            for t in s["tags"]:
                active_tag_union.add(t.lower())

    compute_refs_and_core(skills)
    for s in skills:
        s["unique_capability"] = has_unique_capability(s, active_tag_union)
        s["classification"] = classify(s)  # 四档 (cleanup 由 apply_cleanup override)
        # cron 自动闭环引用标记 (仅展示, 不进 frequency_score / classify)
        cnt = cron_refs.get(s["path"], 0)
        s["cron_referenced"] = cnt > 0
        s["cron_ref_count"] = cnt
        # 质量评估 (复用 skill_lint)
        q = lint_one(os.path.join(s["abs_path"], "SKILL.md"))
        s.update(q)
        # 频率分 (原 score 公式) + 综合分 = 频率分 + 质量分归一化加权
        s["frequency_score"] = compute_frequency_score(s, now)
        s["score"] = s["frequency_score"] + s["quality_score"] * 0.3 - (10 if s["qual_error_count"] > 0 else 0)
        s["last_activity"] = epoch_to_date(s["last_activity_epoch"])


def apply_cleanup_override(skills):
    """在 update_state 后调用: unused + 满足 cleanup 条件 → 分类 override 为 cleanup
    cleanup 是建议档, 只标记不执行任何文件操作 (遵守红线: 不自动删除)"""
    n = 0
    for s in skills:
        if s["classification"] == "unused" and maybe_cleanup(s):
            s["classification"] = "cleanup"
            s["cleanup_candidate"] = True
            n += 1
        else:
            s["cleanup_candidate"] = False
    return n


# ============================================================
# 6) state.json 连续 unused 期数
# ============================================================
def load_state():
    if os.path.isfile(STATE_FILE):
        try:
            return json.load(open(STATE_FILE, "r", encoding="utf-8"))
        except Exception:
            pass
    return {"last_run": None, "skills": {}, "original_paths": {}}


def update_state(state, skills, run_iso):
    """根据本次分类更新每个 skill 的连续 unused 期数; 仅 active+unused 累计, 其余归零"""
    prev_skills = state.get("skills", {})
    new_skills = {}
    for s in skills:
        nm = s["name_lower"]
        prev_count = prev_skills.get(nm, {}).get("consecutive_unused", 0)
        if (not s["disabled"]) and s["classification"] == "unused":
            cur_count = prev_count + 1
        else:
            cur_count = 0
        s["consecutive_unused"] = cur_count
        new_skills[nm] = {
            "consecutive_unused": cur_count,
            "last_class": s["classification"],
            "last_run": run_iso,
            "disabled": s["disabled"],
        }
    state["last_run"] = run_iso
    state["skills"] = new_skills
    state.setdefault("original_paths", {})
    return state


def save_state(state):
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ============================================================
# 7) 自动 disable / enable
# ============================================================
def compute_actions(skills):
    """计算建议动作 (尚未执行):
       disable: active + unused + 连续>=3期 + 非 pinned
       enable:  disabled + 90d 内有 skill_view 命中"""
    disable_list, enable_list = [], []
    for s in skills:
        if (not s["disabled"]) and s["classification"] == "unused" \
                and s["consecutive_unused"] >= 3 and not s["pinned"]:
            disable_list.append(s)
        if s["disabled"] and s["use90"] >= 1:
            enable_list.append(s)
    return disable_list, enable_list


def _apply_disable(s, state):
    src = s["abs_path"]
    dst = os.path.join(SKILLS_DIR, ".disabled", s["dir_name"])
    if os.path.exists(dst):
        return False, "目标已存在: %s" % dst
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    state.setdefault("original_paths", {})[s["name_lower"]] = s["path"]  # 记原路径便于恢复
    s["abs_path"], s["path"], s["disabled"] = dst, os.path.relpath(dst, HOME), True
    return True, dst


def _apply_enable(s, state):
    src = s["abs_path"]
    orig = state.get("original_paths", {}).get(s["name_lower"])
    dst = os.path.join(HOME, orig) if orig else os.path.join(SKILLS_DIR, s["dir_name"])
    if os.path.exists(dst):
        return False, "目标已存在: %s" % dst
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    state.get("original_paths", {}).pop(s["name_lower"], None)
    s["abs_path"], s["path"], s["disabled"] = dst, os.path.relpath(dst, HOME), False
    return True, dst


def apply_actions(disable_list, enable_list, state):
    """真正执行移动; 返回 (done_disable, done_enable) 结果列表"""
    done = {"disable": [], "enable": [], "failed": []}
    for s in disable_list:
        ok, info = _apply_disable(s, state)
        s["auto_action"] = "disabled" if ok else "disable_failed"
        (done["disable"] if ok else done["failed"]).append({"name": s["name"], "info": info})
    for s in enable_list:
        ok, info = _apply_enable(s, state)
        s["auto_action"] = "enabled" if ok else "enable_failed"
        (done["enable"] if ok else done["failed"]).append({"name": s["name"], "info": info})
    return done


# ============================================================
# 8) 报告输出
# ============================================================
def build_report(skills, db_msg, applied, args, run_iso):
    # 对外报告 4 档: unused 归并入 standby (内部 5 档保留供 auto-disable/cleanup 用)
    by_class = {"core": 0, "occasional": 0, "standby": 0, "cleanup": 0}
    n_active = n_disabled = 0
    for s in skills:
        by_class[report_class(s["classification"])] = by_class.get(report_class(s["classification"]), 0) + 1
        if s["disabled"]:
            n_disabled += 1
        else:
            n_active += 1

    rows = []
    for s in sorted(skills, key=lambda x: (-x["score"], x["name_lower"])):
        rows.append({
            "name": s["name"],
            "classification": s["classification"],
            "report_class": report_class(s["classification"]),
            "score": s["score"],
            "frequency_score": s["frequency_score"],
            "quality_score": s["quality_score"],
            "lint_errors": s["lint_errors"],
            "lint_warns": s["lint_warns"],
            "broken_ref_count": s["broken_ref_count"],
            "has_frontmatter": s["has_frontmatter"],
            "has_description": s["has_description"],
            "lines": s["lines"],
            "tokens_estimated": s["tokens_estimated"],
            "cleanup_candidate": s.get("cleanup_candidate", False),
            "disabled": s["disabled"],
            "pinned": s["pinned"],
            "use30": s["use30"],
            "use90": s["use90"],
            "use365": s["use365"],
            "use_count": s["use_count"],
            "view_count": s["view_count"],
            "patch_count": s["patch_count"],
            "consecutive_unused": s["consecutive_unused"],
            "last_activity": s["last_activity"],
            "last_activity_epoch": s["last_activity_epoch"],
            "referenced_by_core": s["referenced_by_core"],
            "referenced_by": s["referenced_by"],
            "unique_capability": s["unique_capability"],
            "tags": s["tags"],
            "related_skills": s["related_skills"],
            "category": s["category"],
            "automation_role": s.get("automation_role"),
            "cron_referenced": s.get("cron_referenced", False),
            "cron_ref_count": s.get("cron_ref_count", 0),
            "path": s["path"],
            "description": s["description"],
            "auto_action": s.get("auto_action"),
        })

    disable_list, enable_list = compute_actions(skills)
    cleanup_list = [s for s in skills if s["classification"] == "cleanup"]
    return {
        "generated_at": run_iso,
        "mode": "apply" if args.apply else "dry-run",
        "totals": {"skills": len(skills), "active": n_active, "disabled": n_disabled},
        "by_class": by_class,
        "data_sources": {
            "usage_file": os.path.isfile(USAGE_FILE),
            "state_db": db_msg,
            "skill_lint": _LINT_OK if _LINT_OK else "import failed: %s" % _LINT_IMPORT_ERR,
        },
        "actions": {
            "proposed_disable": [s["name"] for s in disable_list],
            "proposed_enable": [s["name"] for s in enable_list],
            "proposed_cleanup": [s["name"] for s in cleanup_list],
            "applied": applied,
        },
        "skills": rows,
    }


def write_json(report):
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(LATEST_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    today = datetime.now().strftime("%Y-%m-%d")
    with open(os.path.join(REPORT_DIR, "%s.json" % today), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)


def write_md(report):
    lines = []
    ap = lines.append
    t = report["totals"]
    bc = report["by_class"]
    ap("# Skill 索引报告")
    ap("")
    ap("- 生成时间: %s" % report["generated_at"])
    ap("- 模式: **%s**" % report["mode"])
    ap("- skill 总数: %d (active %d / disabled %d)" % (t["skills"], t["active"], t["disabled"]))
    ap("- 分类分布: core=%d  occasional=%d  standby=%d  cleanup=%d"
       % (bc.get("core", 0), bc.get("occasional", 0), bc.get("standby", 0), bc.get("cleanup", 0)))
    ap("- 数据源: usage_file=%s / state_db=%s / skill_lint=%s"
       % (report["data_sources"]["usage_file"], report["data_sources"]["state_db"],
          report["data_sources"]["skill_lint"]))
    # cron 自动闭环融入度 (被 cron no_agent 脚本引用的 skill 数)
    cron_skills = [r for r in report["skills"] if r.get("cron_referenced")]
    on_demand = [r for r in report["skills"] if r.get("automation_role") == "on-demand-tool"]
    ap("- 自动闭环: %d 个 skill 被 cron 引用 / %d 个标注为按需工具"
       % (len(cron_skills), len(on_demand)))
    ap("- 标记图例: 🔧cron=进入自动闭环  🧰=按需工具(质量好但不进闭环)")
    ap("")

    # 建议动作
    act = report["actions"]
    ap("## 自动动作")
    if act["applied"]["disable"] or act["applied"]["enable"] or act["applied"]["failed"]:
        ap("")
        ap("- **已执行 disable**: %s" % (", ".join(d["name"] for d in act["applied"]["disable"]) or "无"))
        ap("- **已执行 enable**: %s" % (", ".join(d["name"] for d in act["applied"]["enable"]) or "无"))
        if act["applied"]["failed"]:
            ap("- **失败**: %s" % ", ".join("%s(%s)" % (d["name"], d["info"]) for d in act["applied"]["failed"]))
    ap("")
    ap("- 建议 disable (active + 连续 3 期 unused + 非 pinned): %s"
       % (", ".join(act["proposed_disable"]) or "无"))
    ap("- 建议 enable (disabled + 90d 内有命中): %s"
       % (", ".join(act["proposed_enable"]) or "无"))
    ap("- 🗑️ 建议卸载清理 cleanup (unused + 闲置≥%d期 + 低质量 + 无依赖; **只标记不执行**): %s"
       % (CLEANUP_UNUSED_THRESH, ", ".join(act["proposed_cleanup"]) or "无"))
    ap("")

    # 按报告档位列出 (4 档; unused 已归并入 standby 显示, standby 段含长期未用)
    # 表格按 report_class 分组, 同组内仍按 score 排序
    for cls, title in (("core", "🟢 Core 常用"),
                       ("occasional", "🟡 Occasional 偶尔用"),
                       ("standby", "⚪ Standby 备用（含长期未用）"),
                       ("cleanup", "🗑️ Cleanup 建议卸载清理")):
        rows = [r for r in report["skills"] if r["report_class"] == cls]
        ap("## %s (%d)" % (title, len(rows)))
        if not rows:
            ap("")
            ap("_(无)_")
            ap("")
            continue
        ap("")
        if cls == "cleanup":
            # cleanup 表多列质量维度, 便于人工审查决定是否真删
            ap("| skill | 综合 | 频率 | 质量 | lint(err/warn) | broken | 连续unused | 最近活动 | 路径 |")
            ap("|---|---:|---:|---:|---|---:|---:|---|---|")
            for r in rows:
                ap("| `%s` | %.0f | %d | %d | %d/%d | %d | %d | %s | %s |"
                   % (r["name"], r["score"], r["frequency_score"], r["quality_score"],
                      r["lint_errors"], r["lint_warns"], r["broken_ref_count"],
                      r["consecutive_unused"], r["last_activity"], r["path"]))
        else:
            ap("| skill | 综合 | 频率 | 质量 | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |")
            ap("|---|---:|---:|---:|---:|---:|---:|---:|---|---|")
            for r in rows:
                status = "disabled" if r["disabled"] else ("pinned" if r["pinned"] else "active")
                if r.get("auto_action"):
                    status += " ⟶ %s" % r["auto_action"]
                # 标记: 🔧cron=进了自动闭环; 🧰=按需工具(automation_role=on-demand-tool)
                name = "`%s`" % r["name"]
                if r.get("cron_referenced"):
                    name += " 🔧cron"
                if r.get("automation_role") == "on-demand-tool":
                    name += " 🧰"
                ap("| %s | %.0f | %d | %d | %d | %d | %d | %d | %s | %s |"
                   % (name, r["score"], r["frequency_score"], r["quality_score"],
                      r["use30"], r["use90"], r["use365"],
                      r["consecutive_unused"], r["last_activity"], status))
        ap("")

    with open(LATEST_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_diff(prev_report, report):
    lines = []
    ap = lines.append
    ap("# Skill 索引 diff (对比上次运行)")
    ap("")
    if not prev_report:
        ap("_(首次运行, 无可对比的历史报告)_")
        with open(DIFF_MD, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return

    prev = {r["name_lower"] if "name_lower" in r else r["name"].lower(): r
            for r in prev_report.get("skills", [])}
    # 兼容: 旧记录可能没有 name_lower 字段, 统一用 name
    prev = {r["name"].lower(): r for r in prev_report.get("skills", [])}
    cur = {r["name"].lower(): r for r in report["skills"]}

    ap("- 上次运行: %s" % prev_report.get("generated_at", "?"))
    ap("- 本次运行: %s" % report["generated_at"])
    ap("")

    # 分类变化
    ap("## 分类变化")
    changed = []
    for nm, c in sorted(cur.items()):
        p = prev.get(nm)
        if not p:
            continue
        if p["classification"] != c["classification"]:
            changed.append((nm, p["classification"], c["classification"], c["score"] - p["score"]))
    if changed:
        ap("")
        ap("| skill | 旧分类 | 新分类 | 评分变化 |")
        ap("|---|---|---|---:|")
        for nm, old, new, ds in changed:
            ap("| `%s` | %s | %s | %+d |" % (nm, old, new, ds))
    else:
        ap("")
        ap("_(无分类变化)_")
    ap("")

    # 新增 / 消失
    ap("## 新增 / 消失 skill")
    added = sorted(set(cur) - set(prev))
    removed = sorted(set(prev) - set(cur))
    ap("- 新增: %s" % (", ".join("`%s`" % n for n in added) or "无"))
    ap("- 消失: %s" % (", ".join("`%s`" % n for n in removed) or "无"))
    ap("")

    # disabled 状态翻转
    ap("## disabled 状态翻转")
    flips = []
    for nm, c in cur.items():
        p = prev.get(nm)
        if p and p["disabled"] != c["disabled"]:
            flips.append((nm, p["disabled"], c["disabled"]))
    if flips:
        ap("")
        for nm, old, new in flips:
            arrow = "active⟶disabled" if (not old and new) else "disabled⟶active"
            ap("- `%s`: %s" % (nm, arrow))
    else:
        ap("_(无)_")
    ap("")

    # 评分变化 Top10 (绝对值最大)
    ap("## 评分变化 Top10")
    deltas = []
    for nm, c in cur.items():
        p = prev.get(nm)
        if p:
            deltas.append((nm, c["score"] - p["score"]))
    deltas.sort(key=lambda x: -abs(x[1]))
    if deltas and any(d != 0 for _, d in deltas):
        ap("")
        for nm, d in deltas[:10]:
            if d != 0:
                ap("- `%s`: %+d" % (nm, d))
    else:
        ap("_(无评分变化)_")

    with open(DIFF_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ============================================================
# 主流程
# ============================================================
def main():
    global SKILLS_DIR, USAGE_FILE  # 必须在使用前声明 (argparse default 会读取 SKILLS_DIR)
    global REPORT_DIR, STATE_FILE, LATEST_JSON, LATEST_MD, DIFF_MD
    parser = argparse.ArgumentParser(description="Hermes Skill 索引采集 / 分类 / 报告器")
    parser.add_argument("--apply", action="store_true", help="真正执行 disable/enable 目录移动 (默认 dry-run)")
    parser.add_argument("--skills-dir", default=SKILLS_DIR, help="skills 目录 (默认 %(default)s)")
    parser.add_argument("--db", default=STATE_DB, help="state.db 路径 (默认 %(default)s)")
    parser.add_argument("--report-dir", default=REPORT_DIR, help="报告/state 输出目录 (默认 %(default)s)")
    args = parser.parse_args()

    SKILLS_DIR = os.path.expanduser(args.skills_dir)
    USAGE_FILE = os.path.join(SKILLS_DIR, ".usage.json")
    REPORT_DIR = os.path.expanduser(args.report_dir)
    STATE_FILE = os.path.join(REPORT_DIR, "state.json")
    LATEST_JSON = os.path.join(REPORT_DIR, "latest.json")
    LATEST_MD = os.path.join(REPORT_DIR, "latest.md")
    DIFF_MD = os.path.join(REPORT_DIR, "diff-latest.md")

    run_iso = now_iso()
    now = time.time()

    # 采集三大数据源
    skills = scan_skills(SKILLS_DIR)
    skills, dropped_dups = dedup_skills(skills)  # 去重: 去掉 gbrain 等镜像副本
    skills = filter_submodules(skills)  # 排除嵌套在父 skill 下的子模块, 避免破坏父 skill 完整性
    usage_map = load_usage()
    session_map, db_msg = load_session_usage(os.path.expanduser(args.db), now)

    # cron 自动闭环引用扫描 (识别哪些 skill 进了 cron 闭环, 仅用于标记展示)
    cron_refs = scan_cron_skill_refs()

    # 计算 last_activity / 分类 / 评分
    enrich(skills, usage_map, session_map, now, cron_refs)

    # 持久化连续 unused 期数 (始终写, 跨次运行累计)
    state = load_state()
    state = update_state(state, skills, run_iso)

    # cleanup override (依赖 consecutive_unused, 必须在 update_state 之后)
    n_cleanup = apply_cleanup_override(skills)

    # 计算并 (可选) 执行自动动作 (cleanup 不参与, 只标记)
    disable_list, enable_list = compute_actions(skills)
    # 兜底: 按 path 深度倒序排序, 确保子目录先于父目录被搬走 (即使未来 filter_submodules 漏网也不会触发 FileNotFoundError)
    if disable_list:
        disable_list = sorted(disable_list, key=lambda s: -s["path"].count("/"))
    applied = {"disable": [], "enable": [], "failed": []}
    if args.apply and (disable_list or enable_list):
        applied = apply_actions(disable_list, enable_list, state)

    save_state(state)  # 保存 state (含 original_paths)

    # 读取上一次 latest.json 用于 diff
    prev_report = None
    if os.path.isfile(LATEST_JSON):
        try:
            prev_report = json.load(open(LATEST_JSON, "r", encoding="utf-8"))
        except Exception:
            prev_report = None

    # 生成并写出报告
    report = build_report(skills, db_msg, applied, args, run_iso)
    report["dropped_duplicates"] = [{"name": n, "path": p} for n, p in dropped_dups]
    write_json(report)
    write_md(report)
    write_diff(prev_report, report)

    # 终端摘要
    t = report["totals"]
    bc = report["by_class"]
    print("=" * 60)
    print("Skill 索引采集完成  %s  [%s]" % (run_iso, report["mode"]))
    print("=" * 60)
    print("skill 总数: %d (active %d / disabled %d)" % (t["skills"], t["active"], t["disabled"]))
    print("分类分布: core=%d  occasional=%d  standby=%d  cleanup=%d"
          % (bc.get("core", 0), bc.get("occasional", 0), bc.get("standby", 0), bc.get("cleanup", 0)))
    print("数据源: usage_file=%s / state_db=%s / skill_lint=%s"
          % (report["data_sources"]["usage_file"], db_msg,
             "ok" if _LINT_OK else "FAIL(%s)" % _LINT_IMPORT_ERR))
    print("-" * 60)
    print("建议 disable (%d): %s" % (len(disable_list), ", ".join(s["name"] for s in disable_list) or "无"))
    print("建议 enable  (%d): %s" % (len(enable_list), ", ".join(s["name"] for s in enable_list) or "无"))
    print("🗑️ 建议卸载清理 cleanup (%d, 只标记不执行): %s"
          % (bc.get("cleanup", 0), ", ".join(report["actions"]["proposed_cleanup"]) or "无"))
    print("去重镜像副本 (%d): %s" % (len(dropped_dups), ", ".join("%s(%s)" % (n, p) for n, p in dropped_dups) or "无"))
    if args.apply:
        print("已执行 disable: %d / enable: %d / 失败: %d"
              % (len(applied["disable"]), len(applied["enable"]), len(applied["failed"])))
    else:
        print("(dry-run: 未执行任何目录移动; 加 --apply 真正执行)")
    print("-" * 60)
    print("报告输出目录: %s" % REPORT_DIR)
    print("  latest.json / %s.json / latest.md / diff-latest.md"
          % datetime.now().strftime("%Y-%m-%d"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
