#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python3
"""Generate a concise cognitive profile from gbrain and procedural memory.

实现目标：
1. 从 gbrain 获取高频事实
2. 从 procedural memory 获取最近 procedures
3. 组装 prompt 给 LLM 生成自然语言画像
4. LLM 不可用时，回退到启发式摘要，确保脚本可用且 exit 0

用法：
  python3 skills/rainevo/scripts/memory_consolidation/generate_profile.py
  python3 skills/rainevo/scripts/memory_consolidation/generate_profile.py --json
"""

from __future__ import annotations

import json
import re
import sys
import warnings
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

warnings.filterwarnings(
    "ignore",
    category=DeprecationWarning,
    module=r"chromadb\.telemetry\.opentelemetry(\..*)?",
)
warnings.filterwarnings(
    "ignore",
    category=DeprecationWarning,
    message=r".*iscoroutinefunction.*deprecated.*",
)
warnings.filterwarnings(
    "ignore",
    message=r".*urllib3 v2 only supports OpenSSL.*",
)
warnings.filterwarnings(
    "ignore",
    message=r".*doesn't match a supported version.*",
)
try:
    from requests import RequestsDependencyWarning  # type: ignore

    warnings.filterwarnings("ignore", category=RequestsDependencyWarning)
except Exception:
    pass

SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parents[3]
SKILL_ROOT = WORKSPACE_ROOT / "skills" / "rainevo"
MEMORY_DIR = SKILL_ROOT / "memory"

for p in [str(SCRIPT_DIR), str(MEMORY_DIR), str(SKILL_ROOT), str(WORKSPACE_ROOT)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from query_understanding import call_llm  # type: ignore
from procedure_evolution import _current_procedures  # type: ignore
from paths import WORKSPACE_ROOT  # type: ignore

_gbrain_recall = None
_gbrain_import_error = None

def _get_gbrain_memory():
    global _gbrain_recall, _gbrain_import_error
    if _gbrain_recall is not None:
        return _gbrain_recall
    if _gbrain_import_error is not None:
        return None
    try:
        from fusion_recall import gbrain_search as _search  # type: ignore
        _gbrain_recall = _search
        return _gbrain_recall
    except Exception as exc:
        _gbrain_import_error = exc
        import logging
        logging.getLogger("generate_profile").warning(
            "gbrain recall import failed: %s", exc
        )
        return None

PROFILE_PROMPT_TEMPLATE = """基于以下记忆，生成用户的认知画像（系统提示词用）：

主要事实/偏好：
{facts}

关键实体和项目：
{entities}

最近的工作流程（如有）：
{procedures}

要求：
- 生成一段自然语言描述，包含用户身份、技术栈、工作风格、最近在处理的问题。
- 保持简洁，3-5 句话。
- 用中文输出。
- 不要编造未提供的信息。
"""


def _clean_text(text: Any) -> str:
    raw = str(text or "")
    raw = re.sub(r"<think>.*?</think>", " ", raw, flags=re.DOTALL | re.IGNORECASE)
    raw = "\n".join(line for line in raw.splitlines() if not line.strip().startswith("💭"))
    return " ".join(raw.split()).strip()


def _normalize_profile_text(text: str) -> str:
    """清洗 LLM 输出中的标题/markdown 痕迹，保留自然语言画像。"""
    cleaned = _clean_text(text)
    cleaned = re.sub(r"^#+\s*", "", cleaned)
    cleaned = re.sub(r"\*\*(.*?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"^用户认知画像[:：]?\s*", "", cleaned)
    return cleaned.strip(" -:\n\t")


def _truncate(text: str, limit: int = 160) -> str:
    text = _clean_text(text)
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _load_hotspot_source_memory_ids(limit: int = 8) -> List[str]:
    try:
        from recall_frequency_scorer import score_recall_hotspots  # type: ignore

        rows = score_recall_hotspots()
        return [str(r.get("source_memory_id") or "").strip() for r in rows[:limit] if str(r.get("source_memory_id") or "").strip()]
    except Exception:
        return []


def _fact_queries() -> List[str]:
    return [
        "用户 偏好 工作风格 简洁 直接",
        "大象无形 大音希声 Hermes QMT dxwx rainevo",
        "最近 处理 的 问题 任务 系统",
        "主公 偏好 规则 习惯",
    ]


def _load_gbrain_facts(limit: int = 8) -> List[str]:
    facts: List[str] = []
    seen: set[str] = set()

    search = _get_gbrain_memory()
    if search is None:
        return facts

    def add_items(items: Any) -> bool:
        for item in items or []:
            if not isinstance(item, dict):
                continue
            text = _truncate(item.get("memory") or item.get("text") or "")
            if text and text not in seen:
                facts.append(text)
                seen.add(text)
                if len(facts) >= limit:
                    return True
        return False

    # 1) 优先拿 recall hotspot 对应源文档
    for smid in _load_hotspot_source_memory_ids(limit=limit * 2):
        try:
            if add_items(search(smid, limit=3, command="query")):
                return facts
        except Exception:
            continue

    # 2) 再用若干定向查询补足
    for query in _fact_queries():
        try:
            if add_items(search(query, limit=4, command="query")):
                return facts
        except Exception:
            continue
    return facts


def _load_recent_entities(limit_per_type: int = 5, total_limit: int = 12) -> List[Dict[str, str]]:
    return []


def _load_recent_procedures(limit: int = 5) -> List[Dict[str, Any]]:
    procedures = _current_procedures()
    procedures.sort(key=lambda x: x.get("updated", x.get("created", "")), reverse=True)
    rows: List[Dict[str, Any]] = []
    for proc in procedures[:limit]:
        steps = proc.get("steps") or []
        step_actions: List[str] = []
        for step in steps[:4]:
            if isinstance(step, dict):
                action = _clean_text(step.get("action") or step.get("detail") or step.get("step") or "")
            else:
                action = _clean_text(step)
            if action:
                step_actions.append(action)
        rows.append(
            {
                "name": _clean_text(proc.get("name", "")),
                "trigger": _clean_text(proc.get("trigger", "")),
                "steps": step_actions,
                "updated": _clean_text(proc.get("updated", proc.get("created", ""))),
            }
        )
    return rows


def _facts_block(facts: List[str]) -> str:
    if not facts:
        return "- 暂无显著事实命中"
    return "\n".join(f"- {item}" for item in facts[:8])


def _entities_block(entities: List[Dict[str, str]]) -> str:
    if not entities:
        return "- 暂无关键实体"
    lines = []
    for item in entities[:12]:
        extra = []
        if item.get("project"):
            extra.append(f"project={item['project']}")
        if item.get("status"):
            extra.append(f"status={item['status']}")
        suffix = f"（{'，'.join(extra)}）" if extra else ""
        lines.append(f"- [{item.get('type','Unknown')}] {item.get('name','')}{suffix}")
    return "\n".join(lines)


def _procedures_block(procedures: List[Dict[str, Any]]) -> str:
    if not procedures:
        return "- 暂无近期 procedures"
    lines = []
    for proc in procedures[:5]:
        steps = "；".join(proc.get("steps") or [])
        lines.append(f"- {proc.get('name','')}｜触发：{proc.get('trigger','')}｜步骤：{steps}")
    return "\n".join(lines)


def _heuristic_profile(facts: List[str], entities: List[Dict[str, str]], procedures: List[Dict[str, Any]]) -> str:
    entity_names = [e.get("name", "") for e in entities if e.get("name")]
    counts = Counter(entity_names)
    top_names = [name for name, _ in counts.most_common(5)]

    project_names = [e.get("name", "") for e in entities if e.get("type") == "Project" and e.get("name")]
    task_names = [e.get("name", "") for e in entities if e.get("type") == "Task" and e.get("name")]
    proc_names = [p.get("name", "") for p in procedures if p.get("name")]

    style = "沟通偏好简洁直接、重视可验证结论和流程一致性"
    if any("简洁" in f or "直接" in f for f in facts):
        style = "偏好简洁直接的沟通方式，强调可执行、可验证、可收口"

    sentence1 = f"用户主要围绕 AI 助手编排、记忆系统和交易研究系统工作，{style}。"
    sentence2 = ""
    if top_names:
        sentence2 = f"高频出现的项目/实体包括：{ '、'.join(top_names[:5]) }。"
    elif project_names:
        sentence2 = f"近期关注的项目包括：{ '、'.join(project_names[:4]) }。"

    recent_focus = []
    if project_names:
        recent_focus.extend(project_names[:3])
    if task_names:
        recent_focus.extend(task_names[:3])
    recent_focus = [x for i, x in enumerate(recent_focus) if x and x not in recent_focus[:i]]
    sentence3 = f"最近在处理的问题多与 { '、'.join(recent_focus[:4]) or '记忆提炼、系统整合与任务流程优化' } 相关。"

    sentence4 = ""
    if proc_names:
        sentence4 = f"已有可复用流程集中在：{ '、'.join(proc_names[:3]) }。"

    parts = [sentence1, sentence2, sentence3, sentence4]
    return " ".join([p for p in parts if p]).strip()


def generate_profile(workspace: Path) -> str:
    """从 gbrain 和 procedural memory 生成用户认知画像。"""
    facts = _load_gbrain_facts(limit=8)
    entities = _load_recent_entities(limit_per_type=5, total_limit=12)
    procedures = _load_recent_procedures(limit=5)

    prompt = PROFILE_PROMPT_TEMPLATE.format(
        facts=_facts_block(facts),
        entities=_entities_block(entities),
        procedures=_procedures_block(procedures),
    )
    llm_resp = call_llm(prompt, system_prompt="你是一个谨慎的用户画像整理助手，只能基于提供的记忆生成简洁画像。")
    if isinstance(llm_resp, dict) and llm_resp.get("ok") and _clean_text(llm_resp.get("content")):
        text = _normalize_profile_text(str(llm_resp.get("content") or ""))
        # 兜底：限制句子数，保持简洁。
        sentences = re.split(r"(?<=[。！？])\s*", text)
        compact = "".join([s for s in sentences if s.strip()][:5]).strip()
        return compact or text

    return _heuristic_profile(facts, entities, procedures)


def _maybe_reexec_python(argv: Optional[List[str]] = None) -> Optional[int]:
    """Re-exec is retired after gbrain migration."""
    return None

def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Generate cognitive profile from rainevo memory")
    parser.add_argument("--json", action="store_true", help="emit profile plus supporting context as JSON")
    parser.add_argument(
        "--no-reexec",
        action="store_true",
        help="Disable auto re-exec to workspace venv python.",
    )
    args = parser.parse_args(argv)

    if not args.no_reexec:
        reexec_rc = _maybe_reexec_python(argv=argv)
        if reexec_rc is not None:
            return reexec_rc

    facts = _load_gbrain_facts(limit=8)
    entities = _load_recent_entities(limit_per_type=5, total_limit=12)
    procedures = _load_recent_procedures(limit=5)
    profile = generate_profile(WORKSPACE_ROOT)

    if args.json:
        print(
            json.dumps(
                {
                    "profile": profile,
                    "facts": facts,
                    "entities": entities,
                    "procedures": procedures,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(profile)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
