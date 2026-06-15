from __future__ import annotations

from pathlib import Path

from skills.rainevo.wiki_manager import wiki_consistency_check as check


def write_page(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_canonical_stock_pages_pass_when_provenance_raw_exists(tmp_path: Path) -> None:
    raw = tmp_path / "raw" / "stock" / "000001.md"
    compiled = tmp_path / "compiled" / "000001.md"
    write_page(raw, "---\ntitle: raw\n---\n# raw\n")
    write_page(
        compiled,
        f"---\npage_kind: canonical_stock\nprovenance:\n  raw_files:\n    - {raw}\n---\n# stock\n",
    )

    result = check.CheckResult(domains=["finance"])
    check.check_canonical_stock_pages(
        result,
        check.DomainContext(
            config=None,  # type: ignore[arg-type]
            raw_files=[raw],
            compiled_files=[compiled],
        ),
    )

    assert result.errors == 0
    assert result.checks == [check.CheckItem("canonical_stock_raw_files", "pass")]


def test_canonical_stock_pages_fail_when_provenance_raw_is_missing(tmp_path: Path) -> None:
    compiled = tmp_path / "compiled" / "000001.md"
    missing = tmp_path / "raw" / "missing.md"
    write_page(
        compiled,
        f"---\npage_kind: canonical_stock\nprovenance:\n  raw_files:\n    - {missing}\n---\n# stock\n",
    )

    result = check.CheckResult(domains=["finance"])
    check.check_canonical_stock_pages(
        result,
        check.DomainContext(
            config=None,  # type: ignore[arg-type]
            raw_files=[],
            compiled_files=[compiled],
        ),
    )

    assert result.errors == 0
    assert result.warnings == 1
    assert result.checks[0].status == "warn"
    assert str(missing) in result.checks[0].message


def test_canonical_stock_pages_uses_raw_file_fallback_when_raw_files_is_summary(tmp_path: Path) -> None:
    raw = tmp_path / "raw" / "stock" / "000001.md"
    compiled = tmp_path / "compiled" / "000001.md"
    write_page(raw, "---\ntitle: raw\n---\n# raw\n")
    write_page(
        compiled,
        f"---\npage_kind: canonical_stock\nprovenance:\n  raw_files: 5 files, 35213 chars\n  raw_file: {raw}\n---\n# stock\n",
    )

    result = check.CheckResult(domains=["finance"])
    check.check_canonical_stock_pages(
        result,
        check.DomainContext(
            config=None,  # type: ignore[arg-type]
            raw_files=[raw],
            compiled_files=[compiled],
        ),
    )

    assert result.errors == 0
    assert result.warnings == 0
    assert result.checks == [check.CheckItem("canonical_stock_raw_files", "pass")]
