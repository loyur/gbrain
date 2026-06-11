#!/usr/bin/env python3
"""Generate teacher samples and local-model baseline outputs.

This is phase 1 of local model distillation: collect supervised JSONL records
and compare routed local model outputs against the configured teachers. It does
not train or replace any model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from skills.SupremeFormless.core.llm.caller import call_llm


def run_cli_agent(command: list[str], *, env: dict[str, str] | None = None, timeout: int) -> subprocess.CompletedProcess[str]:
    process = subprocess.Popen(
        command,
        cwd=str(WORKSPACE_ROOT),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = process.communicate()
        raise subprocess.TimeoutExpired(command, timeout, output=stdout, stderr=stderr)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


MODEL_TUNING_WORKDIR = Path(os.environ.get("MODEL_TUNING_WORKDIR", WORKSPACE_ROOT)).expanduser()
DISTILL_ROOT = Path(
    os.environ.get("DISTILL_ROOT", MODEL_TUNING_WORKDIR / "data" / "distill")
).expanduser()
WIKI_ROOT = WORKSPACE_ROOT / "skills" / "rainevo" / "memory" / "MacClaw"
DEFAULT_TEACHER_MODELS = ["kimi/kimi-for-coding", "opencode-go/deepseek-v4-pro"]
LOCAL_8B_MODEL = os.environ.get("DISTILL_8B_MODEL", "loyu-qwen3-8b")
LOCAL_31B_MODEL = os.environ.get(
    "DISTILL_31B_EVAL_MODEL",
    os.environ.get("DISTILL_31B_MODEL", "loyu-gemma4-31b-q5"),
)
TRAIN_31B_BASE_DIR = Path(
    os.environ.get(
        "TRAIN_31B_BASE_DIR",
        "/Volumes/HermesModelTuningData/hermes-model-tuning/models/gemma-4-31B-mlx-4bit",
    )
)
MAIN_SESSION_SOURCE_FILES = [
    WORKSPACE_ROOT / "AGENTS.md",
    WORKSPACE_ROOT / "rules" / "routing.md",
    WORKSPACE_ROOT / "rules" / "gates.md",
    WORKSPACE_ROOT / "rules" / "roles.md",
    Path.home() / ".hermes" / "cron" / "jobs.json",
    WORKSPACE_ROOT / "docs" / "ollama_64g_studio_model_plan_2026-05-13.md",
]
FINANCE_REPORT_DIRS = [
    WORKSPACE_ROOT / "skills" / "SupremeFormless" / "public" / "evening_report",
    WORKSPACE_ROOT / "reports",
]
DEPRECATED_TRAINING_TASKS = {"wiki_compile"}
MAIN_SESSION_TASKS = {"main_session_adaptation", "main_session_qa"}
ZHANGJUZHENG_TASKS = {"zhangjuzheng_wiki_compile", "zhangjuzheng_wiki_health"}
OLLAMA_URL = os.environ.get("DISTILL_OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
MAX_INPUT_CHARS = int(os.environ.get("DISTILL_MAX_INPUT_CHARS", "6000"))
OPENCODE_TEACHER_TIMEOUT = int(os.environ.get("DISTILL_OPENCODE_TIMEOUT", "600"))
GBRAIN_GRAPH_DATA = WORKSPACE_ROOT / "memory" / "graph" / "graph_data.json"
RAINEVO_EXPERIENCE_DIRS = [
    WORKSPACE_ROOT / ".learnings",
    WORKSPACE_ROOT / "memory" / "learning",
    WORKSPACE_ROOT / "memory" / "logs",
    WIKI_ROOT / "ai" / "compiled" / "learnings",
    WIKI_ROOT / "ai" / "raw" / "经验沉淀",
]
SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|token|password|cookie|authorization)\s*[:=]\s*['\"]?[^'\"\s]+"
)
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


@dataclass(slots=True)
class DistillTask:
    task: str
    instruction: str
    input: str
    source_ids: list[str]


def parse_teacher_models(env: dict[str, str] | None = None) -> list[str]:
    source = env if env is not None else os.environ
    raw = source.get("DISTILL_TEACHER_MODELS") or source.get("DISTILL_TEACHER_MODEL") or ""
    if not raw.strip():
        return DEFAULT_TEACHER_MODELS.copy()
    models = [item.strip() for item in raw.split(",") if item.strip()]
    return models or DEFAULT_TEACHER_MODELS.copy()


TEACHER_MODELS = parse_teacher_models()


def quantization_profiles() -> dict[str, dict[str, Any]]:
    return {
        "q5": {
            "method": "Q5_K_M",
            "default": True,
            "artifact_suffix": "Q5_K_M.gguf",
            "ollama_tag_suffix": "q5",
            "use_case": "default local inference on the 64G Mac Studio with better memory headroom",
        },
        "q8": {
            "method": "Q8_0",
            "default": False,
            "artifact_suffix": "Q8_0.gguf",
            "ollama_tag_suffix": "q8",
            "use_case": "higher-fidelity local evaluation or manual promotion when memory pressure is acceptable",
        },
    }


def quantization_profile(choice: str | None) -> dict[str, Any]:
    normalized = (choice or "q5").lower().replace("-", "_")
    aliases = {
        "q5": "q5",
        "q5_k_m": "q5",
        "q8": "q8",
        "q8_0": "q8",
    }
    key = aliases.get(normalized)
    if not key:
        raise ValueError(f"unsupported quantization profile: {choice}")
    return quantization_profiles()[key]


def now_stamp() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y%m%d")


def ensure_dirs() -> None:
    for name in ("raw", "teacher", "eval", "accepted"):
        (DISTILL_ROOT / name).mkdir(parents=True, exist_ok=True)


def redact(text: str) -> str:
    text = SECRET_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", text or "")
    text = re.sub(r"sk-[A-Za-z0-9_-]{12,}", "sk-[REDACTED]", text)
    text = re.sub(r"AKIA[0-9A-Z]{16}", "AKIA[REDACTED]", text)
    return text.strip()[:MAX_INPUT_CHARS]


def strip_opencode_output(text: str) -> str:
    lines = []
    for line in ANSI_RE.sub("", text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("> ") and "·" in stripped:
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def resolve_teacher_transport(model: str) -> tuple[str, str]:
    if model == "kimi/kimi-for-coding" or model == "kimi-coding/kimi-for-coding":
        return ("claude-code", model)
    if model.startswith("opencode-go/"):
        return ("opencode-cli", model)
    return ("direct", model)


def load_hermes_saved_env() -> None:
    config_path = Path(os.environ.get("HERMES_CONFIG_PATH", Path.home() / ".hermes" / "config.yaml")).expanduser()
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    saved_env = payload.get("env")
    if not isinstance(saved_env, dict):
        return
    for key in ("OPENCODE_API_KEY",):
        value = saved_env.get(key)
        if isinstance(value, str) and value.strip() and not os.environ.get(key):
            os.environ[key] = value.strip()


def read_saved_auth_key(provider: str) -> str:
    profile_paths = [
        Path.home() / ".hermes" / "agents" / "xiangyu" / "agent" / "auth-profiles.json",
        Path.home() / ".hermes" / "agents" / "main" / "agent" / "auth-profiles.json",
        Path.home() / ".hermes" / "agents" / "baiqi" / "agent" / "auth-profiles.json",
        Path.home() / ".hermes" / "agents" / "zhangliang" / "agent" / "auth-profiles.json",
    ]
    for path in profile_paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        profiles = payload.get("profiles")
        if not isinstance(profiles, dict):
            continue
        for profile in profiles.values():
            if not isinstance(profile, dict):
                continue
            if profile.get("provider") == provider and isinstance(profile.get("key"), str):
                key = profile["key"].strip()
                if key:
                    return key
    return ""


def file_id(path: Path) -> str:
    resolved = path.expanduser().resolve()
    try:
        return str(resolved.relative_to(WORKSPACE_ROOT))
    except ValueError:
        hermes_root = WORKSPACE_ROOT.parent
        try:
            return f"hermes:{resolved.relative_to(hermes_root)}"
        except ValueError:
            return str(resolved)


def read_text(path: Path, limit: int = MAX_INPUT_CHARS) -> str:
    try:
        return redact(path.read_text(encoding="utf-8", errors="ignore")[:limit])
    except OSError:
        return ""


def iter_wiki_compile_tasks(limit: int) -> Iterable[DistillTask]:
    raw_files = sorted(
        (p for p in WIKI_ROOT.glob("*/raw/**/*.md") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    yielded = 0
    for raw_path in raw_files:
        if yielded >= limit:
            break
        raw_text = read_text(raw_path)
        if len(raw_text) < 200:
            continue
        domain = raw_path.relative_to(WIKI_ROOT).parts[0]
        yield DistillTask(
            task="wiki_compile",
            instruction=(
                "把输入的 Wiki raw 资料整理成 Hermes compiled 页面草稿。"
                "保留可验证事实，使用 Markdown，包含摘要、关键信息、来源线索、待验证事项。"
            ),
            input=raw_text,
            source_ids=[file_id(raw_path), f"domain:{domain}"],
        )
        yielded += 1


def iter_zhangjuzheng_wiki_compile_tasks(limit: int) -> Iterable[DistillTask]:
    raw_files = sorted(
        (p for p in WIKI_ROOT.glob("*/raw/**/*.md") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    yielded = 0
    for raw_path in raw_files:
        if yielded >= limit:
            break
        raw_text = read_text(raw_path)
        if len(raw_text) < 200:
            continue
        domain = raw_path.relative_to(WIKI_ROOT).parts[0]
        yield DistillTask(
            task="zhangjuzheng_wiki_compile",
            instruction=(
                "按张居正职责把 Wiki raw 资料整理成 compiled 页面正文草稿。"
                "只生成自动正文，不生成 YAML frontmatter 或 AUTO-GENERATED 包裹标记；"
                "保留来源线索、标出不确定事项，并使用稳定的 Wiki 小节结构。"
            ),
            input=raw_text,
            source_ids=[file_id(raw_path), f"domain:{domain}"],
        )
        yielded += 1


def iter_zhangjuzheng_wiki_health_tasks(limit: int) -> Iterable[DistillTask]:
    compiled_files = sorted(
        (path for path in WIKI_ROOT.glob("*/compiled/**/*.md") if path.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    yielded = 0
    for path in compiled_files:
        if yielded >= limit:
            break
        text = read_text(path)
        if len(text) < 200:
            continue
        domain = path.relative_to(WIKI_ROOT).parts[0]
        yield DistillTask(
            task="zhangjuzheng_wiki_health",
            instruction=(
                "按张居正职责检查 compiled Wiki 页面健康度。输出 Markdown，指出结构问题、"
                "来源保真问题、待验证事实、索引/归档建议和低风险修复方向；不做研究扩写。"
            ),
            input=text,
            source_ids=[file_id(path), f"domain:{domain}"],
        )
        yielded += 1


def iter_rainevo_qa_tasks(limit: int) -> Iterable[DistillTask]:
    if limit <= 0 or not GBRAIN_GRAPH_DATA.exists():
        return

    try:
        payload = json.loads(GBRAIN_GRAPH_DATA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[WARN] skip rainevo_qa samples: {exc}", file=sys.stderr)
        return

    pages = payload.get("pages") if isinstance(payload, dict) else None
    links = payload.get("links") if isinstance(payload, dict) else None
    if not isinstance(pages, list) or not isinstance(links, list):
        return

    by_slug = {
        str(page.get("slug")): page
        for page in pages
        if isinstance(page, dict) and page.get("slug")
    }
    adjacency: dict[str, list[dict[str, Any]]] = {slug: [] for slug in by_slug}
    for link in links:
        if not isinstance(link, dict):
            continue
        from_slug = str(link.get("from_slug") or "")
        to_slug = str(link.get("to_slug") or "")
        if from_slug in adjacency:
            adjacency[from_slug].append(link)
        if to_slug in adjacency:
            adjacency[to_slug].append(link)

    ranked_slugs = sorted(
        by_slug,
        key=lambda slug: (-len(adjacency.get(slug, [])), str(by_slug[slug].get("title") or slug)),
    )
    yielded = 0
    for slug in ranked_slugs:
        if yielded >= limit:
            break
        page = by_slug[slug]
        page_links = adjacency.get(slug, [])[:20]
        if not page_links:
            continue
        neighbors: list[dict[str, str]] = []
        for link in page_links:
            from_slug = str(link.get("from_slug") or "")
            to_slug = str(link.get("to_slug") or "")
            other_slug = to_slug if from_slug == slug else from_slug
            other = by_slug.get(other_slug, {})
            neighbors.append(
                {
                    "slug": other_slug,
                    "title": str(other.get("title") or other_slug),
                    "link_type": str(link.get("link_type") or ""),
                    "context": str(link.get("context") or "")[:240],
                }
            )
        graph_context = {
            "page": {
                "slug": slug,
                "title": page.get("title") or slug,
                "type": page.get("type") or "",
                "source_id": page.get("source_id") or "",
                "updated_at": str(page.get("updated_at") or ""),
            },
            "neighbors": neighbors,
        }
        yield DistillTask(
            task="rainevo_qa",
            instruction=(
                "基于 Rainevo 页面及其链接关系生成高质量问答样本。"
                "问题应考察概念、关系、证据线索和可验证边界；答案要引用页面 slug 或 title。"
            ),
            input=redact(json.dumps(graph_context, ensure_ascii=False, indent=2)),
            source_ids=[f"rainevo:{slug}", file_id(GBRAIN_GRAPH_DATA)],
        )
        yielded += 1


def iter_rainevo_experience_tasks(limit: int) -> Iterable[DistillTask]:
    files: list[Path] = []
    for root in RAINEVO_EXPERIENCE_DIRS:
        if root.exists():
            files.extend(path for path in root.rglob("*.md") if path.is_file())
    files = sorted(set(files), key=lambda p: p.stat().st_mtime, reverse=True)

    yielded = 0
    for path in files:
        if yielded >= limit:
            break
        text = read_text(path)
        if len(text) < 160:
            continue
        yield DistillTask(
            task="rainevo_experience",
            instruction=(
                "把 rainevo 运行经验提炼成主会话 31B 可学习的操作原则、失败模式、"
                "修复策略和边界条件。输出 Markdown，必须区分稳定经验、适用条件、反例和来源线索。"
            ),
            input=text,
            source_ids=[file_id(path)],
        )
        yielded += 1


def iter_rainevo_knowledge_tasks(limit: int) -> Iterable[DistillTask]:
    compiled_files = sorted(
        (path for path in WIKI_ROOT.glob("*/compiled/**/*.md") if path.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    yielded = 0
    for path in compiled_files:
        if yielded >= limit:
            break
        text = read_text(path)
        if len(text) < 200:
            continue
        domain = path.relative_to(WIKI_ROOT).parts[0]
        yield DistillTask(
            task="rainevo_knowledge",
            instruction=(
                "基于 rainevo compiled Wiki 页面生成主会话 31B 训练样本。"
                "提炼知识结构、证据引用方式、可复用判断框架和需要 RAG 注入的事实边界。"
            ),
            input=text,
            source_ids=[file_id(path), f"domain:{domain}"],
        )
        yielded += 1


def iter_crawler_preprocess_tasks(limit: int) -> Iterable[DistillTask]:
    try:
        import psycopg
        from skills.SupremeFormless.core.settings import get_db_url
    except Exception:
        return

    sql = """
        SELECT msg_id, source, title, content
          FROM news_data
         WHERE COALESCE(title, '') <> ''
         ORDER BY COALESCE(pub_date, created_at) DESC NULLS LAST
         LIMIT %s
    """
    try:
        with psycopg.connect(get_db_url()) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (limit,))
                rows = cur.fetchall()
    except Exception as exc:
        print(f"[WARN] skip crawler_preprocess DB samples: {exc}", file=sys.stderr)
        return

    for msg_id, source, title, content in rows:
        text = redact(f"来源: {source}\n标题: {title}\n正文: {content or ''}")
        if len(text) < 80:
            continue
        yield DistillTask(
            task="crawler_preprocess",
            instruction=(
                "对财经新闻/帖子做入库前预处理，只输出 JSON："
                "category, summary, stock_codes, keywords, relevance, sentiment。"
            ),
            input=text,
            source_ids=[str(msg_id), str(source or "")],
        )


def iter_main_session_adaptation_tasks(limit: int) -> Iterable[DistillTask]:
    files = [path for path in MAIN_SESSION_SOURCE_FILES if path.is_file()]
    files = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)

    yielded = 0
    for path in files:
        if yielded >= limit:
            break
        text = read_text(path)
        if len(text) < 200:
            continue
        yield DistillTask(
            task="main_session_adaptation",
            instruction=(
                "把 Hermes 卧龙主会话职责提炼成 mixed_4_6 学生模型可学习的操作样本。"
                "聚焦问答澄清、Recall Brief、角色路由、派工边界、复核/commit 收口、"
                "上下文预算和高后果确认。输出 Markdown，必须包含任务意图、决策依据、"
                "边界条件、可验证验收点和不应写入权重的易变事实。"
            ),
            input=text,
            source_ids=[file_id(path)],
        )
        yielded += 1


def iter_main_session_qa_tasks(limit: int) -> Iterable[DistillTask]:
    files = [path for path in MAIN_SESSION_SOURCE_FILES if path.is_file()]
    yielded = 0
    for path in files:
        if yielded >= limit:
            break
        text = read_text(path)
        if len(text) < 200:
            continue
        yield DistillTask(
            task="main_session_qa",
            instruction=(
                "基于 Hermes 卧龙主会话规则生成 3-5 组问答样本。问题应覆盖澄清、"
                "Recall Brief、路由、角色边界、复核门禁、commit 收口、上下文预算、"
                "模型调优边界和破坏性操作确认；答案必须引用来源文件名，避免编造新规则。"
            ),
            input=text,
            source_ids=[file_id(path)],
        )
        yielded += 1


def iter_finance_analysis_tasks(limit: int) -> Iterable[DistillTask]:
    files: list[Path] = []
    for root in FINANCE_REPORT_DIRS:
        if root.exists():
            files.extend(path for path in root.rglob("*.md") if path.is_file())
    files = sorted(set(files), key=lambda p: p.stat().st_mtime, reverse=True)

    yielded = 0
    for path in files:
        if yielded >= limit:
            break
        text = read_text(path)
        if len(text) < 300:
            continue
        yield DistillTask(
            task="finance_analysis",
            instruction=(
                "把历史金融分析报告提炼成 31B MLX 4bit 学生模型的评测/训练样本。"
                "输出结构化 Markdown，重点学习分析框架、证据组织、风险边界和复盘方式；"
                "不要把实时行情、仓位或短期价格事实当作稳定知识写入权重。"
            ),
            input=text,
            source_ids=[file_id(path)],
        )
        yielded += 1


def task_key(task: DistillTask) -> str:
    payload = json.dumps(
        {"task": task.task, "instruction": task.instruction, "input": task.input, "source_ids": task.source_ids},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_prompt(task: DistillTask) -> str:
    return f"""你是高质量 teacher，用于蒸馏和评测本地模型。

任务类型: {task.task}
指令: {task.instruction}

要求:
1. 输出必须是可直接作为学生模型监督样本的最终答案。
2. 不要泄露或复述疑似密钥、cookie、token、密码。
3. crawler_preprocess 必须输出严格 JSON。
4. 单个输入只输出一份紧凑监督答案，不要扩写成整套课程、批量样本或多章节长报告。
5. main_session_adaptation/main_session_qa 仅服务 31B 主会话对照/边界收口数据，不属于张居正主模型训练轨道；必须包含边界条件、验收点和来源文件名。
6. zhangjuzheng_wiki_compile/zhangjuzheng_wiki_health 只服务 mixed_4_6 张居正职责训练，必须保留来源线索并标注不确定事项。
7. finance_analysis 只可作为显式评测/分析框架任务，不得混入默认主会话训练。
8. rainevo_qa 输出 3-5 组问答，答案必须保留证据页面 slug/title。
9. rainevo_experience 输出稳定经验、适用条件、反例和来源线索。
10. rainevo_knowledge 输出知识结构、引用方式、判断框架和事实边界。

输入:
{task.input}
"""


def call_hermes_teacher(task: DistillTask, model: str) -> str:
    result = subprocess.run(
        [
            "hermes",
            "infer",
            "model",
            "run",
            "--model",
            model,
            "--prompt",
            build_prompt(task),
            "--json",
        ],
        cwd=str(WORKSPACE_ROOT),
        text=True,
        capture_output=True,
        timeout=OPENCODE_TEACHER_TIMEOUT,
        check=False,
    )
    if result.returncode != 0:
        detail = strip_opencode_output(result.stderr) or strip_opencode_output(result.stdout) or f"exit {result.returncode}"
        raise RuntimeError(f"hermes teacher failed: {detail}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"hermes teacher returned invalid JSON: {exc}") from exc
    outputs = payload.get("outputs") if isinstance(payload, dict) else None
    if not isinstance(outputs, list):
        raise RuntimeError("hermes teacher returned no outputs")
    text = "\n".join(str(item.get("text") or "") for item in outputs if isinstance(item, dict)).strip()
    if not text:
        raise RuntimeError("hermes teacher returned empty output")
    return text


def call_claude_code_teacher(task: DistillTask, model: str) -> str:
    key = os.environ.get("KIMI_API_KEY", "").strip() or read_saved_auth_key("kimi")
    if not key:
        raise RuntimeError("KIMI_API_KEY is not set and no saved kimi auth profile was found")

    env = os.environ.copy()
    env["ANTHROPIC_BASE_URL"] = "https://api.kimi.com/coding/"
    env["ANTHROPIC_API_KEY"] = key
    result = run_cli_agent(
        [
            "claude",
            "--bare",
            "--no-session-persistence",
            "--output-format",
            "text",
            "-p",
            build_prompt(task),
        ],
        env=env,
        timeout=OPENCODE_TEACHER_TIMEOUT,
    )
    output = strip_opencode_output(result.stdout)
    if result.returncode != 0:
        detail = strip_opencode_output(result.stderr) or output or f"exit {result.returncode}"
        raise RuntimeError(f"claude-code teacher failed for {model}: {detail}")
    if not output:
        raise RuntimeError(f"claude-code teacher returned empty output for {model}")
    return output


def call_opencode_teacher(task: DistillTask, model: str) -> str:
    load_hermes_saved_env()
    prompt = build_prompt(task)
    try:
        result = run_cli_agent(
            [
                "opencode",
                "run",
                prompt,
                "-m",
                model,
                "--pure",
            ],
            timeout=OPENCODE_TEACHER_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"opencode teacher failed: {exc}") from exc

    output = strip_opencode_output(result.stdout)
    if result.returncode != 0:
        detail = strip_opencode_output(result.stderr) or output or f"exit {result.returncode}"
        raise RuntimeError(f"opencode teacher failed: {detail}")
    if not output:
        raise RuntimeError("opencode teacher returned empty output")
    return output


def call_teacher(task: DistillTask, model: str) -> str:
    transport, resolved_model = resolve_teacher_transport(model)
    if transport == "claude-code":
        return call_claude_code_teacher(task, resolved_model)
    if transport == "opencode-cli":
        return call_opencode_teacher(task, resolved_model)

    load_hermes_saved_env()
    result = call_llm(
        build_prompt(task),
        system_prompt="你是高质量蒸馏 teacher，重视结构、引用保真和可验证性。",
        max_tokens=2048,
        temperature=0.1,
        model=model,
    )
    if not result.get("ok"):
        raise RuntimeError(str(result.get("error") or "teacher call failed"))
    return str(result.get("content") or "").strip()


def teacher_disable_after_errors(env: dict[str, str] | None = None) -> int:
    raw = (env or os.environ).get("DISTILL_TEACHER_DISABLE_AFTER_ERRORS", "0").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def iter_teacher_rows(
    tasks: Iterable[DistillTask],
    teacher_models: list[str],
    teacher_caller: Callable[[DistillTask, str], str] = call_teacher,
    completed_keys: set[tuple[str, str]] | None = None,
    disable_after_errors: int | None = None,
) -> Iterable[dict[str, Any]]:
    disabled_teachers: set[str] = set()
    error_counts: dict[str, int] = {}
    if disable_after_errors is None:
        disable_after_errors = teacher_disable_after_errors()
    completed_keys = completed_keys or set()
    for task in tasks:
        for teacher_model in teacher_models:
            if (task_key(task), teacher_model) in completed_keys:
                continue
            if teacher_model in disabled_teachers:
                continue
            print(
                f"[OK] teacher start: {teacher_model} task={task.task} id={task_key(task)}",
                flush=True,
            )
            row: dict[str, Any] = {
                "id": task_key(task),
                "task": task.task,
                "instruction": task.instruction,
                "input": task.input,
                "source_ids": task.source_ids,
                "teacher": teacher_model,
                "teacher_models": teacher_models,
                "quality": None,
            }
            try:
                row["output"] = teacher_caller(task, teacher_model)
                row["status"] = "ok"
                error_counts[teacher_model] = 0
            except Exception as exc:
                row["output"] = ""
                row["status"] = "error"
                row["error"] = str(exc)
                error_counts[teacher_model] = error_counts.get(teacher_model, 0) + 1
                if disable_after_errors and error_counts[teacher_model] >= disable_after_errors:
                    disabled_teachers.add(teacher_model)
                    print(
                        f"[WARN] teacher disabled after {error_counts[teacher_model]} consecutive errors: {teacher_model}",
                        file=sys.stderr,
                    )
                print(f"[WARN] teacher failed: {teacher_model}: {exc}", file=sys.stderr)
            yield row


def collect_teacher_rows(
    tasks: Iterable[DistillTask],
    teacher_models: list[str],
    teacher_caller: Callable[[DistillTask, str], str] = call_teacher,
    completed_keys: set[tuple[str, str]] | None = None,
    disable_after_errors: int | None = None,
) -> list[dict[str, Any]]:
    return list(iter_teacher_rows(tasks, teacher_models, teacher_caller, completed_keys, disable_after_errors))


def call_ollama(model: str, task: DistillTask) -> str:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": build_prompt(task)}],
        "stream": False,
        "think": False,
        "keep_alive": "5m" if "8b" in model.lower() else "30m",
        "options": {"temperature": 0.1, "num_predict": 2048},
    }
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return f"[LOCAL_MODEL_ERROR] {type(exc).__name__}: {exc}"
    message = body.get("message") if isinstance(body, dict) else None
    return str((message or {}).get("content") or "").strip()


def iter_local_eval_rows(
    tasks: Iterable[DistillTask],
    *,
    eval_caller: Callable[[str, DistillTask], str] = call_ollama,
    limit: int = 0,
) -> Iterable[dict[str, Any]]:
    for index, task in enumerate(tasks):
        if limit and index >= limit:
            break
        row: dict[str, Any] = {
            "id": task_key(task),
            "task": task.task,
            "source_ids": task.source_ids,
            "teacher_models": TEACHER_MODELS,
        }
        for model in local_models_for_task(task):
            row[model] = eval_caller(model, task)
        yield row


def collect_local_eval_rows(
    tasks: Iterable[DistillTask],
    *,
    eval_caller: Callable[[str, DistillTask], str] = call_ollama,
    limit: int = 0,
) -> list[dict[str, Any]]:
    return list(iter_local_eval_rows(tasks, eval_caller=eval_caller, limit=limit))


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    count = 0
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    return count


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        f.flush()


def load_raw_tasks(path: Path) -> list[DistillTask]:
    tasks: list[DistillTask] = []
    if not path.exists():
        return tasks
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            task = row.get("task")
            instruction = row.get("instruction")
            input_text = row.get("input")
            source_ids = row.get("source_ids")
            if not all(isinstance(value, str) for value in (task, instruction, input_text)):
                continue
            if not isinstance(source_ids, list):
                source_ids = []
            tasks.append(
                DistillTask(
                    task=str(task),
                    instruction=str(instruction),
                    input=str(input_text),
                    source_ids=[str(source_id) for source_id in source_ids],
                )
            )
    return tasks


def load_completed_teacher_keys(path: Path) -> set[tuple[str, str]]:
    completed: set[tuple[str, str]] = set()
    if not path.exists():
        return completed
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("status") != "ok":
                continue
            task_id = row.get("id")
            teacher = row.get("teacher")
            if isinstance(task_id, str) and isinstance(teacher, str):
                completed.add((task_id, teacher))
    return completed


def local_models_for_task(task: DistillTask) -> list[str]:
    if task.task == "crawler_preprocess":
        return [LOCAL_8B_MODEL]
    if task.task in MAIN_SESSION_TASKS or task.task in ZHANGJUZHENG_TASKS:
        return [LOCAL_31B_MODEL]
    return [LOCAL_31B_MODEL]


def collect_tasks(limit: int, task_type: str) -> list[DistillTask]:
    if task_type in DEPRECATED_TRAINING_TASKS:
        return []

    tasks: list[DistillTask] = []
    small_bucket = max(1, limit // 8)
    if task_type in {"all", "crawler_preprocess"}:
        tasks.extend(iter_crawler_preprocess_tasks(max(1, limit // 5)) or [])
    if task_type in {"all", "27b_role_split", "27b_main", "main_session_adaptation"}:
        tasks.extend(iter_main_session_adaptation_tasks(max(1, limit // 4)) or [])
    if task_type in {"all", "27b_role_split", "27b_main", "main_session_qa"}:
        tasks.extend(iter_main_session_qa_tasks(small_bucket) or [])
    if task_type in {"all", "27b_role_split", "27b_zhangjuzheng", "zhangjuzheng_wiki_compile"}:
        tasks.extend(iter_zhangjuzheng_wiki_compile_tasks(max(1, limit // 4)) or [])
    if task_type in {"all", "27b_role_split", "27b_zhangjuzheng", "zhangjuzheng_wiki_health"}:
        tasks.extend(iter_zhangjuzheng_wiki_health_tasks(small_bucket) or [])
    if task_type in {"all", "rainevo_qa"}:
        if task_type != "all":
            tasks.extend(iter_rainevo_qa_tasks(small_bucket) or [])
    if task_type in {"all", "rainevo_experience"}:
        if task_type != "all":
            tasks.extend(iter_rainevo_experience_tasks(small_bucket) or [])
    if task_type in {"all", "rainevo_knowledge"}:
        if task_type != "all":
            tasks.extend(iter_rainevo_knowledge_tasks(small_bucket) or [])
    if task_type in {"all", "finance_analysis"}:
        if task_type != "all":
            tasks.extend(iter_finance_analysis_tasks(max(1, limit - len(tasks))) or [])
    return tasks[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(description="Teacher baseline data generator")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument(
        "--task",
        choices=[
            "all",
            "27b_role_split",
            "27b_main",
            "27b_zhangjuzheng",
            "crawler_preprocess",
            "main_session_adaptation",
            "main_session_qa",
            "zhangjuzheng_wiki_compile",
            "zhangjuzheng_wiki_health",
            "finance_analysis",
            "rainevo_qa",
            "rainevo_experience",
            "rainevo_knowledge",
        ],
        default="all",
    )
    parser.add_argument("--date", default=now_stamp())
    parser.add_argument("--teacher", action="store_true", help="call DeepSeek teacher and write teacher JSONL")
    parser.add_argument("--local", action="store_true", help="call local 8B/31B routed models and write eval JSONL")
    parser.add_argument("--eval-limit", type=int, default=0, help="limit local eval rows for smoke gates")
    parser.add_argument("--eval-output-date", default="", help="optional eval output file stem; raw still uses --date")
    parser.add_argument("--dry-run", action="store_true", help="only collect task metadata")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="append missing teacher samples and skip already successful id/teacher rows",
    )
    args = parser.parse_args()

    ensure_dirs()
    raw_path = DISTILL_ROOT / "raw" / f"{args.date}.jsonl"
    teacher_path = DISTILL_ROOT / "teacher" / f"{args.date}.jsonl"
    eval_stem = args.eval_output_date or args.date
    eval_path = DISTILL_ROOT / "eval" / f"{eval_stem}.jsonl"
    tasks = load_raw_tasks(raw_path) if args.resume and raw_path.exists() else []
    if tasks:
        print(f"[OK] resume raw tasks: {len(tasks)} -> {raw_path}")
    else:
        tasks = collect_tasks(args.limit, args.task)
        raw_rows = [
            {
                "id": task_key(task),
                "task": task.task,
                "instruction": task.instruction,
                "input": task.input,
                "source_ids": task.source_ids,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            for task in tasks
        ]
        raw_count = write_jsonl(raw_path, raw_rows)
        print(f"[OK] raw tasks: {raw_count} -> {raw_path}")

    if args.dry_run or not tasks:
        return 0

    teacher_rows: list[dict[str, Any]] = []
    if args.teacher:
        planned_teacher_keys = {
            (task_key(task), teacher_model)
            for task in tasks
            for teacher_model in TEACHER_MODELS
        }
        completed_keys = load_completed_teacher_keys(teacher_path) if args.resume else set()
        completed_keys &= planned_teacher_keys
        if args.resume:
            print(f"[OK] resume teacher samples: {len(completed_keys)} completed rows detected")
        else:
            teacher_path.write_text("", encoding="utf-8")
        total_teacher_attempts = len(planned_teacher_keys) - len(completed_keys)
        completed_teacher_attempts = 0
        for row in iter_teacher_rows(tasks, TEACHER_MODELS, completed_keys=completed_keys):
            append_jsonl(teacher_path, row)
            teacher_rows.append(row)
            completed_teacher_attempts += 1
            print(
                f"[OK] teacher progress: {completed_teacher_attempts}/{total_teacher_attempts} "
                f"{row.get('teacher')} status={row.get('status')}",
                flush=True,
            )
        print(f"[OK] teacher samples: {len(teacher_rows)} -> {teacher_path}")

    if args.local:
        eval_path.write_text("", encoding="utf-8")
        eval_count = 0
        for row in iter_local_eval_rows(tasks, limit=args.eval_limit):
            append_jsonl(eval_path, row)
            eval_count += 1
            print(
                f"[OK] local eval progress: {eval_count}/{args.eval_limit or len(tasks)} "
                f"task={row.get('task')} id={row.get('id')}",
                flush=True,
            )
        print(f"[OK] local eval: {eval_count} -> {eval_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
