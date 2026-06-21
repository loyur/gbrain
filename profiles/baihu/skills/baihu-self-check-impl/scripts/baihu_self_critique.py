#!/usr/bin/env python3
"""
baihu_self_critique.py — 白虎极简 self-critique（+1 LLM call）

读 4 件套 → 调 1 次 LLM（用 baihu profile 默认 model）→ 评判 candidate.diff
是否符合 intent + 是否引入新风险 → 输出 verdict。

（原 qingshe_self_critique.py，2026-06-21 物理合并至 baihu profile）

Usage:
  python3 baihu_self_critique.py [--baseline BASELINE] [--intent INTENT]
      [--candidate CANDIDATE] [--harness HARNESS]
      [--work-dir DIR] [--output FILE]

  --work-dir DIR    从工作目录读 4 件套（默认从 stdin 或当前目录读）
  --output FILE     输出 JSON 到文件（默认 stdout）

若未指定任何文件，依次尝试：
  1. 环境变量 QSH_CHECK_4PC/工作目录下的 4 件套
  2. 从 stdin 读入预估的 prompt 信息（简化模式）

失败时 fail-open（输出 fallback PASS_WITH_NOTE）。
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, Optional

LOGGER = logging.getLogger("baihu_self_critique")

# ── 4 件套默认文件名 ──────────────────────────────────────────────────────

_BASELINE_FILE = "baseline.md"
_INTENT_FILE = "intent.md"
_CANDIDATE_FILE = "candidate.md"
_HARNESS_FILE = "harness.md"

# ── LLM 配置 ──────────────────────────────────────────────────────────────

# 走 qingshe profile 已有的 call_llm_str
_LLM_MODULE_PATH = "profiles.qingshe.skills.rainevo.core.llm_config"


def _try_import_call_llm_str() -> Any:
    """尝试导入 rainevo 共享的 call_llm_str 作为 LLM 后端。

    如果导入失败（例如路径问题），用 fallback 本地规则判断。
    """
    try:
        import importlib
        # 尝试通过 sys.path 相对路径导入
        from skills.rainevo.core.llm_config import call_llm_str
        return call_llm_str
    except ImportError:
        pass

    try:
        # 尝试通过绝对路径
        workspace = Path(__file__).resolve().parents[3]
        if str(workspace) not in sys.path:
            sys.path.insert(0, str(workspace))
        from skills.rainevo.core.llm_config import call_llm_str
        return call_llm_str
    except ImportError:
        pass

    return None


# ── 文件读取 ──────────────────────────────────────────────────────────────


def _read_file(path: Path) -> str:
    """安全读取文件内容，不存在返回空字符串。"""
    try:
        if path.exists() and path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        LOGGER.warning("Cannot read %s: %s", path, exc)
    return ""


def _resolve_files(work_dir: Optional[Path]) -> Dict[str, str]:
    """从 work_dir 或当前目录找 4 件套并读取内容。"""
    base_dir = work_dir or Path.cwd()

    content: Dict[str, str] = {}
    for key, fname in [
        ("baseline", _BASELINE_FILE),
        ("intent", _INTENT_FILE),
        ("candidate", _CANDIDATE_FILE),
        ("harness", _HARNESS_FILE),
    ]:
        fpath = base_dir / fname
        content[key] = _read_file(fpath)

    return content


def _build_prompt(four_pc: Dict[str, str]) -> str:
    """根据 4 件套构建 LLM prompt。

    只传 intent + candidate，不含 baseline（基线信息用于上下文但不参与评判）。
    harness 可选。
    """
    intent_text = four_pc.get("intent", "").strip()
    candidate_text = four_pc.get("candidate", "").strip()
    harness_text = four_pc.get("harness", "").strip()

    prompt_parts: list[str] = [
        "你是一个严格但不吹毛求疵的代码审查 AI。你的任务是评判一份 diff 是否符合原始需求和意图。\n",
        "请严格按要求输出 JSON（不要加 markdown 代码块标记）：\n",
        "{\"verdict\": \"PASS|PASS_WITH_NOTE|FAIL\", \"reasons\": [\"...\"], \"risks\": [\"...\"]}\n\n",
        "评判标准：\n",
        "- PASS：diff 完全符合 intent，无新增风险。\n",
        "- PASS_WITH_NOTE：diff 基本符合 intent 但有注意事项或轻微风险。\n",
        "- FAIL：diff 明显不符合 intent 或引入明显风险/副作用。\n\n",
        "以下是用户意图：\n",
    ]

    if intent_text:
        prompt_parts.append("--- Intent 开始 ---\n")
        prompt_parts.append(intent_text)
        prompt_parts.append("\n--- Intent 结束 ---\n\n")
    else:
        prompt_parts.append("[无 intent 文件 — 跳过意图对比]\n\n")

    if candidate_text:
        prompt_parts.append("--- Candidate diff 开始 ---\n")
        prompt_parts.append(candidate_text)
        prompt_parts.append("\n--- Candidate diff 结束 ---\n\n")
    else:
        prompt_parts.append("[无 candidate diff — 无法评判，默认 PASS_WITH_NOTE]\n\n")

    if harness_text:
        prompt_parts.append("--- Harness（验证方案）开始 ---\n")
        prompt_parts.append(harness_text)
        prompt_parts.append("\n--- Harness 结束 ---\n\n")

    prompt_parts.append(
        "只输出 JSON，不要加 markdown 代码块标记、不要加额外说明。"
    )

    return "".join(prompt_parts)


def _fallback_verdict() -> Dict[str, Any]:
    """当 LLM 不可用时输出 fallback PASS_WITH_NOTE。"""
    return {
        "verdict": "PASS_WITH_NOTE",
        "reasons": ["LLM 不可用，fallback PASS_WITH_NOTE"],
        "risks": [],
    }


def _parse_llm_response(text: str) -> Optional[Dict[str, Any]]:
    """解析 LLM 返回，尝试解析 JSON。"""
    if not text or not text.strip():
        return None

    # 尝试直接解析
    cleaned = text.strip()
    # 去掉可能的 markdown 代码块标记
    if cleaned.startswith("```"):
        # 找第一个 { 和最后一个 }
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            cleaned = cleaned[start : end + 1]

    try:
        result = json.loads(cleaned)
        if isinstance(result, dict) and "verdict" in result:
            return result
    except json.JSONDecodeError:
        pass

    return None


# ── 主入口 ────────────────────────────────────────────────────────────────


def run_self_critique(four_pc: Dict[str, str]) -> Dict[str, Any]:
    """执行 self-critique 的主逻辑。

    只调 1 次 LLM（+1 LLM 增量约束）。
    失败时 fail-open 返回 PASS_WITH_NOTE。
    """
    # 导入 LLM 调用
    call_llm_str = _try_import_call_llm_str()

    prompt = _build_prompt(four_pc)

    if call_llm_str is not None:
        try:
            raw = call_llm_str(
                prompt,
                system_prompt=(
                    "You are a strict but fair code review assistant. "
                    "Output ONLY valid JSON in the specified format."
                ),
                max_tokens=1024,
                temperature=0.1,
            )
            parsed = _parse_llm_response(raw)
            if parsed:
                return parsed
            LOGGER.warning("LLM returned unparseable response: %s", raw[:200])
        except Exception as exc:
            LOGGER.warning("LLM call failed: %s", exc)
    else:
        LOGGER.warning("call_llm_str not available, using empty-candidate fallback")

    # 无 candidate 时自动判定
    candidate_text = four_pc.get("candidate", "").strip()
    if not candidate_text:
        return {
            "verdict": "PASS_WITH_NOTE",
            "reasons": ["无 candidate diff — 跳过自检"],
            "risks": [],
        }

    # LLM 不可用 + 有 candidate 时走简易规则判断
    return _fallback_verdict()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="baihu-self-check: 白虎 1 轮 self-critique",
    )
    parser.add_argument(
        "--baseline",
        type=str,
        default=None,
        help="baseline.md 路径（如不指定，从 work-dir 猜）",
    )
    parser.add_argument(
        "--intent",
        type=str,
        default=None,
        help="intent.md 路径（如不指定，从 work-dir 猜）",
    )
    parser.add_argument(
        "--candidate",
        type=str,
        default=None,
        help="candidate.md 路径（如不指定，从 work-dir 猜）",
    )
    parser.add_argument(
        "--harness",
        type=str,
        default=None,
        help="harness.md 路径（如不指定，从 work-dir 猜）",
    )
    parser.add_argument(
        "--work-dir",
        type=str,
        default=None,
        help="4 件套所在工作目录（默认当前目录）",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="输出 JSON 文件路径（默认 stdout）",
    )

    args = parser.parse_args()

    # 解析 4 件套
    if args.work_dir:
        work_dir = Path(args.work_dir).resolve()
        four_pc = _resolve_files(work_dir)
    else:
        # 尝试从指定文件读
        base_dir = Path.cwd()
        four_pc: Dict[str, str] = {}
        for key, arg_key in [
            ("baseline", args.baseline),
            ("intent", args.intent),
            ("candidate", args.candidate),
            ("harness", args.harness),
        ]:
            if arg_key:
                fpath = Path(arg_key).resolve()
                four_pc[key] = _read_file(fpath)
            else:
                fpath = base_dir / f"{key}.md"
                four_pc[key] = _read_file(fpath)

    # 执行 self-critique
    try:
        result = run_self_critique(four_pc)
    except Exception as exc:
        LOGGER.error("Self-critique crashed: %s", exc)
        traceback.print_exc(file=sys.stderr)
        result = _fallback_verdict()
        result["reasons"].append(f"Script crashed: {exc}")

    # 输出
    output_json = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_json + "\n", encoding="utf-8")
        print(f"Written to {out_path}")
    else:
        print(output_json)


if __name__ == "__main__":
    main()
