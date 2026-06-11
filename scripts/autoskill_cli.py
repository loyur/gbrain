#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


WORKSPACE = Path(__file__).resolve().parents[1]
SKILLS_DIR = WORKSPACE / "skills"
CANDIDATES_DIR = WORKSPACE / "tmp" / "autoskill" / "candidates"
REPORTS_DIR = WORKSPACE / "reports" / "autoskill"
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
DOMAIN_CHOICES = ("all", "rainevo", "supremeformless")


@dataclass(frozen=True)
class CommandResult:
    name: str
    command: list[str]
    status: str
    returncode: int | None = None
    stdout_tail: str = ""
    stderr_tail: str = ""


def validate_slug(slug: str) -> str:
    if not SLUG_RE.fullmatch(slug):
        raise ValueError(
            "slug must be lowercase kebab-case, 1-64 chars, with only a-z, 0-9, and hyphen"
        )
    if slug.startswith(".") or slug.startswith("_"):
        raise ValueError("slug must not start with '.' or '_'")
    return slug


def now_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def observations_dir() -> Path:
    return REPORTS_DIR / "observations"


def normalize_domain(domain: str) -> str:
    normalized = domain.strip().lower()
    if normalized == "supremeformless":
        return "supremeformless"
    if normalized not in DOMAIN_CHOICES:
        raise ValueError("domain must be one of: all, rainevo, supremeformless")
    return normalized


def parse_frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    raw = text[4:end]
    data: dict[str, Any] = {}
    current_key: str | None = None
    lines = raw.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith("  - ") and current_key:
            data.setdefault(current_key, [])
            if isinstance(data[current_key], list):
                data[current_key].append(line[4:].strip().strip('"').strip("'"))
            index += 1
            continue
        if ":" not in line:
            index += 1
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        current_key = key
        if value in ("|", ">"):
            block: list[str] = []
            index += 1
            while index < len(lines):
                next_line = lines[index]
                if next_line and not next_line.startswith((" ", "\t")):
                    index -= 1
                    break
                block.append(next_line.strip())
                index += 1
            data[key] = "\n".join(item for item in block if item).strip()
        elif value == "":
            data[key] = []
        elif value.lower() in ("true", "false"):
            data[key] = value.lower() == "true"
        else:
            data[key] = value.strip('"').strip("'")
        index += 1
    return data


def frontmatter_has_risk_level(skill_md: Path) -> bool:
    return "risk_level" in parse_frontmatter(skill_md.read_text(encoding="utf-8"))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract_skill_record(skill_md: Path) -> dict[str, Any]:
    text = skill_md.read_text(encoding="utf-8")
    fm = parse_frontmatter(text)
    return {
        "path": str(skill_md),
        "slug": skill_md.parent.name,
        "name": str(fm.get("name", "")).strip(),
        "description": str(fm.get("description", "")).strip(),
        "triggers": [str(item).strip() for item in fm.get("triggers", []) if str(item).strip()],
    }


def iter_active_skill_files(skills_dir: Path = SKILLS_DIR) -> Iterable[Path]:
    if not skills_dir.exists():
        return []
    files: list[Path] = []
    for child in sorted(skills_dir.iterdir(), key=lambda p: p.name):
        if not child.is_dir():
            continue
        if child.name.startswith(".") or child.name.startswith("_"):
            continue
        skill_md = child / "SKILL.md"
        if skill_md.exists():
            files.append(skill_md)
    return files


def iter_domain_skill_files(domain: str, skills_dir: Path = SKILLS_DIR) -> Iterable[Path]:
    normalized = normalize_domain(domain)
    if normalized == "all":
        if not skills_dir.exists():
            return []
        return sorted(skills_dir.rglob("SKILL.md"), key=lambda path: str(path))
    domain_roots = {
        "rainevo": skills_dir / "rainevo",
        "supremeformless": skills_dir / "SupremeFormless",
    }
    root = domain_roots[normalized]
    if not root.exists():
        return []
    return sorted(root.rglob("SKILL.md"), key=lambda path: str(path))


def tokenize(value: str) -> set[str]:
    return {part for part in re.split(r"[^a-z0-9]+", value.lower()) if len(part) >= 3}


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def check_duplicates(
    *,
    slug: str,
    name: str,
    description: str,
    triggers: list[str],
    skills_dir: Path = SKILLS_DIR,
) -> dict[str, Any]:
    validate_slug(slug)
    wanted_name = name.strip().lower()
    wanted_triggers = {trigger.strip().lower() for trigger in triggers if trigger.strip()}
    wanted_tokens = tokenize(" ".join([name, description, *triggers]))
    matches: list[dict[str, Any]] = []

    for skill_md in iter_active_skill_files(skills_dir):
        record = extract_skill_record(skill_md)
        reasons: list[str] = []
        score = 0.0
        if record["slug"] == slug:
            reasons.append("slug_exact")
            score = max(score, 1.0)
        if wanted_name and record["name"].lower() == wanted_name:
            reasons.append("name_exact")
            score = max(score, 1.0)
        existing_triggers = {trigger.lower() for trigger in record["triggers"]}
        trigger_hits = sorted(wanted_triggers & existing_triggers)
        if trigger_hits:
            reasons.append("trigger_exact")
            score = max(score, 0.9)
        text_score = jaccard(
            wanted_tokens,
            tokenize(" ".join([record["name"], record["description"], *record["triggers"]])),
        )
        if text_score >= 0.35:
            reasons.append("text_overlap")
            score = max(score, round(text_score, 3))
        if reasons:
            matches.append(
                {
                    "slug": record["slug"],
                    "path": _rel(record["path"]),
                    "score": score,
                    "reasons": reasons,
                    "trigger_hits": trigger_hits,
                }
            )

    matches.sort(key=lambda item: item["score"], reverse=True)
    decision = "extend_existing" if matches and matches[0]["score"] >= 0.35 else "create_new"
    return {"decision": decision, "matches": matches}


def render_skill_md(
    *,
    slug: str,
    name: str,
    description: str,
    triggers: list[str],
    tools: list[str],
    mutating: bool,
    domain: str | None = None,
    evidence: list[str] | None = None,
    verification: list[str] | None = None,
) -> str:
    trigger_lines = "\n".join(f'  - "{trigger}"' for trigger in triggers)
    tool_lines = "\n".join(f"  - {tool}" for tool in tools)
    title = name.strip() or slug
    source_lines: list[str] = []
    if domain:
        source_lines.append(f"- Domain: `{domain}`.")
    for item in evidence or []:
        source_lines.append(f"- Evidence: {item}")
    for item in verification or []:
        source_lines.append(f"- Verification: `{item}`")
    source_section = ""
    if source_lines:
        source_section = "\n## Source Observation\n\n" + "\n".join(source_lines) + "\n"
    return f"""---
name: {slug}
version: 0.1.0
description: |
  {description.strip()}
triggers:
{trigger_lines}
tools:
{tool_lines}
mutating: {str(mutating).lower()}
---

# {title}

## Contract

- Turn a repeatable workflow into a tested, resolvable Hermes skill.
- Keep candidates outside the active trigger index until verification passes.
- Register only direct `skills/<slug>/SKILL.md` entries after review gate success.

## Phases

1. Check existing skills by name, description, and triggers.
2. Prefer extending an existing skill when the duplicate check says `extend_existing`.
3. Use `skillify` for completeness expectations and tests.
4. Run `scripts/autoskill_cli.py verify` for lint, layout, candidate tests, and review gate.
5. Register the verified candidate with `scripts/autoskill_cli.py register`.
6. For automated runs, require the final registered `skills/{slug}/SKILL.md` to pass review gate again.
{source_section}

## Output Format

- Candidate: `tmp/autoskill/candidates/{slug}/SKILL.md`.
- Receipt: `reports/autoskill/<run-id>-<command>.json`.
- Registered skill: `skills/{slug}/SKILL.md`.

## Anti-Patterns

- Adding `risk_level` frontmatter.
- Writing candidates directly into `skills/` before verification.
- Creating a new skill when duplicate checks point to an existing one.
- Bypassing `scripts/codex_review_gate.sh` before registration.
"""


def create_candidate(args: argparse.Namespace) -> dict[str, Any]:
    slug = validate_slug(args.slug)
    triggers = args.trigger or []
    if not triggers:
        raise ValueError("at least one --trigger is required")
    tools = args.tool or ["exec", "read", "write"]
    domain = getattr(args, "domain", None)
    evidence = getattr(args, "evidence", None) or []
    verification = getattr(args, "verification", None) or []
    duplicate_result = check_duplicates(
        slug=slug,
        name=args.name or slug,
        description=args.description,
        triggers=triggers,
        skills_dir=Path(args.skills_dir) if args.skills_dir else SKILLS_DIR,
    )
    candidate_dir = candidate_path(slug)
    if candidate_dir.exists() and not args.overwrite:
        raise FileExistsError(f"candidate already exists: {_rel(candidate_dir)}")
    ensure_dir(candidate_dir)
    skill_md = candidate_dir / "SKILL.md"
    skill_md.write_text(
        render_skill_md(
            slug=slug,
            name=args.name or slug,
            description=args.description,
            triggers=triggers,
            tools=tools,
            mutating=args.mutating,
            domain=domain,
            evidence=evidence,
            verification=verification,
        ),
        encoding="utf-8",
    )
    meta = {
        "slug": slug,
        "name": args.name or slug,
        "domain": domain,
        "created_at": now_id(),
        "candidate_status": "candidate",
        "duplicate_check": duplicate_result,
        "candidate_dir": _rel(candidate_dir),
        "evidence": evidence,
        "verification": verification,
        "no_risk_level": not frontmatter_has_risk_level(skill_md),
    }
    (candidate_dir / "skill.meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    receipt = write_receipt(slug, "create", {"status": "created", **meta})
    return {"status": "created", "candidate_dir": _rel(candidate_dir), "receipt": _rel(receipt), **meta}


def candidate_path(slug_or_path: str) -> Path:
    path = Path(slug_or_path)
    if path.exists() or "/" in slug_or_path:
        return path if path.is_absolute() else WORKSPACE / path
    return CANDIDATES_DIR / validate_slug(slug_or_path)


def run_command(name: str, command: list[str], *, cwd: Path, dry_run: bool) -> CommandResult:
    if dry_run:
        return CommandResult(name=name, command=command, status="dry_run")
    proc = subprocess.run(command, cwd=str(cwd), text=True, capture_output=True)
    return CommandResult(
        name=name,
        command=command,
        status="pass" if proc.returncode == 0 else "fail",
        returncode=proc.returncode,
        stdout_tail=proc.stdout[-4000:],
        stderr_tail=proc.stderr[-4000:],
    )


def candidate_test_commands(candidate_dir: Path) -> list[list[str]]:
    tests_dir = candidate_dir / "tests"
    if not tests_dir.is_dir():
        return []
    commands: list[list[str]] = []
    py_tests = sorted(str(path.relative_to(WORKSPACE)) for path in tests_dir.rglob("test_*.py"))
    if py_tests:
        commands.append(["python3", "-m", "pytest", *py_tests])
    for script in sorted(tests_dir.glob("*.sh")):
        commands.append(["bash", str(script.relative_to(WORKSPACE))])
    return commands


def verify_candidate(args: argparse.Namespace) -> dict[str, Any]:
    candidate_dir = candidate_path(args.candidate)
    skill_md = candidate_dir / "SKILL.md"
    if not skill_md.exists():
        raise FileNotFoundError(f"missing candidate SKILL.md: {_rel(skill_md)}")
    slug = candidate_dir.name
    results: list[CommandResult] = []
    results.append(
        run_command(
            "skill_lint",
            ["python3", "scripts/skill_lint.py", "check", str(skill_md.relative_to(WORKSPACE)), "--strict"],
            cwd=WORKSPACE,
            dry_run=args.dry_run,
        )
    )
    results.append(
        run_command(
            "layout_check",
            ["python3", "scripts/check_hermes_layout.py", "--strict"],
            cwd=WORKSPACE,
            dry_run=args.dry_run,
        )
    )
    test_commands = candidate_test_commands(candidate_dir)
    if test_commands:
        for index, command in enumerate(test_commands, start=1):
            results.append(run_command(f"candidate_tests_{index}", command, cwd=WORKSPACE, dry_run=args.dry_run))
    else:
        results.append(CommandResult(name="candidate_tests", command=[], status="skipped"))
    if args.skip_review_gate:
        results.append(CommandResult(name="codex_review_gate", command=[], status="skipped"))
    else:
        results.append(
            run_command(
                "codex_review_gate",
                ["scripts/codex_review_gate.sh"],
                cwd=WORKSPACE,
                dry_run=args.dry_run,
            )
        )

    status = "pass"
    if any(item.status == "fail" for item in results):
        status = "fail"
    elif args.dry_run:
        status = "dry_run"

    payload = {
        "status": status,
        "slug": slug,
        "candidate_dir": _rel(candidate_dir),
        "workspace": str(WORKSPACE),
        "command_version": 1,
        "skill_md_sha256": file_sha256(skill_md),
        "no_risk_level": not frontmatter_has_risk_level(skill_md),
        "commands": [asdict(item) for item in results],
    }
    if not payload["no_risk_level"]:
        payload["status"] = "fail"
    receipt = write_receipt(slug, "verify", payload)
    payload["receipt"] = _rel(receipt)
    return payload


def load_receipt(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def receipt_allows_registration(
    receipt: dict[str, Any],
    *,
    candidate_dir: Path,
    slug: str,
    skill_md: Path,
) -> bool:
    if receipt.get("status") != "pass":
        return False
    if receipt.get("slug") != slug:
        return False
    if receipt.get("candidate_dir") != _rel(candidate_dir):
        return False
    if receipt.get("workspace") != str(WORKSPACE):
        return False
    if receipt.get("skill_md_sha256") != file_sha256(skill_md):
        return False
    if receipt.get("no_risk_level") is not True:
        return False
    review_entries = [item for item in receipt.get("commands", []) if item.get("name") == "codex_review_gate"]
    return bool(review_entries) and review_entries[-1].get("status") == "pass"


def register_candidate(args: argparse.Namespace) -> dict[str, Any]:
    candidate_dir = candidate_path(args.candidate)
    skill_md = candidate_dir / "SKILL.md"
    if not skill_md.exists():
        raise FileNotFoundError(f"missing candidate SKILL.md: {_rel(skill_md)}")
    slug = validate_slug(args.slug or candidate_dir.name)
    if frontmatter_has_risk_level(skill_md):
        raise ValueError("risk_level frontmatter is not allowed for autoskill candidates")
    receipt_path = Path(args.receipt)
    if not receipt_path.is_absolute():
        receipt_path = WORKSPACE / receipt_path
    receipt = load_receipt(receipt_path)
    if not receipt_allows_registration(receipt, candidate_dir=candidate_dir, slug=slug, skill_md=skill_md):
        raise ValueError("register requires a passing verify receipt with codex_review_gate status pass")

    destination = SKILLS_DIR / slug
    if destination.exists() and not args.overwrite:
        raise FileExistsError(f"registered skill already exists: {_rel(destination)}")
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(candidate_dir, destination, ignore=shutil.ignore_patterns("*.receipt.json"))
    payload = {
        "status": "registered",
        "slug": slug,
        "candidate_dir": _rel(candidate_dir),
        "skill_path": _rel(destination / "SKILL.md"),
        "source_receipt": _rel(receipt_path),
        "no_risk_level": not frontmatter_has_risk_level(destination / "SKILL.md"),
    }
    register_receipt = write_receipt(slug, "register", payload)
    payload["receipt"] = _rel(register_receipt)
    return payload


def observation_path(slug_or_path: str) -> Path:
    path = Path(slug_or_path)
    if path.exists() or "/" in slug_or_path:
        return path if path.is_absolute() else WORKSPACE / path
    matches = sorted(observations_dir().glob(f"*-{validate_slug(slug_or_path)}.json"))
    if not matches:
        raise FileNotFoundError(f"observation not found for slug: {slug_or_path}")
    return matches[-1]


def observe(args: argparse.Namespace) -> dict[str, Any]:
    domain = normalize_domain(args.domain)
    slug = validate_slug(args.slug)
    observation_id = f"{now_id()}-{slug}"
    payload = {
        "observation_id": observation_id,
        "domain": domain,
        "slug": slug,
        "summary": args.summary.strip(),
        "evidence": args.evidence or [],
        "verification": args.verification or [],
        "created_at": now_iso(),
        "status": args.status,
    }
    if not payload["summary"]:
        raise ValueError("--summary is required")
    ensure_dir(observations_dir())
    path = observations_dir() / f"{observation_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    payload["observation_path"] = _rel(path)
    return payload


def load_observation(value: str) -> dict[str, Any]:
    path = observation_path(value)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["_path"] = _rel(path)
    return payload


def derive_triggers(slug: str, summary: str, explicit: list[str] | None) -> list[str]:
    triggers = [item.strip() for item in explicit or [] if item.strip()]
    if triggers:
        return triggers
    summary_trigger = re.sub(r"\s+", " ", summary.strip())
    if summary_trigger:
        return [summary_trigger[:96]]
    return [slug.replace("-", " ")]


def propose(args: argparse.Namespace) -> dict[str, Any]:
    observation = load_observation(args.observation)
    slug = validate_slug(args.slug or observation["slug"])
    domain = normalize_domain(args.domain or observation["domain"])
    summary = args.description or observation["summary"]
    create_args = argparse.Namespace(
        slug=slug,
        name=args.name or slug,
        description=summary,
        trigger=derive_triggers(slug, summary, args.trigger),
        tool=args.tool,
        mutating=args.mutating,
        overwrite=args.overwrite,
        skills_dir=args.skills_dir,
        domain=domain,
        evidence=observation.get("evidence", []),
        verification=observation.get("verification", []),
    )
    create_result = create_candidate(create_args)
    payload = {
        "status": "proposed",
        "proposal_type": "candidate",
        "domain": domain,
        "slug": slug,
        "observation_path": observation["_path"],
        "candidate_dir": create_result["candidate_dir"],
        "create_receipt": create_result["receipt"],
        "duplicate_check": create_result["duplicate_check"],
    }
    receipt = write_receipt(slug, "propose", payload)
    payload["receipt"] = _rel(receipt)
    return payload


def verify_registered_skill(slug: str, skill_path: str | Path, *, dry_run: bool = False) -> dict[str, Any]:
    skill_md = Path(skill_path)
    if not skill_md.is_absolute():
        skill_md = WORKSPACE / skill_md
    if not skill_md.exists():
        raise FileNotFoundError(f"missing registered SKILL.md: {_rel(skill_md)}")
    results = [
        run_command(
            "final_skill_lint",
            ["python3", "scripts/skill_lint.py", "check", str(skill_md.relative_to(WORKSPACE)), "--strict"],
            cwd=WORKSPACE,
            dry_run=dry_run,
        ),
        run_command(
            "final_layout_check",
            ["python3", "scripts/check_hermes_layout.py", "--strict"],
            cwd=WORKSPACE,
            dry_run=dry_run,
        ),
        run_command(
            "final_codex_review_gate",
            ["scripts/codex_review_gate.sh"],
            cwd=WORKSPACE,
            dry_run=dry_run,
        ),
    ]
    status = "pass"
    if any(item.status == "fail" for item in results) or frontmatter_has_risk_level(skill_md):
        status = "fail"
    elif dry_run:
        status = "dry_run"
    payload = {
        "status": status,
        "slug": slug,
        "skill_path": _rel(skill_md),
        "workspace": str(WORKSPACE),
        "command_version": 1,
        "skill_md_sha256": file_sha256(skill_md),
        "no_risk_level": not frontmatter_has_risk_level(skill_md),
        "commands": [asdict(item) for item in results],
    }
    receipt = write_receipt(slug, "final-verify", payload)
    payload["receipt"] = _rel(receipt)
    return payload


def run_autoskill(args: argparse.Namespace) -> dict[str, Any]:
    if args.observation:
        propose_result = propose(
            argparse.Namespace(
                observation=args.observation,
                slug=args.slug,
                domain=args.domain,
                name=args.name,
                description=args.description,
                trigger=args.trigger,
                tool=args.tool,
                mutating=args.mutating,
                overwrite=args.overwrite_candidate,
                skills_dir=args.skills_dir,
            )
        )
        candidate = propose_result["candidate_dir"]
    elif args.candidate:
        propose_result = None
        candidate = args.candidate
    else:
        raise ValueError("run requires --observation or --candidate")

    verify_result = verify_candidate(
        argparse.Namespace(candidate=candidate, dry_run=False, skip_review_gate=False)
    )
    if verify_result["status"] != "pass":
        raise ValueError(f"candidate verify failed: {verify_result['receipt']}")

    register_result = register_candidate(
        argparse.Namespace(
            candidate=candidate,
            receipt=verify_result["receipt"],
            slug=args.slug,
            overwrite=args.overwrite,
        )
    )
    final_result = verify_registered_skill(register_result["slug"], register_result["skill_path"])
    if final_result["status"] != "pass":
        raise ValueError(f"final registered skill review gate failed: {final_result['receipt']}")

    payload = {
        "status": "registered",
        "slug": register_result["slug"],
        "candidate_dir": register_result["candidate_dir"],
        "skill_path": register_result["skill_path"],
        "propose": propose_result,
        "verify_receipt": verify_result["receipt"],
        "register_receipt": register_result["receipt"],
        "final_verify_receipt": final_result["receipt"],
        "final_gate": final_result["status"],
    }
    receipt = write_receipt(register_result["slug"], "run", payload)
    payload["receipt"] = _rel(receipt)
    return payload


def maintain(args: argparse.Namespace) -> dict[str, Any]:
    domain = normalize_domain(getattr(args, "domain", "all"))
    records = [extract_skill_record(path) for path in iter_domain_skill_files(domain, SKILLS_DIR)]
    trigger_map: dict[str, list[str]] = {}
    missing: list[dict[str, str]] = []
    for record in records:
        if not record["name"] or not record["description"] or not record["triggers"]:
            missing.append({"slug": record["slug"], "path": _rel(record["path"])})
        for trigger in record["triggers"]:
            trigger_map.setdefault(trigger.lower(), []).append(record["slug"])
    duplicate_triggers = {
        trigger: sorted(slugs)
        for trigger, slugs in sorted(trigger_map.items())
        if len(set(slugs)) > 1
    }
    candidate_count = count_candidates(domain)
    observations_count = count_observations(domain)
    payload = {
        "status": "ok",
        "domain": domain,
        "active_skills": len(records),
        "duplicate_triggers": duplicate_triggers,
        "missing_required_frontmatter": missing,
        "candidate_count": candidate_count,
        "observations_count": observations_count,
    }
    receipt = write_receipt("maintain", "maintain", payload)
    payload["receipt"] = _rel(receipt)
    return payload


def count_candidates(domain: str) -> int:
    if not CANDIDATES_DIR.exists():
        return 0
    normalized = normalize_domain(domain)
    count = 0
    for skill_md in CANDIDATES_DIR.glob("*/SKILL.md"):
        if normalized == "all":
            count += 1
            continue
        meta_path = skill_md.parent / "skill.meta.json"
        if not meta_path.exists():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if meta.get("domain") == normalized:
            count += 1
    return count


def count_observations(domain: str) -> int:
    if not observations_dir().exists():
        return 0
    normalized = normalize_domain(domain)
    count = 0
    for path in observations_dir().glob("*.json"):
        if normalized == "all":
            count += 1
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if payload.get("domain") == normalized:
            count += 1
    return count


def write_receipt(slug: str, command: str, payload: dict[str, Any]) -> Path:
    ensure_dir(REPORTS_DIR)
    safe_slug = validate_slug(slug) if command != "maintain" else "maintain"
    path = REPORTS_DIR / f"{now_id()}-{safe_slug}-{command}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _rel(path: str | Path) -> str:
    p = Path(path)
    if not p.is_absolute():
        return str(p)
    try:
        return str(p.relative_to(WORKSPACE))
    except ValueError:
        return str(p)


def print_payload(payload: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Autoskill MVP orchestration CLI")
    parser.add_argument("--json", action="store_true", help="print JSON output")
    sub = parser.add_subparsers(dest="cmd", required=True)

    create = sub.add_parser("create", help="create an inactive candidate skill")
    create.add_argument("--slug", required=True)
    create.add_argument("--name")
    create.add_argument("--description", required=True)
    create.add_argument("--trigger", action="append")
    create.add_argument("--tool", action="append")
    create.add_argument("--mutating", action="store_true")
    create.add_argument("--overwrite", action="store_true")
    create.add_argument("--skills-dir")
    create.set_defaults(func=create_candidate)

    observe_parser = sub.add_parser("observe", help="record evidence for an autoskill improvement")
    observe_parser.add_argument("--domain", required=True, choices=DOMAIN_CHOICES[1:])
    observe_parser.add_argument("--slug", required=True)
    observe_parser.add_argument("--summary", required=True)
    observe_parser.add_argument("--evidence", action="append")
    observe_parser.add_argument("--verification", action="append")
    observe_parser.add_argument("--status", default="observed")
    observe_parser.set_defaults(func=observe)

    propose_parser = sub.add_parser("propose", help="turn an observation into an inactive candidate")
    propose_parser.add_argument("--observation", required=True)
    propose_parser.add_argument("--slug")
    propose_parser.add_argument("--domain", choices=DOMAIN_CHOICES[1:])
    propose_parser.add_argument("--name")
    propose_parser.add_argument("--description")
    propose_parser.add_argument("--trigger", action="append")
    propose_parser.add_argument("--tool", action="append")
    propose_parser.add_argument("--mutating", action="store_true")
    propose_parser.add_argument("--overwrite", action="store_true")
    propose_parser.add_argument("--skills-dir")
    propose_parser.set_defaults(func=propose)

    check = sub.add_parser("check", help="check duplicate routing against active skills")
    check.add_argument("--slug", required=True)
    check.add_argument("--name", default="")
    check.add_argument("--description", default="")
    check.add_argument("--trigger", action="append", default=[])
    check.add_argument("--skills-dir")
    check.set_defaults(func=lambda args: check_duplicates(
        slug=args.slug,
        name=args.name,
        description=args.description,
        triggers=args.trigger,
        skills_dir=Path(args.skills_dir) if args.skills_dir else SKILLS_DIR,
    ))

    verify = sub.add_parser("verify", help="verify an inactive candidate skill")
    verify.add_argument("--candidate", required=True)
    verify.add_argument("--dry-run", action="store_true")
    verify.add_argument("--skip-review-gate", action="store_true")
    verify.set_defaults(func=verify_candidate)

    register = sub.add_parser("register", help="register a verified candidate under skills/<slug>")
    register.add_argument("--candidate", required=True)
    register.add_argument("--receipt", required=True)
    register.add_argument("--slug")
    register.add_argument("--overwrite", action="store_true")
    register.set_defaults(func=register_candidate)

    run_parser = sub.add_parser("run", help="propose, verify, register, and final-gate a skill")
    run_parser.add_argument("--observation")
    run_parser.add_argument("--candidate")
    run_parser.add_argument("--slug")
    run_parser.add_argument("--domain", choices=DOMAIN_CHOICES[1:])
    run_parser.add_argument("--name")
    run_parser.add_argument("--description")
    run_parser.add_argument("--trigger", action="append")
    run_parser.add_argument("--tool", action="append")
    run_parser.add_argument("--mutating", action="store_true")
    run_parser.add_argument("--overwrite-candidate", action="store_true")
    run_parser.add_argument("--overwrite", action="store_true")
    run_parser.add_argument("--skills-dir")
    run_parser.set_defaults(func=run_autoskill)

    keep = sub.add_parser("maintain", help="summarize active skills and autoskill candidates")
    keep.add_argument("--domain", choices=DOMAIN_CHOICES, default="all")
    keep.set_defaults(func=maintain)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        payload = args.func(args)
    except Exception as exc:
        print(f"autoskill: {exc}", file=sys.stderr)
        return 1
    print_payload(payload, as_json=args.json)
    return 0 if payload.get("status") not in ("fail",) else 1


if __name__ == "__main__":
    raise SystemExit(main())
