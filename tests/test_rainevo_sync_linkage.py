from __future__ import annotations

from pathlib import Path
import sys

from skills.rainevo.scripts import sync_linkage_to_wiki


ROOT = Path(__file__).resolve().parents[1]


def test_finance_raw_dir_uses_canonical_rainevo_wiki_path() -> None:
    expected = ROOT / "skills" / "rainevo" / "memory" / "MacClaw" / "finance" / "raw"

    assert sync_linkage_to_wiki.FINANCE_RAW_DIR == expected
    assert "memory/MacClaw/MacClaw" not in sync_linkage_to_wiki.FINANCE_RAW_DIR.as_posix()


def test_fallback_safe_write_creates_parent_dirs(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "daily.md"

    sync_linkage_to_wiki.safe_write_text(target, "content")

    assert target.read_text(encoding="utf-8") == "content"


def test_import_does_not_shadow_workspace_scripts_package() -> None:
    supremeformless_root = ROOT / "skills" / "SupremeFormless"

    assert str(supremeformless_root) not in sys.path
