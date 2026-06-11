#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Set

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR.parent / "config" / "hermes_layout_policy.json"


def _load_config() -> dict:
    """Load layout policy from config file, falling back to defaults."""
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    # Fallback: empty config; user should create config/hermes_layout_policy.json
    print(f"[WARN] {CONFIG_PATH} not found or unreadable; using empty allowlist", file=sys.stderr)
    return {
        "root_allowed_files": [],
        "root_allowed_dirs": [],
        "root_allowed_hidden_dirs": [],
        "root_allowed_hidden_files": [],
        "placeholder_files": [],
    }


ROOT = SCRIPT_DIR.parent


def _get_list(config: dict, key: str) -> Set[str]:
    return set(config.get(key, []))


def _get_path_list(config: dict, key: str, root_path: Path) -> Set[Path]:
    paths = set()
    for item in config.get(key, []):
        paths.add(root_path / item)
    return paths


@dataclass
class Issue:
    severity: str
    path: str
    message: str


def _is_git_ignored(path: Path) -> bool:
    rel_path = path.relative_to(ROOT)

    try:
        subprocess.run(
            ["git", "-C", str(ROOT), "check-ignore", "-q", str(rel_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except subprocess.CalledProcessError:
        return False


def check_root(entries: list[Issue]) -> None:
    config = _load_config()
    allowed_files = _get_list(config, "root_allowed_files")
    allowed_dirs = _get_list(config, "root_allowed_dirs")
    allowed_hidden_dirs = _get_list(config, "root_allowed_hidden_dirs")
    allowed_hidden_files = _get_list(config, "root_allowed_hidden_files")

    for item in sorted(ROOT.iterdir(), key=lambda p: p.name):
        if _is_git_ignored(item):
            continue
        name = item.name

        if item.is_dir():
            if name == "workspace":
                entries.append(Issue("error", str(item.relative_to(ROOT)), "Hermes 顶层不应保留旧 workspace 兼容目录"))
                continue
            if name.startswith("."):
                if name not in allowed_hidden_dirs:
                    entries.append(Issue("error", str(item.relative_to(ROOT)), "未在根目录隐藏目录白名单"))
            elif name not in allowed_dirs:
                entries.append(Issue("error", str(item.relative_to(ROOT)), "未在根目录目录白名单"))
            continue

        if name in allowed_files:
            continue
        if name.startswith(".env.before-") or name.startswith("config.yaml.before-"):
            continue
        if name.startswith("."):
            if name == ".DS_Store":
                entries.append(Issue("error", str(item.relative_to(ROOT)), "根目录 .DS_Store 应清理"))
            elif name not in allowed_hidden_files:
                entries.append(Issue("error", str(item.relative_to(ROOT)), "未声明的根目录隐藏文件"))
        else:
            entries.append(Issue("error", str(item.relative_to(ROOT)), "未声明的根目录文件"))


def check_zero_byte_placeholders(entries: list[Issue]) -> None:
    config = _load_config()
    placeholder_files = _get_path_list(config, "placeholder_files", ROOT)
    for path in placeholder_files:
        if path.exists():
            size = path.stat().st_size
            if size == 0:
                entries.append(Issue("error", str(path.relative_to(ROOT)), "0 字节占位文件残留（请清理或确认用途）"))
            else:
                entries.append(Issue("warning", str(path.relative_to(ROOT)), "占位文件存在且非 0B，需确认是否可保留"))


def summarize(entries: list[Issue], as_json: bool = False) -> int:
    errors = [i for i in entries if i.severity == "error"]
    warnings = [i for i in entries if i.severity == "warning"]

    if as_json:
        payload = {
            "status": "pass" if not errors else "fail",
            "errors": [i.__dict__ for i in errors],
            "warnings": [i.__dict__ for i in warnings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if not entries:
            print("[HERMES_LAYOUT] PASS: no layout violations detected")
        else:
            print(f"[HERMES_LAYOUT] total: {len(entries)} | errors: {len(errors)} | warnings: {len(warnings)}")
            for item in errors:
                print(f"E: {item.path} :: {item.message}")
            for item in warnings:
                print(f"W: {item.path} :: {item.message}")

    return 0 if not errors else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Hermes directory placement policy.")
    parser.add_argument("--strict", action="store_true", help="Alias for explicit strict mode")
    parser.add_argument("--json", action="store_true", help="Print JSON report")
    args = parser.parse_args()

    entries: list[Issue] = []
    check_root(entries)
    check_zero_byte_placeholders(entries)
    return summarize(entries, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
