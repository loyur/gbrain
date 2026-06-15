from __future__ import annotations

from pathlib import Path

from .base_collector import WORKSPACE_ROOT

SOURCE_GLOBS = [
    "memory/**/*.md",
    "skills/**/*.md",
]


class AIWikiCollector:
    raw_root = WORKSPACE_ROOT / "skills/rainevo/memory/MacClaw/ai/raw"

    def output_path_for(self, source_id: str) -> Path:
        category = "工具链"
        if source_id.startswith("sectors:"):
            category = "AI产业"
        elif source_id.startswith("papers:"):
            category = "论文研究"
        return self.raw_root / category / f"{source_id.replace(':', '-')}.md"
