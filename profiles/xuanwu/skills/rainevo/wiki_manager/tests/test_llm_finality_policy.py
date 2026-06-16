from pathlib import Path

from skills.rainevo.wiki_manager.compiled_finality import scan_compiled_finality


def test_compiled_wiki_requires_llm_provenance(tmp_path):
    compiled = tmp_path / "compiled"
    compiled.mkdir()
    (compiled / "missing.md").write_text(
        """---
title: Missing
---
# Missing
""",
        encoding="utf-8",
    )

    report = scan_compiled_finality({"finance": compiled})

    assert report["ok"] is False
    assert report["blocking_count"] == 1
    assert report["findings"][0]["violations"] == [
        "missing_llm_provenance:final_compile,final_compiler_role,llm_provider,compiled_at"
    ]


def test_compiled_wiki_rejects_heuristic_final_compile(tmp_path):
    compiled = tmp_path / "compiled"
    compiled.mkdir()
    (compiled / "heuristic.md").write_text(
        """---
title: Heuristic
final_compile: heuristic
final_compiler_role: script
llm_provider: none
compiled_at: '2026-06-07T00:00:00Z'
---
# heuristic compile
""",
        encoding="utf-8",
    )

    report = scan_compiled_finality({"finance": compiled})

    assert report["ok"] is False
    assert report["blocking_count"] == 1
    violations = report["findings"][0]["violations"]
    assert "script_final_compile:heuristic" in violations
    assert "forbidden_marker:heuristic compile" in violations
