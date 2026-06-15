from __future__ import annotations

from pathlib import Path

from scripts import profile_preflight


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_profile_preflight_accepts_root_provider(tmp_path: Path) -> None:
    write(tmp_path / "config.yaml", "providers:\n  zai: {}\n")
    write(
        tmp_path / "profiles" / "qinglong" / "config.yaml",
        "model:\n  default: glm-5.2\n  provider: zai\n",
    )

    report = profile_preflight.build_report(tmp_path)

    assert report["ok"] is True
    assert report["profile_count"] == 1
    assert report["issue_count"] == 0


def test_profile_preflight_rejects_unknown_provider_without_base_url(tmp_path: Path) -> None:
    write(tmp_path / "config.yaml", "providers:\n  zai: {}\n")
    write(
        tmp_path / "profiles" / "bad" / "config.yaml",
        "model:\n  default: model-x\n  provider: missing\n",
    )

    report = profile_preflight.build_report(tmp_path)

    assert report["ok"] is False
    assert report["profiles"][0]["issues"][0]["field"] == "model.provider"
