#!/usr/bin/env python3
"""CLI entry point for localmodel runtime modules."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
import os
from typing import Any


SKILL_ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = SKILL_ROOT / "registry.json"
WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes" / "workspace")).expanduser()
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))


def load_registry() -> dict[str, Any]:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def run_model(args: argparse.Namespace) -> int:
    registry = load_registry()
    model_info = registry["models"].get(args.model)
    if not model_info:
        print_json({"ok": False, "error": f"unknown localmodel module: {args.model}"})
        return 2
    if model_info.get("enabled") is False and not args.force:
        print_json(
            {
                "ok": False,
                "error": f"localmodel module is disabled: {args.model}",
                "disabled_reason": model_info.get("disabled_reason"),
                "hint": f"rerun with: python3 -m skills.localmodel.cli run --force {args.model} ...",
            }
        )
        return 3
    module = importlib.import_module(model_info["module"])
    return int(module.main(args.model_args, model_info) or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hermes localmodel CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List localmodel modules")

    run_parser = sub.add_parser("run", help="Run a localmodel runtime module")
    run_parser.add_argument("--force", action="store_true", help="Allow disabled experimental modules")
    run_parser.add_argument("model", choices=sorted(load_registry()["models"]))
    run_parser.add_argument("model_args", nargs=argparse.REMAINDER)

    args = parser.parse_args(argv)
    if args.command == "list":
        print_json(load_registry())
        return 0
    if args.command == "run":
        return run_model(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
