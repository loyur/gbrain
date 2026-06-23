#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skill_index_collector.py — Hermes Skill 索引采集 / 分类 / 报告器

独立运行:
    python3 ~/.hermes/scripts/skill_index_collector.py            # 默认 dry-run
    python3 ~/.hermes/scripts/skill_index_collector.py --apply    # 真正执行 disable/enable 移动

功能:
  1) 扫描 ~/.hermes/skills/ 下所有 SKILL.md (含 .disabled/ 子目录), 解析 frontmatter
     获取 name / description / tags / related_skills
  2) 读取 ~/.hermes/skills/.usage.json 获取 curator 计数
     (use_count / view_count / patch_count / pinned / 各类时间戳)
  3) 只读查询 ~/.hermes/state.db, 统计过去 30/90/365 天内 skill_view 调用次数
  4) 四档分类: core / occasional / standby / unused
  5) 评分 = 5*use30d + 2*use90d + recency_bonus + pinned_bonus(+100) - disabled_penalty(-5)
  6) state.json 持久化每个 skill 连续 unused 期数 (跨次运行累计)
  7) 自动 disable (active + 连续 3 期 unused + 非 pinned) / 自动恢复
     (disabled 但 90d 内有 skill_view 命中)
     —— 默认 dry-run 只报告; 加 --apply 才真正移动目录
  8) 输出 reports/skill-index/ 下:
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
from datetime import datetime, timezone
from collections import defaultdict

try:
    import yaml  # frontmatter 解析 (环境自带 PyYAML 6.0.3)
except Exception:  # pragma: no cover
    yaml = None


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
    """解析 SKILL.md frontmatter, 返回 (name, description, tags, related_skills)"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return None, None, [], []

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
                return name, desc, [str(t) for t in tags], [str(r) for r in related]
        except Exception:
            pass  # 解析失败则走正则兜底

    # 正则兜底 (无 yaml 或 yaml 解析失败时, 至少抽出 name / description)
    def gfirst(pat):
        mm = re.search(pat, text, re.MULTILINE)
        return mm.group(1).strip() if mm else None

    name = gfirst(r"^name:\s*(.+)$")
    desc = gfirst(r'^description:\s*"([^"\n]+)"') or gfirst(r"^description:\s*(.+)$")
    return name, desc, [], []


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

        name, desc, tags, related = parse_frontmatter(path)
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
            "path": os.path.relpath(root, HOME),
            "abs_path": root,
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
# 5) 分类与评分
# ============================================================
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
    """四档分类 (first-match): core > occasional > standby > unused"""
    if s["pinned"] or s["use90"] >= 8 or s["use30"] >= 3:
        return "core"
    if (2 <= s["use90"] <= 7) or (1 <= s["use30"] <= 2):
        return "occasional"
    if s["use90"] == 0 and s["use365"] >= 1:
        return "standby"
    if s["disabled"] and (s["unique_capability"] or s["referenced_by_core"]):
        return "standby"
    if s["use365"] == 0 and not s["pinned"] and not s["referenced_by_core"]:
        return "unused"
    return "standby"  # 兜底: 不明确则保守保留, 避免误判 unused


def compute_score(s, now):
    base = 5 * s["use30"] + 2 * s["use90"]
    base += recency_bonus(s["last_activity_epoch"], now)
    base += 100 if s["pinned"] else 0
    base += -5 if s["disabled"] else 0
    return base


def enrich(skills, usage_map, session_map, now):
    """把 usage / session 数据挂到每个 skill 上, 计算 last_activity / 分类 / 评分"""
    active_tag_union = set()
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
        if not s["disabled"]:
            for t in s["tags"]:
                active_tag_union.add(t.lower())

    compute_refs_and_core(skills)
    for s in skills:
        s["unique_capability"] = has_unique_capability(s, active_tag_union)
        s["classification"] = classify(s)
        s["score"] = compute_score(s, now)
        s["last_activity"] = epoch_to_date(s["last_activity_epoch"])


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
    by_class = {"core": 0, "occasional": 0, "standby": 0, "unused": 0}
    n_active = n_disabled = 0
    for s in skills:
        by_class[s["classification"]] = by_class.get(s["classification"], 0) + 1
        if s["disabled"]:
            n_disabled += 1
        else:
            n_active += 1

    rows = []
    for s in sorted(skills, key=lambda x: (-x["score"], x["name_lower"])):
        rows.append({
            "name": s["name"],
            "classification": s["classification"],
            "score": s["score"],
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
            "path": s["path"],
            "description": s["description"],
            "auto_action": s.get("auto_action"),
        })

    disable_list, enable_list = compute_actions(skills)
    return {
        "generated_at": run_iso,
        "mode": "apply" if args.apply else "dry-run",
        "totals": {"skills": len(skills), "active": n_active, "disabled": n_disabled},
        "by_class": by_class,
        "data_sources": {
            "usage_file": os.path.isfile(USAGE_FILE),
            "state_db": db_msg,
        },
        "actions": {
            "proposed_disable": [s["name"] for s in disable_list],
            "proposed_enable": [s["name"] for s in enable_list],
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
    ap("- 分类分布: core=%d  occasional=%d  standby=%d  unused=%d"
       % (bc.get("core", 0), bc.get("occasional", 0), bc.get("standby", 0), bc.get("unused", 0)))
    ap("- 数据源: usage_file=%s / state_db=%s"
       % (report["data_sources"]["usage_file"], report["data_sources"]["state_db"]))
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
    ap("")

    # 按分类列出
    for cls, title in (("core", "🟢 Core 核心高频"),
                       ("occasional", "🟡 Occasional 偶尔使用"),
                       ("standby", "⚪ Standby 待命保留"),
                       ("unused", "🔴 Unused 长期未用")):
        rows = [r for r in report["skills"] if r["classification"] == cls]
        ap("## %s (%d)" % (title, len(rows)))
        if not rows:
            ap("")
            ap("_(无)_")
            ap("")
            continue
        ap("")
        ap("| skill | score | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |")
        ap("|---|---:|---:|---:|---:|---:|---|---|")
        for r in rows:
            status = "disabled" if r["disabled"] else ("pinned" if r["pinned"] else "active")
            if r.get("auto_action"):
                status += " ⟶ %s" % r["auto_action"]
            ap("| `%s` | %d | %d | %d | %d | %d | %s | %s |"
               % (r["name"], r["score"], r["use30"], r["use90"], r["use365"],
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
        f.write("\n".join(lines))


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

    # 计算 last_activity / 分类 / 评分
    enrich(skills, usage_map, session_map, now)

    # 持久化连续 unused 期数 (始终写, 跨次运行累计)
    state = load_state()
    state = update_state(state, skills, run_iso)

    # 计算并 (可选) 执行自动动作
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
    print("分类分布: core=%d  occasional=%d  standby=%d  unused=%d"
          % (bc.get("core", 0), bc.get("occasional", 0), bc.get("standby", 0), bc.get("unused", 0)))
    print("数据源: usage_file=%s / state_db=%s"
          % (report["data_sources"]["usage_file"], db_msg))
    print("-" * 60)
    print("建议 disable (%d): %s" % (len(disable_list), ", ".join(s["name"] for s in disable_list) or "无"))
    print("建议 enable  (%d): %s" % (len(enable_list), ", ".join(s["name"] for s in enable_list) or "无"))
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
