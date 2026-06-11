from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import autoskill_cli


def write_skill(root: Path, slug: str, *, name: str, description: str, triggers: list[str]) -> Path:
    skill_dir = root / slug
    skill_dir.mkdir(parents=True)
    skill_md = skill_dir / "SKILL.md"
    trigger_lines = "\n".join(f'  - "{trigger}"' for trigger in triggers)
    skill_md.write_text(
        f"""---
name: {name}
version: 1.0.0
description: |
  {description}
triggers:
{trigger_lines}
tools:
  - exec
mutating: false
---

# {name}
""",
        encoding="utf-8",
    )
    return skill_md


def passing_receipt(path: Path, *, candidate_dir: Path, slug: str, skill_md: Path) -> Path:
    receipt = path / "verify.json"
    receipt.write_text(
        json.dumps(
            {
                "status": "pass",
                "slug": slug,
                "candidate_dir": autoskill_cli._rel(candidate_dir),
                "workspace": str(autoskill_cli.WORKSPACE),
                "command_version": 1,
                "skill_md_sha256": autoskill_cli.file_sha256(skill_md),
                "no_risk_level": True,
                "commands": [
                    {
                        "name": "codex_review_gate",
                        "command": ["scripts/codex_review_gate.sh"],
                        "status": "pass",
                        "returncode": 0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return receipt


def test_validate_slug_rejects_non_kebab_case() -> None:
    assert autoskill_cli.validate_slug("valid-skill-1") == "valid-skill-1"

    with pytest.raises(ValueError):
        autoskill_cli.validate_slug("Invalid_Skill")


def test_check_duplicates_prefers_extending_existing_skill(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    write_skill(
        skills_dir,
        "article-research",
        name="article-research",
        description="Research articles and produce source-grounded summaries.",
        triggers=["research this article", "summarize article"],
    )

    result = autoskill_cli.check_duplicates(
        slug="new-article-research",
        name="article-research",
        description="Research articles and summarize them.",
        triggers=["research this article"],
        skills_dir=skills_dir,
    )

    assert result["decision"] == "extend_existing"
    assert result["matches"][0]["slug"] == "article-research"
    assert "trigger_exact" in result["matches"][0]["reasons"]


def test_check_duplicates_allows_create_new_when_no_overlap(tmp_path: Path) -> None:
    skills_dir = tmp_path / "skills"
    write_skill(
        skills_dir,
        "wiki-compile",
        name="wiki-compile",
        description="Compile wiki pages.",
        triggers=["compile wiki"],
    )

    result = autoskill_cli.check_duplicates(
        slug="spreadsheet-normalizer",
        name="spreadsheet-normalizer",
        description="Normalize spreadsheet columns for imports.",
        triggers=["normalize spreadsheet import"],
        skills_dir=skills_dir,
    )

    assert result == {"decision": "create_new", "matches": []}


def test_create_candidate_writes_inactive_tmp_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", tmp_path / "skills")
    monkeypatch.setattr(autoskill_cli, "CANDIDATES_DIR", tmp_path / "tmp" / "autoskill" / "candidates")
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports")

    result = autoskill_cli.create_candidate(
        SimpleNamespace(
            slug="sample-skill",
            name="sample-skill",
            description="Create a sample skill.",
            trigger=["sample skill"],
            tool=["exec"],
            mutating=False,
            overwrite=False,
            skills_dir=None,
        )
    )

    assert result["status"] == "created"
    assert result["candidate_dir"] == "tmp/autoskill/candidates/sample-skill"
    assert (tmp_path / "tmp" / "autoskill" / "candidates" / "sample-skill" / "SKILL.md").exists()
    assert not (tmp_path / "skills" / "sample-skill" / "SKILL.md").exists()


def test_observe_writes_observation_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports" / "autoskill")

    result = autoskill_cli.observe(
        SimpleNamespace(
            domain="rainevo",
            slug="wiki-flow",
            summary="Repeated wiki maintenance flow.",
            evidence=["skills/rainevo/scripts/wiki_maintenance.py"],
            verification=["python3 scripts/check_hermes_layout.py --strict"],
            status="observed",
        )
    )

    path = tmp_path / result["observation_path"]
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert result["domain"] == "rainevo"
    assert result["slug"] == "wiki-flow"
    assert payload["status"] == "observed"
    assert payload["evidence"] == ["skills/rainevo/scripts/wiki_maintenance.py"]


def test_propose_from_observation_generates_inactive_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", tmp_path / "skills")
    monkeypatch.setattr(autoskill_cli, "CANDIDATES_DIR", tmp_path / "tmp" / "autoskill" / "candidates")
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports" / "autoskill")
    observation = autoskill_cli.observe(
        SimpleNamespace(
            domain="supremeformless",
            slug="sim-review",
            summary="Summarize simulated trading review outcomes.",
            evidence=["reports/sim-review.md"],
            verification=["python3 -m pytest tests/test_sim_review.py"],
            status="observed",
        )
    )

    result = autoskill_cli.propose(
        SimpleNamespace(
            observation=observation["observation_path"],
            slug=None,
            domain=None,
            name=None,
            description=None,
            trigger=None,
            tool=["exec"],
            mutating=False,
            overwrite=False,
            skills_dir=None,
        )
    )

    assert result["status"] == "proposed"
    assert result["candidate_dir"] == "tmp/autoskill/candidates/sim-review"
    assert (tmp_path / "tmp" / "autoskill" / "candidates" / "sim-review" / "SKILL.md").exists()
    assert not (tmp_path / "skills" / "sim-review" / "SKILL.md").exists()


def test_rendered_candidate_has_no_risk_level() -> None:
    text = autoskill_cli.render_skill_md(
        slug="sample-skill",
        name="Sample Skill",
        description="Sample description.",
        triggers=["sample trigger"],
        tools=["exec"],
        mutating=False,
    )

    assert "risk_level" not in autoskill_cli.parse_frontmatter(text)
    assert "risk_level:" not in text


def test_run_autoskill_binds_verify_register_and_final_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports" / "autoskill")
    calls: list[tuple[str, str]] = []

    def fake_propose(args: SimpleNamespace) -> dict[str, object]:
        calls.append(("propose", args.observation))
        return {"candidate_dir": "tmp/autoskill/candidates/sample-skill", "slug": "sample-skill"}

    def fake_verify(args: SimpleNamespace) -> dict[str, object]:
        calls.append(("verify", args.candidate))
        return {"status": "pass", "receipt": "reports/autoskill/verify.json"}

    def fake_register(args: SimpleNamespace) -> dict[str, object]:
        calls.append(("register", args.receipt))
        return {
            "status": "registered",
            "slug": "sample-skill",
            "candidate_dir": args.candidate,
            "skill_path": "skills/sample-skill/SKILL.md",
            "receipt": "reports/autoskill/register.json",
        }

    def fake_final(slug: str, skill_path: str, *, dry_run: bool = False) -> dict[str, object]:
        calls.append(("final", f"{slug}:{skill_path}"))
        return {"status": "pass", "receipt": "reports/autoskill/final.json"}

    monkeypatch.setattr(autoskill_cli, "propose", fake_propose)
    monkeypatch.setattr(autoskill_cli, "verify_candidate", fake_verify)
    monkeypatch.setattr(autoskill_cli, "register_candidate", fake_register)
    monkeypatch.setattr(autoskill_cli, "verify_registered_skill", fake_final)

    result = autoskill_cli.run_autoskill(
        SimpleNamespace(
            observation="reports/autoskill/observations/obs.json",
            candidate=None,
            slug=None,
            domain=None,
            name=None,
            description=None,
            trigger=None,
            tool=None,
            mutating=False,
            overwrite_candidate=False,
            overwrite=False,
            skills_dir=None,
        )
    )

    assert result["status"] == "registered"
    assert result["verify_receipt"] == "reports/autoskill/verify.json"
    assert result["register_receipt"] == "reports/autoskill/register.json"
    assert result["final_verify_receipt"] == "reports/autoskill/final.json"
    assert calls == [
        ("propose", "reports/autoskill/observations/obs.json"),
        ("verify", "tmp/autoskill/candidates/sample-skill"),
        ("register", "reports/autoskill/verify.json"),
        ("final", "sample-skill:skills/sample-skill/SKILL.md"),
    ]


def test_register_candidate_copies_to_direct_skills_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    candidate_root = tmp_path / "tmp" / "autoskill" / "candidates"
    candidate_dir = candidate_root / "sample-skill"
    skill_md = write_skill(candidate_root, "sample-skill", name="sample-skill", description="Sample.", triggers=["sample"])
    skills_dir = tmp_path / "skills"
    reports_dir = tmp_path / "reports"

    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", skills_dir)
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", reports_dir)
    receipt = passing_receipt(tmp_path, candidate_dir=candidate_dir, slug="sample-skill", skill_md=skill_md)

    result = autoskill_cli.register_candidate(
        SimpleNamespace(
            candidate=str(candidate_dir),
            receipt=str(receipt),
            slug=None,
            overwrite=False,
        )
    )

    assert result["status"] == "registered"
    assert (skills_dir / "sample-skill" / "SKILL.md").exists()
    assert result["skill_path"] == "skills/sample-skill/SKILL.md"


def test_register_candidate_rejects_risk_level_frontmatter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    candidate_dir = tmp_path / "candidate"
    candidate_dir.mkdir()
    (candidate_dir / "SKILL.md").write_text(
        """---
name: bad-skill
description: Bad.
triggers:
  - "bad"
risk_level: low
tools:
  - exec
mutating: false
---
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    receipt = passing_receipt(tmp_path, candidate_dir=candidate_dir, slug="bad-skill", skill_md=candidate_dir / "SKILL.md")

    with pytest.raises(ValueError, match="risk_level"):
        autoskill_cli.register_candidate(
            SimpleNamespace(candidate=str(candidate_dir), receipt=str(receipt), slug="bad-skill", overwrite=False)
        )


def test_register_candidate_rejects_receipt_for_different_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate_root = tmp_path / "tmp" / "autoskill" / "candidates"
    skill_md = write_skill(candidate_root, "sample-skill", name="sample-skill", description="Sample.", triggers=["sample"])
    other_dir = candidate_root / "other-skill"
    other_dir.mkdir()
    other_skill = other_dir / "SKILL.md"
    other_skill.write_text(skill_md.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", tmp_path / "skills")
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports")
    receipt = passing_receipt(tmp_path, candidate_dir=other_dir, slug="other-skill", skill_md=other_skill)

    with pytest.raises(ValueError, match="passing verify receipt"):
        autoskill_cli.register_candidate(
            SimpleNamespace(
                candidate=str(candidate_root / "sample-skill"),
                receipt=str(receipt),
                slug=None,
                overwrite=False,
            )
        )


def test_register_candidate_rejects_tampered_candidate_after_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate_root = tmp_path / "tmp" / "autoskill" / "candidates"
    skill_md = write_skill(candidate_root, "sample-skill", name="sample-skill", description="Sample.", triggers=["sample"])
    candidate_dir = candidate_root / "sample-skill"
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", tmp_path / "skills")
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports")
    receipt = passing_receipt(tmp_path, candidate_dir=candidate_dir, slug="sample-skill", skill_md=skill_md)
    skill_md.write_text(skill_md.read_text(encoding="utf-8") + "\nTampered after verify.\n", encoding="utf-8")

    with pytest.raises(ValueError, match="passing verify receipt"):
        autoskill_cli.register_candidate(
            SimpleNamespace(candidate=str(candidate_dir), receipt=str(receipt), slug=None, overwrite=False)
        )


def test_verify_dry_run_builds_expected_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    candidate_root = tmp_path / "tmp" / "autoskill" / "candidates"
    write_skill(candidate_root, "sample-skill", name="sample-skill", description="Sample.", triggers=["sample"])
    reports_dir = tmp_path / "reports"
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", reports_dir)

    result = autoskill_cli.verify_candidate(
        SimpleNamespace(candidate=str(candidate_root / "sample-skill"), dry_run=True, skip_review_gate=False)
    )

    assert result["status"] == "dry_run"
    commands = {item["name"]: item["command"] for item in result["commands"]}
    assert commands["skill_lint"][:3] == ["python3", "scripts/skill_lint.py", "check"]
    assert commands["layout_check"] == ["python3", "scripts/check_hermes_layout.py", "--strict"]
    assert commands["codex_review_gate"] == ["scripts/codex_review_gate.sh"]
    assert Path(tmp_path / result["receipt"]).exists()


def test_maintain_reports_duplicate_triggers_and_candidates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    skills_dir = tmp_path / "skills"
    write_skill(skills_dir, "first", name="first", description="First.", triggers=["same trigger"])
    write_skill(skills_dir, "second", name="second", description="Second.", triggers=["same trigger"])
    candidate_dir = tmp_path / "tmp" / "autoskill" / "candidates" / "third"
    candidate_dir.mkdir(parents=True)
    (candidate_dir / "SKILL.md").write_text("placeholder", encoding="utf-8")
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", skills_dir)
    monkeypatch.setattr(autoskill_cli, "CANDIDATES_DIR", tmp_path / "tmp" / "autoskill" / "candidates")
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports")

    result = autoskill_cli.maintain(SimpleNamespace())

    assert result["status"] == "ok"
    assert result["duplicate_triggers"] == {"same trigger": ["first", "second"]}
    assert result["candidate_count"] == 1


def test_maintain_filters_rainevo_and_supremeformless_domains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_dir = tmp_path / "skills"
    write_skill(skills_dir / "rainevo", "core", name="rainevo-core", description="Rainevo core.", triggers=["same"])
    write_skill(skills_dir / "rainevo" / "wiki_manager", "nested", name="wiki", description="Wiki.", triggers=["same"])
    write_skill(
        skills_dir / "SupremeFormless",
        "analysis",
        name="sf-analysis",
        description="SupremeFormless analysis.",
        triggers=["analysis"],
    )
    candidate_dir = tmp_path / "tmp" / "autoskill" / "candidates" / "rainevo-extra"
    write_skill(
        tmp_path / "tmp" / "autoskill" / "candidates",
        "rainevo-extra",
        name="rainevo-extra",
        description="Extra.",
        triggers=["extra"],
    )
    (candidate_dir / "skill.meta.json").write_text(json.dumps({"domain": "rainevo"}), encoding="utf-8")
    monkeypatch.setattr(autoskill_cli, "WORKSPACE", tmp_path)
    monkeypatch.setattr(autoskill_cli, "SKILLS_DIR", skills_dir)
    monkeypatch.setattr(autoskill_cli, "CANDIDATES_DIR", tmp_path / "tmp" / "autoskill" / "candidates")
    monkeypatch.setattr(autoskill_cli, "REPORTS_DIR", tmp_path / "reports" / "autoskill")
    autoskill_cli.observe(
        SimpleNamespace(
            domain="rainevo",
            slug="rainevo-extra",
            summary="Extra Rainevo flow.",
            evidence=[],
            verification=[],
            status="observed",
        )
    )

    rainevo = autoskill_cli.maintain(SimpleNamespace(domain="rainevo"))
    supremeformless = autoskill_cli.maintain(SimpleNamespace(domain="supremeformless"))

    assert rainevo["domain"] == "rainevo"
    assert rainevo["active_skills"] == 2
    assert rainevo["candidate_count"] == 1
    assert rainevo["observations_count"] == 1
    assert rainevo["duplicate_triggers"] == {"same": ["core", "nested"]}
    assert supremeformless["domain"] == "supremeformless"
    assert supremeformless["active_skills"] == 1
    assert supremeformless["candidate_count"] == 0
    assert supremeformless["observations_count"] == 0
