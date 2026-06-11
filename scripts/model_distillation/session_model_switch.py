#!/usr/bin/env python3
"""Switch the Hermes main-session model around local training runs."""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import error, request


WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = WORKSPACE_ROOT.parent / "config.yaml"
MAIN_AGENT_ID = "main"
LOCAL_31B_MODEL_REF = os.environ.get(
    "DISTILL_31B_MODEL",
    os.environ.get("DISTILL_31B_EVAL_MODEL", "ollama/loyu-gemma4-31b-q5"),
)
DEEPSEEK_FLASH_MODEL_ID = "deepseek/deepseek-v4-flash"
OPENCODE_DEEPSEEK_FLASH_MODEL_ID = "opencode-go/deepseek-v4-flash"


@dataclass(frozen=True)
class SessionModelProfile:
    name: str
    primary: str
    fallbacks: tuple[str, ...]

    def as_model_config(self) -> dict[str, object]:
        model: dict[str, object] = {"primary": self.primary}
        if self.fallbacks:
            model["fallbacks"] = list(self.fallbacks)
        return model


PROFILES = {
    "training": SessionModelProfile(
        name="training",
        primary=DEEPSEEK_FLASH_MODEL_ID,
        fallbacks=(OPENCODE_DEEPSEEK_FLASH_MODEL_ID,),
    ),
    "normal": SessionModelProfile(
        name="normal",
        primary=LOCAL_31B_MODEL_REF,
        fallbacks=(DEEPSEEK_FLASH_MODEL_ID,),
    ),
}


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"Config root must be a JSON object: {path}")
    return payload


def dump_json(path: Path, payload: dict[str, Any]) -> None:
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def find_main_agent(config: dict[str, Any]) -> dict[str, Any]:
    agents = ((config.get("agents") or {}).get("list") or [])
    if not isinstance(agents, list):
        raise ValueError("Config field agents.list must be a list")
    for agent in agents:
        if isinstance(agent, dict) and agent.get("id") == MAIN_AGENT_ID:
            return agent
    raise ValueError(f"Main agent not found: {MAIN_AGENT_ID}")


def current_main_model(config: dict[str, Any]) -> dict[str, object]:
    model = find_main_agent(config).get("model") or {}
    if not isinstance(model, dict):
        raise ValueError("Main agent model config must be a JSON object")
    return copy.deepcopy(model)


def validate_model_refs(config: dict[str, Any], refs: list[str]) -> None:
    providers = ((config.get("models") or {}).get("providers") or {})
    missing: list[str] = []
    for ref in refs:
        if "/" not in ref:
            missing.append(ref)
            continue
        provider_id, model_id = ref.split("/", 1)
        provider = providers.get(provider_id) if isinstance(providers, dict) else None
        if provider is None:
            # Some Hermes model providers, such as opencode-go, are gateway-backed
            # and are registered outside models.providers. Do not reject those refs
            # here; validate only providers with local model definitions.
            continue
        model_defs = provider.get("models") if isinstance(provider, dict) else None
        known_ids = {item.get("id") for item in model_defs if isinstance(item, dict)} if isinstance(model_defs, list) else set()
        if model_id not in known_ids:
            missing.append(ref)
    if missing:
        raise ValueError("Model refs are not registered in config.yaml: " + ", ".join(missing))


def apply_profile(config: dict[str, Any], profile: SessionModelProfile) -> dict[str, object]:
    refs = [profile.primary, *profile.fallbacks]
    validate_model_refs(config, refs)
    agent = find_main_agent(config)
    before = current_main_model(config)
    agent["model"] = profile.as_model_config()
    after = current_main_model(config)
    return {"before": before, "after": after, "changed": before != after}


def backup_config(config_path: Path, backup_dir: Path | None = None) -> Path:
    target_dir = backup_dir or (config_path.parent / "backups")
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = target_dir / f"{config_path.name}.before-model-training-switch-{stamp}"
    backup_path.write_bytes(config_path.read_bytes())
    return backup_path


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Switch Hermes main-session model for model-tuning runs.")
    parser.add_argument("mode", choices=["status", *sorted(PROFILES)], help="status, training, or normal")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.yaml")
    parser.add_argument("--backup-dir", help="Backup directory. Defaults to <config-dir>/backups.")
    parser.add_argument("--no-backup", action="store_true", help="Do not create a backup before writing.")
    parser.add_argument("--dry-run", action="store_true", help="Show the intended change without writing.")


    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    config_path = Path(args.config).expanduser().resolve()
    config = load_json(config_path)

    if args.mode == "status":
        print(json.dumps({"config": str(config_path), "main_model": current_main_model(config)}, ensure_ascii=False, indent=2))
        return 0

    profile = PROFILES[args.mode]
    changed = apply_profile(config, profile)
    result: dict[str, object] = {
        "mode": args.mode,
        "config": str(config_path),
        "before": changed["before"],
        "after": changed["after"],
        "changed": changed["changed"],
    }
    if args.dry_run:
        result["dry_run"] = True
        result["backup"] = None if args.no_backup else str((Path(args.backup_dir).expanduser() if args.backup_dir else config_path.parent / "backups"))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if changed["changed"]:
        backup_path = None if args.no_backup else backup_config(config_path, Path(args.backup_dir).expanduser() if args.backup_dir else None)
        dump_json(config_path, config)
        result["backup"] = str(backup_path) if backup_path else None
    else:
        result["backup"] = None


    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"session model switch failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
