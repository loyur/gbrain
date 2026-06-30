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

# gbrain query/search output: [score] slug -- title\nbody...
_RESULT_LINE_RE = re.compile(r"^\[([0-9.]+)\]\s+(\S+)\s+--\s+(.+)$")


class GbrainClient:
    """封装 gbrain CLI 调用。

    通过 subprocess 调用 gbrain_exec.sh 命令行工具。
    gbrain 的 query/search 输出是文本格式（非 JSON），get 输出是 YAML
    frontmatter + markdown。本类统一解析为结构化 dict。
    """

    def __init__(self, timeout: int = 30):
        self._bin = engine_bin()
        self._timeout = timeout

    # ── 公共 API ────────────────────────────────

    def query(
        self, question: str, limit: int = 10, **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """gbrain query — 混合搜索（向量+关键词）。"""
        cmd = [
            self._bin,
            "query",
            question,
            "--limit",
            str(limit),
        ]
        return self._parse_search_output(self._run(cmd))

    def search(self, keyword: str, limit: int = 10) -> List[Dict[str, Any]]:
        """gbrain search — 关键词搜索。"""
        cmd = [
            self._bin,
            "search",
            keyword,
            "--limit",
            str(limit),
        ]
        return self._parse_search_output(self._run(cmd))

    def get(self, slug: str) -> Optional[Dict[str, Any]]:
        """gbrain get — 读取完整页面（YAML frontmatter + markdown body）。"""
        cmd = [self._bin, "get", slug]
        text = self._run(cmd)
        if not text:
            return None
        return self._parse_get_output(text)

    def get_page_facts(self, slug: str) -> List[Dict[str, Any]]:
        """从 gbrain get 输出中提取页面关键信息作为「事实」。

        读取完整页面后，将 frontmatter（标题/类型/标签）和 body 内容
        合并为一条事实条目，供 SAG 的 stage1/stage2 消费。
        """
        page = self.get(slug)
        if not page:
            return []
        return [
            {
                "slug": page.get("slug") or slug,
                "title": page.get("title") or slug,
                "type": page.get("type", ""),
                "domain": page.get("domain", ""),
                "tags": page.get("tags", []),
                "content": page.get("content", ""),
                "kind": "page_summary",
            }
        ]

    # ── 内部方法 ─────────────────────────────────

    def _run(self, cmd: List[str]) -> str:
        """执行 gbrain 命令，返回原始 stdout。"""
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(WORKSPACE_ROOT),
                capture_output=True,
                text=True,
                timeout=self._timeout,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            LOGGER.warning(
                "gbrain command failed: %s | %s", " ".join(cmd), exc
            )
            return ""

        if proc.returncode != 0:
            LOGGER.warning(
                "gbrain exited %d: %s | stderr: %s",
                proc.returncode,
                " ".join(cmd),
                proc.stderr[:500],
            )
            return ""

        return proc.stdout.strip()

    @staticmethod
    def _parse_search_output(text: str) -> List[Dict[str, Any]]:
        """解析 gbrain query/search 文本输出。

        格式：
            [0.8960] slug/path -- Title line
            Body line 1
            Body line 2

            [0.8840] slug2/path2 -- Title 2
            ...
        """
        if not text:
            return []

        results: List[Dict[str, Any]] = []
        current: Optional[Dict[str, Any]] = None

        for line in text.splitlines():
            stripped = line.strip()
            m = _RESULT_LINE_RE.match(stripped)
            if m:
                if current:
                    results.append(current)
                current = {
                    "score": float(m.group(1)),
                    "slug": m.group(2).strip(),
                    "title": m.group(3).strip(),
                    "excerpt": "",
                }
            elif current and stripped:
                if current["excerpt"]:
                    current["excerpt"] += "\n" + stripped
                else:
                    current["excerpt"] = stripped

        if current:
            results.append(current)

        return results

    @staticmethod
    def _parse_get_output(text: str) -> Dict[str, Any]:
        """解析 gbrain get 输出（YAML frontmatter + markdown body）。

        格式：
            ---
            type: stock_wiki
            title: xxx
            tags: [a, b]
            ---
            body...
        """
        result: Dict[str, Any] = {
            "title": "",
            "type": "",
            "domain": "",
            "tags": [],
            "content": "",
            "slug": "",
        }

        # Split on ---
        parts = text.split("---", 2)
        if len(parts) < 3:
            result["content"] = text.strip()
            return result

        # Parse YAML frontmatter (simple line-by-line parser, no yaml dep)
        body = parts[2].strip()
        frontmatter_text = parts[1].strip()
        current_key: Optional[str] = None
        current_list: List[str] = []

        for line in frontmatter_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue

            # List item continuation
            list_match = re.match(r"^\s*-\s+(.+)$", stripped)
            if list_match and current_key:
                current_list.append(list_match.group(1).strip())
                continue

            # Save previous list
            if current_key is not None and current_list:
                result[current_key] = current_list
                current_list = []
                current_key = None

            # Key: value
            kv_match = re.match(r"^([\w_]+):\s*(.*)", stripped)
            if kv_match:
                current_key = kv_match.group(1)
                raw_val = kv_match.group(2).strip().strip("'\"")
                if raw_val:
                    result[current_key] = raw_val
                else:
                    # List follows on next lines
                    result[current_key] = []

        if current_key is not None and current_list:
            result[current_key] = current_list

        result["content"] = body
        return result
