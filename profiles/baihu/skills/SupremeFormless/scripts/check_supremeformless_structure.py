#!/usr/bin/env python3
"""Lightweight structure check for SupremeFormless modular documentation."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_MODULES = {
    "analysis": {"requires_skill": True, "requires_init": True},
    "backtest": {"requires_skill": True, "requires_init": True},
    "core": {"requires_skill": True, "requires_init": True},
    "data": {"requires_skill": True, "requires_init": True},
    "modules": {"requires_skill": True, "requires_init": True},
    "monitor": {"requires_skill": True, "requires_init": True},
    "portfolio": {"requires_skill": True, "requires_init": True},
    "portfolio_pool": {"requires_skill": True, "requires_init": True},
    "qmt": {"requires_skill": True, "requires_init": True},
    "scoring": {"requires_skill": True, "requires_init": True},
    "scripts": {"requires_skill": True, "requires_init": True},
    "sentiment": {"requires_skill": True, "requires_init": True},
    "stock_pool": {"requires_skill": True, "requires_init": True},
    "trade_wisdom": {"requires_skill": True, "requires_init": True},
}

REQUIRED_SUBMODULES = {
    "modules": {
        "news": {"requires_skill": True},
        "operations": {"requires_skill": True},
        "pnl": {"requires_skill": True},
        "strategies": {"requires_skill": True},
        "xingxuan": {"requires_skill": True},
    }
}

NON_FUNCTION_MODULES = {
    "config",
    "public",
    "references",
    "run",
    "src",
    "tests",
}


def _print_header(title: str) -> None:
    print(f"\n=== {title} ===")


def _exists(path: Path) -> bool:
    return path.exists()


def _ok(text: str) -> str:
    return f"  [OK] {text}"


def _warn(text: str) -> str:
    return f"  [WARN] {text}"


def _fail(text: str) -> str:
    return f"  [FAIL] {text}"


def check_root_modules() -> int:
    issue_count = 0
    print(f"Root: {PROJECT_ROOT}")
    for name, meta in sorted(REQUIRED_MODULES.items()):
        dir_path = PROJECT_ROOT / name
        if not _exists(dir_path):
            print(_fail(f"{name}/ missing"))
            issue_count += 1
            continue

        if meta["requires_skill"]:
            skill = dir_path / "SKILL.md"
            if _exists(skill):
                print(_ok(f"{name}/SKILL.md"))
            else:
                print(_warn(f"{name}/SKILL.md missing"))
                issue_count += 1

        if meta["requires_init"]:
            init_py = dir_path / "__init__.py"
            if _exists(init_py):
                print(_ok(f"{name}/__init__.py"))
            else:
                print(_warn(f"{name}/__init__.py missing"))
                issue_count += 1

    for name in sorted(NON_FUNCTION_MODULES):
        dir_path = PROJECT_ROOT / name
        if _exists(dir_path):
            print(_ok(f"{name}/ acknowledged as non-functional dir"))
        else:
            print(_warn(f"{name}/ not found (allowed if repo policy changed)"))

    return issue_count


def check_modules_subtree() -> int:
    issue_count = 0
    for parent, submods in REQUIRED_SUBMODULES.items():
        for name, cfg in submods.items():
            sub_path = PROJECT_ROOT / parent / name
            if not _exists(sub_path):
                print(_fail(f"{parent}/{name}/ missing"))
                issue_count += 1
                continue
            if cfg["requires_skill"]:
                skill = sub_path / "SKILL.md"
                if _exists(skill):
                    print(_ok(f"{parent}/{name}/SKILL.md"))
                else:
                    print(_warn(f"{parent}/{name}/SKILL.md missing"))
                    issue_count += 1
    return issue_count


def check_root_skill_router() -> int:
    root_skill = PROJECT_ROOT / "SKILL.md"
    if not _exists(root_skill):
        print(_fail("Root SKILL.md missing"))
        return 1

    content = root_skill.read_text(encoding="utf-8")
    missing = []
    for module in sorted(REQUIRED_MODULES):
        plain_token = f"| {module} |"
        code_token = f"| `{module}` |"
        if plain_token not in content and code_token not in content:
            missing.append(module)

    if missing:
        print(_warn(f"Root SKILL.md may miss route entries for: {', '.join(missing)}"))
        return 1

    print(_ok("Root SKILL.md route entries include required modules"))
    return 0


def main() -> int:
    issue_count = 0
    _print_header("Function module checks")
    issue_count += check_root_modules()

    _print_header("Modules subtree checks")
    issue_count += check_modules_subtree()

    _print_header("Root routing checks")
    issue_count += check_root_skill_router()

    _print_header("Summary")
    if issue_count:
        print(f"Found {issue_count} issue(s), please review and normalize first")
        return 2

    print("No obvious structure issues detected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
