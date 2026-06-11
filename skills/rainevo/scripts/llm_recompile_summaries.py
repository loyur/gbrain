#!/usr/bin/env python3
"""
LLM补编译：为 compiled 页面生成缺失的摘要和关键信息。

用法:
  PYTHONPATH="." /Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python scripts/llm_recompile_summaries.py [--limit N] [--category NAME]

原理：搜索 compiled 目录包含 "*摘要待补充*" 或 "*关键信息待补充*"
占位符的页面，使用项目 LLM 基础设施重新生成缺失内容并写入。

日志: logs/wiki_patrol/llm_recompile_YYYYMMDD.log
"""

import argparse
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skills.rainevo.core.llm_config import call_llm_str

WORKSPACE = Path("/Users/loyuruan/.hermes")
COMPILED_DIR = WORKSPACE / "skills/rainevo/memory/MacClaw/finance/compiled"
LOG_DIR = WORKSPACE / "logs/wiki_patrol"
BATCH_SIZE = 20
INTER_ITEM_DELAY = 0.5

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("llm_recompile")

BOTH_PROMPT = """你是一个金融Wiki内容生成器。根据下面提供的页面内容，生成摘要和关键信息。

要求：
- 只基于页面现有内容总结，不引入外部知识
- 偏实战表达，适合交易/投资参考
- 用中文Markdown格式
- 如果内容不足以生成有意义的摘要/关键信息，就输出"素材不足"

页面标题：{title}
页面内容：
{content}

请按以下格式输出：
## 摘要
[摘要内容]

## 关键信息
[按主题分2-4节的关键信息]"""

SUMMARY_ONLY_PROMPT = """你是一个金融Wiki摘要生成器。根据下面提供的页面内容，生成简洁的摘要（2-5句话）。
要求：只基于页面现有内容总结，不引入外部知识；偏实战表达；用中文；只输出摘要文本本身。
如果内容不足以生成有意义的摘要，就输出"素材不足"。

页面标题：{title}
页面内容：
{content}"""

KEY_INFO_ONLY_PROMPT = """你是一个金融Wiki关键信息生成器。根据下面提供的页面内容，生成关键信息章节。
要求：只基于页面现有内容总结；按主题分2-4节；偏实战表达；用中文Markdown格式。
如果内容不足以生成有意义的章节，就输出"素材不足"。

页面标题：{title}
页面内容：
{content}"""


def log_info(msg):
    logger.info(msg)


def log_warn(msg):
    logger.warning(msg)


def log_error(msg):
    logger.error(msg)


def extract_page_content(filepath):
    text = filepath.read_text(encoding="utf-8")
    # Remove frontmatter
    text = re.sub(r'^---[\s\S]*?---\n*', '', text, count=1)
    # Remove auto-generated markers
    text = text.replace("<!-- AUTO-GENERATED:WIKI-MANAGER START -->", "")
    text = text.replace("<!-- AUTO-GENERATED:WIKI-MANAGER END -->", "")
    # Strip LLM thinking paragraphs
    lines = text.split("\n")
    cleaned = []
    skip = False
    for line in lines:
        if re.match(r'^(好的[，,]|我们被问到|用户要求|用户强调|首先[，,]|现在[，,]|输出格式要求)', line.strip()):
            skip = True
            continue
        if skip:
            if line.startswith("## "):
                skip = False
                cleaned.append(line)
            continue
        cleaned.append(line)
    text = "\n".join(cleaned)
    # Remove placeholder sections
    text = re.sub(r'\n## (摘要|关键信息)\n\n\*.*?待补充\*.*?(?=\n\n## |\Z)', '', text, flags=re.DOTALL)
    if len(text) > 6000:
        text = text[:5997] + "\n\n...(truncated)"
    return text.strip()


def get_title(filepath):
    text = filepath.read_text(encoding="utf-8")
    m = re.search(r'^title:\s*"(.*?)"', text, re.MULTILINE)
    if m:
        return m.group(1)
    m = re.search(r'^#\s+(.*)', text, re.MULTILINE)
    if m:
        return m.group(1).strip()
    return filepath.stem


def needs_summary(filepath):
    return "*摘要待补充*" in filepath.read_text(encoding="utf-8")


def needs_key_info(filepath):
    return "*关键信息待补充*" in filepath.read_text(encoding="utf-8")


def replace_placeholder(filepath, section_name, new_content):
    placeholder = f"*{section_name}待补充*"
    text = filepath.read_text(encoding="utf-8")
    if placeholder not in text:
        return False
    # Find the full placeholder line and replace it
    pattern = re.escape(placeholder) + r"[^\n]*"
    new_text = re.sub(pattern, new_content, text, count=1)
    if new_text != text and placeholder not in new_text:
        filepath.write_text(new_text, encoding="utf-8")
        return True
    return False


def call_llm(prompt):
    try:
        return call_llm_str(prompt, max_tokens=2048, temperature=0.3)
    except Exception as e:
        log_error(f"LLM call exception: {e}")
        return ""


def process_one(filepath):
    rel = str(filepath.relative_to(COMPILED_DIR))
    result = {"file": rel, "status": "ok", "summary": False, "key_info": False}

    try:
        need_s = needs_summary(filepath)
        need_k = needs_key_info(filepath)
        if not need_s and not need_k:
            result["status"] = "skipped"
            return result

        title = get_title(filepath)
        content = extract_page_content(filepath)

        if need_s and need_k:
            prompt = BOTH_PROMPT.format(title=title, content=content)
            llm_out = call_llm(prompt)
            if not llm_out:
                result["status"] = "llm_fail"
                return result
            # Parse structured output
            sm = re.search(r'##\s*摘要\s*\n(.*?)(?=\n##\s*关键信息|\Z)', llm_out, re.DOTALL)
            km = re.search(r'##\s*关键信息\s*\n(.*)', llm_out, re.DOTALL)
            summary = sm.group(1).strip() if sm else ""
            key_info = km.group(1).strip() if km else ""
            if summary and "素材不足" not in summary and replace_placeholder(filepath, "摘要", summary):
                result["summary"] = True
                log_info(f"✅ 摘要已写入: {rel}")
            if key_info and "素材不足" not in key_info and replace_placeholder(filepath, "关键信息", key_info):
                result["key_info"] = True
                log_info(f"✅ 关键信息已写入: {rel}")

        elif need_s:
            llm_out = call_llm(SUMMARY_ONLY_PROMPT.format(title=title, content=content))
            if llm_out:
                s = re.sub(r'^##\s*(摘要|关键信息)\s*\n*', '', llm_out).strip()
                if s and "素材不足" not in s and replace_placeholder(filepath, "摘要", s):
                    result["summary"] = True
                    log_info(f"✅ 摘要已写入: {rel}")

        elif need_k:
            llm_out = call_llm(KEY_INFO_ONLY_PROMPT.format(title=title, content=content))
            if llm_out:
                k = re.sub(r'^##\s*关键信息\s*\n*', '', llm_out).strip()
                if k and "素材不足" not in k and replace_placeholder(filepath, "关键信息", k):
                    result["key_info"] = True
                    log_info(f"✅ 关键信息已写入: {rel}")

        if needs_summary(filepath) or needs_key_info(filepath):
            result["status"] = "partial"
            log_warn(f"部分未完成: {rel}")

    except Exception as e:
        result["status"] = "error"
        result["error"] = str(e)
        log_error(f"Error: {rel}: {e}")

    return result


def collect_pages(category="", limit=0, offset=0):
    from subprocess import run, PIPE
    pages = set()
    for pattern in ["*摘要待补充*", "*关键信息待补充*"]:
        r = run(["grep", "-rl", pattern, str(COMPILED_DIR), "--include=*.md"], capture_output=True, text=True)
        for p in r.stdout.strip().split("\n"):
            if p.strip():
                pages.add(p.strip())

    paths = sorted([Path(p) for p in pages])
    if category:
        paths = [p for p in paths if category in p.parent.name or category in p.name]

    log_info(f"Found {len(paths)} pages needing treatment")
    paths = paths[offset:]
    if limit > 0:
        paths = paths[:limit]
    return paths


def main():
    parser = argparse.ArgumentParser(description="LLM recompile: generate missing summaries and key info")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--offset", "--index", type=int, default=0)
    parser.add_argument("--category", type=str, default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--batch", type=int, default=BATCH_SIZE)
    parser.add_argument("--delay", type=float, default=INTER_ITEM_DELAY)
    args = parser.parse_args()

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    paths = collect_pages(args.category, args.limit, args.offset)

    if not paths:
        log_info("No pages with placeholder patterns found. Nothing to do.")
        return

    if args.dry_run:
        for p in paths:
            rel = str(p.relative_to(COMPILED_DIR))
            has_s = needs_summary(p)
            has_k = needs_key_info(p)
            log_info(f"  {'📄📋' if has_s and has_k else '📄  ' if has_s else '  📋'} {rel}")
        return

    log_info(f"Processing {len(paths)} pages in batches of {args.batch}...")

    results = []
    for i in range(0, len(paths), args.batch):
        batch = paths[i:i + args.batch]
        bn = i // args.batch + 1
        tb = (len(paths) - 1) // args.batch + 1
        log_info(f"Batch {bn}/{tb}: {len(batch)} pages")

        for j, fp in enumerate(batch):
            if j > 0:
                time.sleep(args.delay)
            results.append(process_one(fp))

        if i + args.batch < len(paths):
            log_info("Sleeping 10s between batches...")
            time.sleep(10)

    ok = sum(1 for r in results if r["status"] == "ok")
    partial = sum(1 for r in results if r["status"] == "partial")
    fail = sum(1 for r in results if r["status"] == "llm_fail")
    err = sum(1 for r in results if r["status"] == "error")
    skip = sum(1 for r in results if r["status"] == "skipped")
    sw = sum(1 for r in results if r.get("summary"))
    kw = sum(1 for r in results if r.get("key_info"))

    log_info("=" * 55)
    log_info(f"Results: total={len(results)} ok={ok} partial={partial} fail={fail} error={err} skip={skip}")
    log_info(f"  Summary written: {sw}, Key info written: {kw}")

    if fail > 0 or err > 0:
        log_warn("Some failures - retry with --offset as needed")


if __name__ == "__main__":
    main()
