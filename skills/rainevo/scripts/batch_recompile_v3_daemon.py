#!/usr/bin/env python3
"""
批量重编个股 Wiki 页面（V3 模板）
用法: python3 /path/to/batch_recompile_v3_daemon.py [--batch N] [--start N] [--resume]

--batch N: 每批处理 N 只（默认 5）
--start N: 从第 N 只开始（默认 0）
--resume: 从上次保存的进度继续

输出日志: /tmp/stock_recompile_{pid}.log
进度文件: /tmp/stock_recompile_progress.json
"""
import json, os, sys, time, traceback, argparse
from pathlib import Path

# ── Path setup ──────────────────────────────────────────────────
SKILLS_PARENT = os.path.expanduser("~/.hermes")
RAINEVO = os.path.join(SKILLS_PARENT, "skills", "rainevo")
WIKI_MGR = os.path.join(RAINEVO, "wiki_manager")
for p in [SKILLS_PARENT, RAINEVO, WIKI_MGR]:
    if p not in sys.path:
        sys.path.insert(0, p)

# ---------------------------------------------------------------------------
# AUTO region write helper (mirrors batch_recompile_v3.py / wiki_manager pattern)
# ---------------------------------------------------------------------------
_AUTO_START = "<!-- AUTO-GENERATED:WIKI-MANAGER START -->"
_AUTO_END = "<!-- AUTO-GENERATED:WIKI-MANAGER END -->"


def _write_auto_region(out_path, new_content: str) -> None:
    """Write compiled content preserving non-AUTO sections (frontmatter, manual notes).

    1. File doesn't exist → write wrapped in AUTO markers.
    2. File has AUTO markers → replace only the content between them.
    3. File has no AUTO markers → keep existing content, append AUTO-wrapped new content.
    """
    wrapped = f"{_AUTO_START}\n{new_content.strip()}\n{_AUTO_END}\n"

    if not isinstance(out_path, Path):
        out_path = Path(out_path)

    if not out_path.exists():
        out_path.write_text(wrapped, encoding="utf-8")
        return

    existing = out_path.read_text(encoding="utf-8")

    if _AUTO_START in existing and _AUTO_END in existing:
        start = existing.index(_AUTO_START)
        end = existing.rfind(_AUTO_END) + len(_AUTO_END)
        merged = existing[:start] + wrapped + existing[end:]
        out_path.write_text(merged, encoding="utf-8")
    else:
        # No AUTO markers — preserve existing, append new
        out_path.write_text(existing.rstrip("\n") + "\n\n" + wrapped, encoding="utf-8")


# ── Constants ────────────────────────────────────────────────────
MACWIKI = Path(os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki/finance/个股分析"))
MACRAW = Path(os.path.expanduser("~/.hermes/skills/rainevo/memory/macraw/finance/个股分析"))
STOCK_RAW = Path(os.path.expanduser("~/.hermes/skills/rainevo/memory/macraw/finance/stock"))
LIST_FILE = Path("/tmp/stock_recompile_list.json")
PROGRESS_FILE = Path("/tmp/stock_recompile_progress.json")
LOG_FILE = Path(f"/tmp/stock_recompile_{os.getpid()}.log")

V3_TEMPLATE = """严格按以下 Markdown 结构输出，不要代码块包裹（```）：

# {name}（{code}）Wiki
> 最后更新：{today} | 编译自研报、交流纪要、新闻及行业笔记
---
## 一、这家公司靠什么赚钱？
### 核心业务（表格）+ 业务定位
---
## 二、现在赚得怎么样？（最新报告期）
### 已确认财务数据（表格）+ 业绩解读
---
## 三、未来增长点在哪？确定性如何？
### 🔥 增长点 / 已确认事件 / 弹性预测 / 确定性评级
---
## 四、有什么风险？严重程度？
### 🔴🟡🟢 风险分级 + 缓释措施
---
## 五、现在值得关注吗？为什么？
### 核心矛盾 + 支持理由 + 警惕点 + 一句话总结
---
## 附录：关键验证点
### 来源锚点 + 冲突与待核实 + 板块归类"""

COMPILE_RULES = """
编译铁律（必须遵守）：
1. 精准摘取：只摘与目标股票直接相关的内容
2. 去冗余：同一数据点只出现一次
3. 预测 vs 事实严格分离：已确认用 ✅ 前缀
4. Frontmatter 精简：title/type/domain/stock_code/stock_name/compiled_at/tags
5. 体积 ≤20KB
6. 禁止跨股票污染：其他股票代码/名称的行跳过
7. 禁止交易记录入 Wiki
8. 来源锚点精简：- [Sx] {简述}
9. 空章节不占位
10. 禁止输出代码块包裹
11. 数据不足的章节如实标注"数据待补充"，不使用占位符"""

def log(msg):
    ts = time.strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

def load_llm():
    """Lazy-load LLM adapter."""
    try:
        from skills.rainevo.wiki_manager.llm_adapter import call_with_fallback
        return call_with_fallback
    except ImportError:
        log("WARN: wiki_manager.llm_adapter not available, trying direct")
        return None

def call_llm_direct(prompt):
    """Fallback: call LLM (glm-5-turbo chain) via subprocess."""
    import subprocess
    skills_parent = os.path.expanduser("~/.hermes")
    rainevo_path = os.path.join(skills_parent, "skills", "rainevo")
    result = subprocess.run(
        [sys.executable, "-c", f"""
import sys
for p in ['{skills_parent}', '{rainevo_path}', '{rainevo_path}/wiki_manager']:
    if p not in sys.path:
        sys.path.insert(0, p)
from skills.rainevo.wiki_manager.llm_adapter import call_with_fallback
result, provider = call_with_fallback('''{prompt.replace(chr(39), chr(39)+chr(34)+chr(39)+chr(34)+chr(39))}''')
print(result)
"""],
        capture_output=True, text=True, timeout=180
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    return ""

def build_prompt(name, code, raw_text):
    today = time.strftime("%Y-%m-%d")
    template = V3_TEMPLATE.format(name=name, code=code, today=today)
    raw_trimmed = raw_text[:35000] if len(raw_text) > 35000 else raw_text
    
    return f"""你是个股分析 Wiki 编译专家。请根据以下 raw 源和 V3 模板，重新编译 {name}（{code}）的个股 Wiki 页面。

# 目标
股票：{name}（{code}）
日期：{today}

{COMPILE_RULES}

# V3 模板
{template}

# Raw 源内容
{raw_trimmed}

请严格按照 V3 模板输出完整 Wiki 页面。开始："""

def read_raws(code_short, name):
    """Read all raw files for a stock. Returns concatenated text."""
    parts = []
    seen = set()
    
    # 1. raw/个股分析/ 目录
    if MACRAW.exists():
        for f in sorted(MACRAW.iterdir()):
            if not f.name.endswith(".md"):
                continue
            if code_short in f.name or name.replace(" ", "") in f.name.replace(" ", ""):
                if f.name in seen:
                    continue
                seen.add(f.name)
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")
                    # Skip .from_sources if we have the main file
                    if f.name.endswith(".from_sources.md"):
                        base = f.name.replace(".from_sources.md", ".md")
                        if base in seen:
                            text = text[:3000]  # only take small part
                    parts.append(f"【{f.name}】\n{text.strip()[:20000]}")
                except Exception as e:
                    log(f"  warn: cant read {f.name}: {e}")
    
    # 2. raw/stock/{code}/ 目录
    stock_dir = STOCK_RAW / code_short
    if stock_dir.exists():
        for f in sorted(stock_dir.iterdir()):
            if f.name.endswith(".md"):
                parts.append(f"【stock/{f.name}】\n{f.read_text(encoding='utf-8', errors='replace').strip()[:15000]}")
    
    return "\n\n---\n\n".join(parts)

def compile_stock(stock_entry, call_llm):
    """Compile a single stock. Returns (success, message)."""
    fname = stock_entry["file"]
    name = stock_entry["name"]
    code = name.split("-")[0] if "-" in name else name
    code_short = code.split(".")[0]
    target = MACWIKI / fname
    
    # Read raw files
    raw_text = read_raws(code_short, name)
    if not raw_text.strip() or len(raw_text.strip()) < 200:
        return False, "no_raw_content"
    
    # Build prompt
    prompt = build_prompt(name, code, raw_text)
    
    # Call LLM
    llm_result = ""
    try:
        llm_result, provider = call_llm(prompt)
    except:
        llm_result = call_llm_direct(prompt)
    
    if not llm_result or len(llm_result.strip()) < 100:
        return False, "llm_empty"
    
    # Check that it looks like a wiki page
    if "#" not in llm_result[:200]:
        return False, "not_markdown"
    
    # Write output — AUTO region replace (never overwrite existing content)
    _write_auto_region(target, llm_result.strip())
    size = target.stat().st_size
    
    if size > 20480:
        log(f"  WARN: {name} oversized ({size}B), truncating not supported")
    
    return True, f"{size}B"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=int, default=50, help="Stocks per batch")
    parser.add_argument("--start", type=int, default=0, help="Start index")
    parser.add_argument("--resume", action="store_true", help="Resume from saved progress")
    args = parser.parse_args()
    
    log(f"=== Batch recompile V3 daemon started (PID={os.getpid()}) ===")
    log(f"Args: batch={args.batch}, start={args.start}, resume={args.resume}")
    
    # Load stock list
    if not LIST_FILE.exists():
        log("ERROR: stock list not found. Run list generation first.")
        sys.exit(1)
    
    with open(LIST_FILE) as f:
        stocks = json.load(f)
    log(f"Loaded {len(stocks)} stocks from list")
    
    # Resume from progress
    start_idx = args.start
    if args.resume and PROGRESS_FILE.exists():
        try:
            with open(PROGRESS_FILE) as f:
                prog = json.load(f)
            start_idx = prog.get("next_index", args.start)
            log(f"Resuming from index {start_idx}")
        except:
            pass
    
    # Load LLM
    call_llm = load_llm()
    if call_llm is None:
        log("ERROR: cannot load LLM adapter")
        sys.exit(1)
    
    # Process
    total = len(stocks)
    batch = stocks[start_idx:start_idx + args.batch]
    ok, fail, skip = 0, 0, 0
    
    log(f"Processing {len(batch)} stocks (index {start_idx}..{start_idx+len(batch)-1})")
    
    for i, s in enumerate(batch):
        idx = start_idx + i
        name = s["name"]
        log(f"[{idx+1}/{total}] {name}...")
        
        success, msg = compile_stock(s, call_llm)
        if success:
            ok += 1
            log(f"  ✅ {msg}")
        elif msg == "no_raw_content":
            skip += 1
            log(f"  ⏭️ skip: no raw")
        else:
            fail += 1
            log(f"  ❌ {msg}")
        
        # Save progress every 10 stocks
        if (i + 1) % 10 == 0:
            with open(PROGRESS_FILE, "w") as f:
                json.dump({"next_index": idx + 1, "ok": ok, "fail": fail, "skip": skip,
                          "last": name, "timestamp": time.time()}, f)
    
    # Save final progress
    with open(PROGRESS_FILE, "w") as f:
        json.dump({"next_index": start_idx + len(batch), "ok": ok, "fail": fail, "skip": skip,
                  "completed": True, "timestamp": time.time()}, f)
    
    log(f"\n=== Batch complete ===")
    log(f"OK: {ok} | FAIL: {fail} | SKIP: {skip} | Total: {ok+fail+skip}")
    log(f"Progress saved to {PROGRESS_FILE}")
    log(f"Full log: {LOG_FILE}")

if __name__ == "__main__":
    main()
