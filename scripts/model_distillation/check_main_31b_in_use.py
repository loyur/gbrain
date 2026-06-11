#!/usr/bin/env python3
"""Check whether main-session 31B should be considered idle before local training."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from typing import Any


MAIN_AGENT_ID = "main"
DEFAULT_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = DEFAULT_WORKSPACE_ROOT.parent / "config.yaml"
DEFAULT_31B_MODEL_REF = "ollama/loyu-gemma4-31b-q5"


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"Config root must be JSON object: {path}")
    return payload


def get_main_model(config: dict[str, Any]) -> str | None:
    agents = ((config.get("agents") or {}).get("list") or [])
    if not isinstance(agents, list):
        return None
    for agent in agents:
        if isinstance(agent, dict) and agent.get("id") == MAIN_AGENT_ID:
            model = agent.get("model") or {}
            if isinstance(model, dict):
                primary = model.get("primary")
                if isinstance(primary, str):
                    return primary
            return None
    return None


def normalize_model_ref(model_name: str) -> str:
    return model_name if "/" in model_name else f"ollama/{model_name}"


def evaluate(model_name: str, config_path: Path) -> dict[str, Any]:
    config = load_json(config_path)
    main_model = get_main_model(config)
    model_ref = normalize_model_ref(model_name)
    main_is_31b = main_model == model_ref

    payload: dict[str, Any] = {
        "model": model_name,
        "model_ref": model_ref,
        "main_model": main_model,
        "main_is_31b": main_is_31b,
        "loaded_models": [],
        "runtime": "ollama",
        "idle": False,
        "requires_attention": True,
        "reason": "unknown",
    }

    if not main_is_31b:
        payload["idle"] = True
        payload["requires_attention"] = False
        payload["reason"] = "main_session_not_using_31b"
        return payload

    payload["reason"] = "main_session_31b_managed_by_ollama"
    payload["idle"] = True
    payload["requires_attention"] = False
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check whether main-session 31B model can be considered idle before local 31B training."
    )
    parser.add_argument("--model", default=DEFAULT_31B_MODEL_REF, help="Model ref, defaulting to the oMLX 31B 4bit runtime")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to config.yaml")
    parser.add_argument("--json", action="store_true", help="Output JSON only")
    args = parser.parse_args(argv)

    cfg = Path(args.config).expanduser()
    result = evaluate(args.model, cfg)
    result["requires_attention"] = bool(result.get("requires_attention"))
    result["idle"] = bool(result.get("idle"))
    result["exit_code"] = 1 if result["requires_attention"] else 0

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if result["idle"]:
            print(f"31B idle: yes ({result.get('reason')}). model={args.model}")
        elif result["requires_attention"]:
            print(f"31B in_use: needs_attention ({result.get('reason')}). model={args.model}")
        else:
            print(f"31B in_use: cautious ({result.get('reason')}). model={args.model}")
        print(json.dumps(result, ensure_ascii=False))

    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
