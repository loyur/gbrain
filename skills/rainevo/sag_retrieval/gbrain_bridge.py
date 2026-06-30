from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from skills.rainevo.scripts.engine import engine_bin

LOGGER = logging.getLogger(__name__)

WORKSPACE_ROOT = Path(__file__).resolve().parents[4]


class GbrainClient:
    """封装 gbrain CLI 调用，模拟 MCP 接口语义。

    通过 subprocess 调用 gbrain 命令行工具，将输出解析为结构化数据。
    所有方法都内置异常安全性，返回空列表而非抛出异常。
    """

    def __init__(self, timeout: int = 30):
        self._bin = engine_bin()
        self._timeout = timeout
        self._workspace_root = WORKSPACE_ROOT

    def query(
        self, question: str, limit: int = 10, **kwargs
    ) -> List[Dict[str, Any]]:
        """gbrain query — 混合搜索（向量+关键词）。"""
        cmd = [
            self._bin,
            "query",
            question,
            "--limit",
            str(limit),
            "--json",
            "--no-expand",
        ]
        return self._run_and_parse(cmd)

    def search(self, keyword: str, limit: int = 10) -> List[Dict[str, Any]]:
        """gbrain search — 关键词搜索。"""
        cmd = [
            self._bin,
            "search",
            keyword,
            "--limit",
            str(limit),
            "--json",
        ]
        return self._run_and_parse(cmd)

    def get(self, slug: str) -> Optional[Dict[str, Any]]:
        """gbrain get — 读取完整页面。"""
        cmd = [self._bin, "get", slug, "--json"]
        results = self._run_and_parse(cmd)
        return results[0] if results else None

    def list_facts(
        self, entity_slug: str, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """gbrain facts list — 查询实体关联事实。"""
        cmd = [
            self._bin,
            "facts",
            "list",
            "--entity",
            entity_slug,
            "--limit",
            str(limit),
            "--json",
        ]
        return self._run_and_parse(cmd)

    def recall(self, entity_slug: str) -> Optional[Dict[str, Any]]:
        """gbrain recall — 热记忆召回。"""
        cmd = [
            self._bin,
            "recall",
            "--entity",
            entity_slug,
            "--json",
        ]
        results = self._run_and_parse(cmd)
        return results[0] if results else None

    # ── 内部方法 ─────────────────────────────────

    def _run_and_parse(self, cmd: List[str]) -> List[Dict[str, Any]]:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self._workspace_root),
                capture_output=True,
                text=True,
                timeout=self._timeout,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            LOGGER.warning(
                "gbrain command failed: %s | %s", " ".join(cmd), exc
            )
            return []

        if proc.returncode != 0:
            LOGGER.warning(
                "gbrain exited %d: %s | stderr: %s",
                proc.returncode,
                " ".join(cmd),
                proc.stderr[:500],
            )
            return []

        stdout = proc.stdout.strip()
        if not stdout:
            return []

        # Try JSON parse
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            # Fallback: plain text lines
            return [
                {"text": line.strip()}
                for line in stdout.splitlines()
                if line.strip()
            ]

        # Normalize list vs dict
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            # Many gbrain commands wrap results in a key
            for key in ("results", "hits", "data", "items", "pages"):
                val = parsed.get(key)
                if isinstance(val, list):
                    return val
            return [parsed]
        return []


def format_entity_context(
    entities: List[Any], facts: List[Any]
) -> str:
    """将实体+事实格式化为结构化上下文文本（用于 LLM 注入）。

    Args:
        entities: 实体引用列表
        facts: 事实行列表

    Returns:
        格式化的上下文文本
    """
    lines = ["## SAG Multi-Hop Retrieved Context", ""]
    for entity in entities:
        lines.append(
            f"### Entity: {entity.name} (slug={entity.slug}, "
            f"domain={entity.domain or 'unknown'})"
        )
        entity_facts = [
            f
            for f in facts
            if f.entity_slug == (entity.slug or entity.name)
        ]
        for fact in entity_facts[:10]:
            lines.append(
                f"- [{fact.kind}] {fact.fact[:300]} "
                f"(hop={fact.hop}, src={fact.source_title})"
            )
        lines.append("")
    return "\n".join(lines)


__all__ = ["GbrainClient", "format_entity_context"]
