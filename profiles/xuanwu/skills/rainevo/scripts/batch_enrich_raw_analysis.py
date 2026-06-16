#!/usr/bin/env python3
"""
Batch append AI analysis sections to flagged Wiki finance raw stock files.

The source file list is read from logs/wiki_quality_daily_cron.log, using the
first JSON array and keeping entries whose recommendation is "flag".
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE = Path("/Users/loyuruan/.hermes/workspace")
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from skills.rainevo.core import llm_config


LOG_SOURCE = WORKSPACE / "logs" / "wiki_quality_daily_cron.log"
RAW_DIR = WORKSPACE / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw" / "个股分析"
RUNTIME_LOG_DIR = WORKSPACE / "logs"
BATCH_SIZE = 5
BATCH_SLEEP_SECONDS = 2
MAX_RETRIES = 2
MIN_EFFECTIVE_CHARS = 250
MAX_PROMPT_CHARS = 12000
INSUFFICIENT_MESSAGE = "素材不足，无法生成有效分析"

SYSTEM_PROMPT = "你是一个股票分析师。只能基于用户给出的新闻时间线素材做归纳分析，不引入外部知识。"

ANALYSIS_PROMPT = """请基于下面这个 Wiki raw 个股文件中的既有新闻时间线素材，生成一个可追加到文件末尾的 AI 分析小节。

严格要求：
- 只能使用素材中已有的信息，不得补充外部知识、实时行情、财务数据或公司背景。
- 不输出买卖建议，不预测具体股价。
- 若素材不足以支撑基本面、趋势和风险三项分析，只输出：素材不足，无法生成有效分析
- 否则必须按以下 Markdown 格式输出，且只输出这个小节：

## AI分析

**基本面判断**：...

**趋势观点**：...

**风险提示**：...

文件名：{filename}

新闻时间线素材：
{material}
"""


@dataclass(frozen=True)
class FlaggedFile:
    filepath: Path
    source_item: dict[str, Any]


def setup_logger() -> tuple[logging.Logger, Path]:
    RUNTIME_LOG_DIR.mkdir(parents=True, exist_ok=True)
    date_text = datetime.now().strftime("%Y%m%d")
    log_path = RUNTIME_LOG_DIR / f"batch_enrich_raw_analysis_{date_text}.log"

    logger = logging.getLogger("batch_enrich_raw_analysis")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger, log_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Append ## AI分析 sections to flagged Wiki finance raw files.",
    )
    parser.add_argument("--dry-run", action="store_true", help="List files only; do not call LLM or modify files.")
    parser.add_argument("--limit", type=int, default=0, help="Limit selected files; 0 means no limit.")
    parser.add_argument("--resume", action="store_true", help="Skip files that already contain ## AI分析 before applying limit.")
    parser.add_argument("--source-log", type=Path, default=LOG_SOURCE, help="Quality audit log containing the first JSON array.")
    return parser.parse_args()


def extract_first_json_array(text: str) -> list[Any]:
    decoder = json.JSONDecoder()
    start = text.find("[")
    while start >= 0:
        try:
            value, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            start = text.find("[", start + 1)
            continue
        if isinstance(value, list):
            return value
        start = text.find("[", start + 1)
    raise ValueError("No JSON array found in source log.")


def load_flagged_files(source_log: Path) -> list[FlaggedFile]:
    data = extract_first_json_array(source_log.read_text(encoding="utf-8"))
    flagged: list[FlaggedFile] = []

    for item in data:
        if not isinstance(item, dict) or item.get("recommendation") != "flag":
            continue
        raw_filepath = item.get("filepath")
        if not isinstance(raw_filepath, str) or not raw_filepath.strip():
            continue

        path = Path(raw_filepath)
        if not path.is_absolute():
            path = WORKSPACE / path
        flagged.append(FlaggedFile(filepath=path, source_item=item))

    return flagged


def is_under_raw_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to(RAW_DIR.resolve())
    except ValueError:
        return False
    return True


def has_ai_analysis(content: str) -> bool:
    return re.search(r"(?m)^## AI分析\s*$", content) is not None


def strip_frontmatter(content: str) -> str:
    if not content.startswith("---"):
        return content.strip()
    match = re.match(r"^---\s*\n.*?\n---\s*\n?", content, flags=re.DOTALL)
    if not match:
        return content.strip()
    return content[match.end() :].strip()


def extract_news_material(content: str) -> str:
    body = strip_frontmatter(content)
    if "## 原始素材备份" in body:
        body = body.split("## 原始素材备份", 1)[1]
    return body.strip()


def count_effective_chars(text: str) -> int:
    text = re.sub(r"[#*`\[\]()>|_\-\s]", "", text)
    return len(text)


def strip_code_fence(text: str) -> str:
    clean = text.strip()
    if clean.startswith("```"):
        clean = re.sub(r"^```(?:markdown|md)?\s*", "", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\s*```$", "", clean)
    return clean.strip()


def normalize_analysis(raw_output: str) -> tuple[str | None, str | None]:
    clean = strip_code_fence(raw_output)
    if not clean:
        return None, "empty_llm_output"

    if INSUFFICIENT_MESSAGE in clean:
        return None, INSUFFICIENT_MESSAGE

    marker = "## AI分析"
    if marker in clean:
        clean = clean[clean.index(marker) :].strip()
    else:
        clean = f"{marker}\n\n{clean}"

    required_patterns = [
        r"\*\*基本面判断\*\*[：:]",
        r"\*\*趋势观点\*\*[：:]",
        r"\*\*风险提示\*\*[：:]",
    ]
    missing = [pattern for pattern in required_patterns if re.search(pattern, clean) is None]
    if missing:
        return None, f"invalid_format_missing_sections:{','.join(missing)}"

    return clean.rstrip(), None


def call_analysis_llm(
    filepath: Path,
    material: str,
    logger: logging.Logger,
    max_total_attempts: int = 5,
) -> tuple[str | None, str | None]:
    prompt = ANALYSIS_PROMPT.format(
        filename=filepath.name,
        material=material[:MAX_PROMPT_CHARS],
    )

    last_error = "unknown"
    total_attempts = 0
    fallback_chain = [model for model in getattr(llm_config, "_FALLBACK_CHAIN", []) if model]
    if not fallback_chain:
        default_model = getattr(llm_config, "_DEFAULT_MODEL", None)
        if not default_model:
            return None, "llm_fallback_chain_unavailable"
        fallback_chain = [default_model]

    for attempt in range(1, MAX_RETRIES + 2):
        if total_attempts >= max_total_attempts:
            last_error = f"max_total_attempts_exceeded:{max_total_attempts}"
            logger.error(
                "LLM total attempt limit reached for %s: %s/%s",
                filepath,
                total_attempts,
                max_total_attempts,
            )
            break

        logger.info(
            "LLM attempt %s/%s for %s (total %s/%s)",
            attempt,
            MAX_RETRIES + 1,
            filepath,
            total_attempts,
            max_total_attempts,
        )
        raw_output = ""

        for model in fallback_chain:
            if total_attempts >= max_total_attempts:
                last_error = f"max_total_attempts_exceeded:{max_total_attempts}"
                logger.error(
                    "LLM total attempt limit reached for %s: %s/%s",
                    filepath,
                    total_attempts,
                    max_total_attempts,
                )
                break

            remaining_attempts = max_total_attempts - total_attempts
            original_max_retries = getattr(llm_config, "_MAX_RETRIES", None)
            if original_max_retries is not None:
                llm_config._MAX_RETRIES = max(0, min(original_max_retries, remaining_attempts - 1))

            result: dict[str, Any] | None = None
            try:
                result = llm_config.call_llm(
                    prompt,
                    system_prompt=SYSTEM_PROMPT,
                    max_tokens=1200,
                    temperature=0.2,
                    model=model,
                )
            except Exception as exc:  # noqa: BLE001 - batch job must continue
                total_attempts += 1
                last_error = f"exception:{exc}"
                logger.warning("LLM model call raised for %s: %s", filepath, last_error)
                continue
            finally:
                if original_max_retries is not None:
                    llm_config._MAX_RETRIES = original_max_retries

            spent_attempts = int(result.get("retries", 0)) + 1
            total_attempts += min(spent_attempts, remaining_attempts)

            if result.get("ok"):
                raw_output = str(result.get("content") or "")
                break

            last_error = str(result.get("error") or "empty response")
            logger.warning(
                "LLM model failed for %s (model=%s, total %s/%s): %s",
                filepath,
                model or "default",
                total_attempts,
                max_total_attempts,
                last_error,
            )

        analysis, error = normalize_analysis(raw_output)
        if analysis:
            return analysis, None
        last_error = error or last_error or "invalid_output"

        logger.warning(
            "LLM attempt failed for %s (total %s/%s): %s",
            filepath,
            total_attempts,
            max_total_attempts,
            last_error,
        )
        if total_attempts >= max_total_attempts:
            last_error = f"max_total_attempts_exceeded:{max_total_attempts}:{last_error}"
            break
        if attempt <= MAX_RETRIES:
            time.sleep(1)

    return None, last_error


def select_files(flagged: list[FlaggedFile], resume: bool, limit: int, logger: logging.Logger) -> list[FlaggedFile]:
    selected: list[FlaggedFile] = []
    for item in flagged:
        if not is_under_raw_dir(item.filepath):
            logger.warning("SKIP outside raw dir: %s", item.filepath)
            continue
        if not item.filepath.exists():
            logger.warning("SKIP missing file: %s", item.filepath)
            continue
        if resume:
            content = item.filepath.read_text(encoding="utf-8")
            if has_ai_analysis(content):
                logger.info("RESUME skip existing AI analysis: %s", item.filepath)
                continue
        selected.append(item)
        if limit and len(selected) >= limit:
            break
    return selected


def process_file(item: FlaggedFile, logger: logging.Logger) -> str:
    path = item.filepath
    content = path.read_text(encoding="utf-8")
    if has_ai_analysis(content):
        logger.info("SKIP existing AI analysis: %s", path)
        return "skipped_existing"

    material = extract_news_material(content)
    effective_chars = count_effective_chars(material)
    if effective_chars < MIN_EFFECTIVE_CHARS:
        logger.info("SKIP insufficient material: %s (%s chars) - %s", path, effective_chars, INSUFFICIENT_MESSAGE)
        return "skipped_insufficient"

    analysis, error = call_analysis_llm(path, material, logger)
    if not analysis:
        logger.error("SKIP LLM failed after retries: %s - %s", path, error)
        return "failed_llm"

    path.write_text(f"{content.rstrip()}\n\n{analysis}\n", encoding="utf-8")
    logger.info("APPENDED AI analysis: %s", path)
    return "appended"


def print_dry_run(
    selected: list[FlaggedFile],
    total_flagged: int,
    resume: bool,
    limit: int,
    source_log: Path,
    log_path: Path,
) -> None:
    print("=== batch_enrich_raw_analysis dry-run ===")
    print(f"source_log: {source_log}")
    print(f"log_file: {log_path}")
    print(f"total_flagged: {total_flagged}")
    print(f"resume: {resume}")
    print(f"limit: {limit or 'none'}")
    print(f"selected: {len(selected)}")
    for idx, item in enumerate(selected, 1):
        rel = item.filepath.relative_to(WORKSPACE)
        print(f"{idx:02d}. {rel}")


def main() -> int:
    args = parse_args()
    logger, log_path = setup_logger()
    logger.info("START dry_run=%s limit=%s resume=%s source_log=%s", args.dry_run, args.limit, args.resume, args.source_log)

    try:
        flagged = load_flagged_files(args.source_log)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Failed to load flagged files: %s", exc)
        return 2

    selected = select_files(flagged, args.resume, args.limit, logger)
    if args.dry_run:
        print_dry_run(selected, len(flagged), args.resume, args.limit, args.source_log, log_path)
        logger.info("DRY-RUN complete selected=%s total_flagged=%s", len(selected), len(flagged))
        return 0

    stats = {
        "appended": 0,
        "skipped_existing": 0,
        "skipped_insufficient": 0,
        "failed_llm": 0,
    }

    for batch_start in range(0, len(selected), BATCH_SIZE):
        batch = selected[batch_start : batch_start + BATCH_SIZE]
        logger.info("Batch %s-%s/%s", batch_start + 1, batch_start + len(batch), len(selected))
        for item in batch:
            result = process_file(item, logger)
            stats[result] = stats.get(result, 0) + 1

        if batch_start + BATCH_SIZE < len(selected):
            logger.info("Sleeping %ss before next batch", BATCH_SLEEP_SECONDS)
            time.sleep(BATCH_SLEEP_SECONDS)

    logger.info("DONE selected=%s stats=%s log_file=%s", len(selected), stats, log_path)
    print("=== batch_enrich_raw_analysis complete ===")
    print(f"log_file: {log_path}")
    print(f"selected: {len(selected)}")
    for key, value in stats.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
