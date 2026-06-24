from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from skills.rainevo.scripts import lifecycle_governance


def write_page(path: Path, text: str, *, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime, mtime))


def test_lifecycle_report_flags_old_raw_without_derived_relation(tmp_path) -> None:
    wiki_root = tmp_path / "macwiki"
    current = datetime(2026, 6, 4, tzinfo=timezone.utc)
    old_mtime = current.timestamp() - 120 * 86400
    raw_path = wiki_root.parent / "macraw" / "ai" / "raw" / "ai_raw" / "old.md"
    write_page(
        raw_path,
        """---
title: Old Raw
domain: ai
category: ai_raw
---
# Old Raw
""",
        mtime=old_mtime,
    )

    report = lifecycle_governance.build_lifecycle_report(
        manifest_path=tmp_path / "missing.json",
        wiki_root=wiki_root,
        domains=["ai"],
        raw_stale_days=90,
        current_time=current,
    )

    assert report["stats"]["actions_total"] == 1
    assert report["actions"][0]["action"] == "review_raw_archive_candidate"


def test_lifecycle_report_does_not_flag_old_raw_used_by_compiled_page(tmp_path) -> None:
    wiki_root = tmp_path / "macwiki"
    current = datetime(2026, 6, 4, tzinfo=timezone.utc)
    old_mtime = current.timestamp() - 120 * 86400
    raw_path = wiki_root.parent / "macraw" / "ai" / "raw" / "ai_raw" / "source.md"
    compiled_path = wiki_root / "ai" / "ai_raw" / "source.md"
    write_page(
        raw_path,
        """---
title: Source
domain: ai
category: ai_raw
---
# Source
""",
        mtime=old_mtime,
    )
    write_page(
        compiled_path,
        """---
title: Source Compiled
domain: ai
category: ai_raw
sources:
  - ai/raw/ai_raw/source.md
---
# Source Compiled
""",
        mtime=current.timestamp(),
    )

    report = lifecycle_governance.build_lifecycle_report(
        manifest_path=tmp_path / "missing.json",
        wiki_root=wiki_root,
        domains=["ai"],
        raw_stale_days=90,
        current_time=current,
    )

    assert report["stats"]["actions_total"] == 0
    assert report["stats"]["stages"]["raw_active"] == 1


def test_lifecycle_report_reads_compiled_state_from_wiki_parent(tmp_path) -> None:
    wiki_root = tmp_path / "memory" / "macwiki"
    current = datetime(2026, 6, 4, tzinfo=timezone.utc)
    old_mtime = current.timestamp() - 120 * 86400
    raw_path = wiki_root.parent / "macraw" / "ai" / "raw" / "ai_raw" / "stale.md"
    write_page(
        raw_path,
        """---
title: Stale Raw
domain: ai
category: ai_raw
---
# Stale Raw
""",
        mtime=old_mtime,
    )
    state_path = wiki_root.parent / ".state" / "compiled_state_ai.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"sources": {"ai/raw/ai_raw/stale.md": {"stale": True}}}),
        encoding="utf-8",
    )

    report = lifecycle_governance.build_lifecycle_report(
        manifest_path=tmp_path / "missing.json",
        wiki_root=wiki_root,
        domains=["ai"],
        raw_stale_days=90,
        current_time=current,
    )

    assert report["actions"][0]["priority"] == "P2"
    assert report["actions"][0]["action"] == "review_stale_raw"


def test_lifecycle_report_uses_existing_manifest_and_missing_paths(tmp_path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "documents": [
                    {
                        "path": str(tmp_path / "missing.md"),
                        "domain": "ai",
                        "layer": "compiled",
                        "title": "Missing",
                    }
                ],
                "entities": [],
                "relations": [],
            }
        ),
        encoding="utf-8",
    )

    report = lifecycle_governance.build_lifecycle_report(
        manifest_path=manifest_path,
        wiki_root=tmp_path / "macwiki",
        domains=["ai"],
    )

    assert report["actions"][0]["priority"] == "P1"
    assert report["actions"][0]["action"] == "remove_manifest_reference"
