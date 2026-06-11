#!/usr/bin/env python3
"""Audit Hermes main-session context and routing budget.

The audit checks the durable Hermes home config and bootstrap files that decide
whether the main profile stays a lightweight dispatcher.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_DIR = SCRIPT_DIR.parent
ROOT_DIR = WORKSPACE_DIR

BOOTSTRAP_FILES = [
    "AGENTS.md",
    "SOUL.md",
    "rules/memory.md",
    "rules/routing.md",
]

# 明确排除的文件，防止通配模式意外注入
EXCLUDED_BOOTSTRAP_FILES = [
    "DREAMS.md",
    "README.md",
    "TOOLS.md",
    "HEARTBEAT.md",
    "BOOTSTRAP.md",
]

DEFAULT_BOOTSTRAP_TARGET_CHARS = 8000
DEFAULT_MEMORY_GET_MAX_CHARS = 4000
DEFAULT_MEMORY_GET_DEFAULT_LINES = 50
DEFAULT_TOOL_RESULT_MAX_CHARS = 5000
DEFAULT_MAIN_INPUT_TOKENS = 12000

REQUIRED_MAIN_SKILLS: list[str] = []
REQUIRED_DISPATCH_TOOLS = ["delegate_task", "cronjob"]
REQUIRED_DENY_TOOLS = ["write", "edit", "apply_patch"]


@dataclass
class Issue:
    level: str
    code: str
    message: str
    suggestion: str | None = None

    def to_dict(self) -> dict[str, str]:
        payload = {
            "level": self.level,
            "code": self.code,
            "message": self.message,
        }
        if self.suggestion:
            payload["suggestion"] = self.suggestion
        return payload


def load_json(path: Path, issues: list[Issue]) -> Any | None:
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix in {".yaml", ".yml"}:
            try:
                import yaml  # type: ignore

                return yaml.safe_load(text)
            except Exception as exc:
                issues.append(Issue("error", "config_invalid_yaml", f"invalid YAML in {path}: {exc}"))
                return None
        return json.loads(text)
    except FileNotFoundError:
        issues.append(
            Issue(
                "error",
                "config_missing",
                f"config file not found: {path}",
                "run from the Hermes root/workspace pair or pass --root",
            )
        )
    except json.JSONDecodeError as exc:
        issues.append(
            Issue("error", "config_invalid_json", f"invalid JSON in {path}: {exc}")
        )
    except OSError as exc:
        issues.append(Issue("error", "config_read_failed", f"failed to read {path}: {exc}"))
    return None


def find_main_agent(config: dict[str, Any]) -> dict[str, Any] | None:
    agents = config.get("agents")
    if not isinstance(agents, dict):
        return None
    entries = agents.get("list")
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("id") == "main":
            return entry
    return None


def count_bootstrap_files(workspace: Path) -> tuple[list[dict[str, Any]], int]:
    files: list[dict[str, Any]] = []
    total = 0
    for name in BOOTSTRAP_FILES:
        path = workspace / name
        try:
            chars = len(path.read_text(encoding="utf-8"))
            present = True
        except FileNotFoundError:
            chars = 0
            present = False
        total += chars
        files.append(
            {
                "name": name,
                "path": str(path),
                "present": present,
                "chars": chars,
            }
        )
    return files, total


def check_excluded_bootstrap_files(workspace: Path, issues: list[Issue]) -> None:
    """Verify explicitly excluded files are not listed as bootstrap inputs."""
    bootstrap_set = set(BOOTSTRAP_FILES)
    for name in EXCLUDED_BOOTSTRAP_FILES:
        if name in bootstrap_set:
            issues.append(
                Issue(
                    "error",
                    "excluded_bootstrap_file_included",
                    f"excluded bootstrap file '{name}' is listed in BOOTSTRAP_FILES",
                    f"remove {name} from BOOTSTRAP_FILES and keep it按需读取",
                )
            )


def add_context_limit_issues(
    issues: list[Issue],
    context_limits: dict[str, Any],
    *,
    memory_get_max_chars: int,
    memory_get_default_lines: int,
    tool_result_max_chars: int,
) -> None:
    memory_chars = context_limits.get("memoryGetMaxChars")
    if isinstance(memory_chars, int) and memory_chars > memory_get_max_chars:
        issues.append(
            Issue(
                "warning",
                "memory_get_chars_high",
                f"memoryGetMaxChars {memory_chars} exceeds target {memory_get_max_chars}",
                "keep main recall concise and read larger memory only from delegated tasks",
            )
        )

    memory_lines = context_limits.get("memoryGetDefaultLines")
    if isinstance(memory_lines, int) and memory_lines > memory_get_default_lines:
        issues.append(
            Issue(
                "warning",
                "memory_get_lines_high",
                f"memoryGetDefaultLines {memory_lines} exceeds target {memory_get_default_lines}",
                "default to short recall snippets in the main session",
            )
        )

    tool_chars = context_limits.get("toolResultMaxChars")
    if isinstance(tool_chars, int) and tool_chars > tool_result_max_chars:
        issues.append(
            Issue(
                "warning",
                "tool_result_chars_high",
                f"toolResultMaxChars {tool_chars} exceeds target {tool_result_max_chars}",
                "route large logs and diffs to child agents or reports",
            )
        )


def add_main_policy_issues(issues: list[Issue], main_agent: dict[str, Any]) -> None:
    skills = main_agent.get("skills")
    skill_set = set(skills if isinstance(skills, list) else [])
    for skill in REQUIRED_MAIN_SKILLS:
        if skill not in skill_set:
            issues.append(
                Issue(
                    "error",
                    f"missing_main_skill_{skill}",
                    f"main agent is missing required skill: {skill}",
                    "preserve main-session default memory/search capabilities",
                )
            )

    tools = main_agent.get("tools")
    tools = tools if isinstance(tools, dict) else {}
    profile = tools.get("profile")
    # Native Hermes profile configs do not always declare tool schemas here.
    if profile not in ("full", "minimal"):
        issues.append(
            Issue(
                "warning",
                "main_tools_profile_unexpected",
                f"main tools profile is {profile!r}, expected 'full' or 'minimal'",
                "5.19+ 版本 main=full 是预期配置，支持实时复核和应急修复",
            )
        )

    # Legacy agent-list configs can still be checked, but native Hermes profile
    # configs do not declare tool schemas here.
    if profile != "full":
        also_allow = tools.get("alsoAllow")
        also_allow_set = set(also_allow if isinstance(also_allow, list) else [])
        missing_dispatch = [
            tool for tool in REQUIRED_DISPATCH_TOOLS if tool not in also_allow_set
        ]
        if missing_dispatch:
            issues.append(
                Issue(
                    "error",
                    "missing_dispatch_tools",
                    "main agent is missing dispatch tools: " + ", ".join(missing_dispatch),
                    "enable Hermes delegate_task/cronjob capability or use Kanban/profile processes",
                )
            )

    deny = tools.get("deny")
    deny_set = set(deny if isinstance(deny, list) else [])
    missing_deny = [tool for tool in REQUIRED_DENY_TOOLS if tool not in deny_set]
    # 5.19+: main tools profile=full 时 no longer requires write/edit deny
    profile = tools.get("profile")
    if profile == "minimal" and missing_deny:
        issues.append(
            Issue(
                "error",
                "missing_write_denies",
                "main agent (minimal profile) does not deny write tools: " + ", ".join(missing_deny),
                "minimal main profile should delegate writing/editing to execution profiles",
            )
        )


def add_hermes_config_issues(issues: list[Issue], config: dict[str, Any]) -> dict[str, Any]:
    model = config.get("model") if isinstance(config.get("model"), dict) else {}
    memory = config.get("memory") if isinstance(config.get("memory"), dict) else {}
    delegation = config.get("delegation") if isinstance(config.get("delegation"), dict) else {}

    if not model.get("default"):
        issues.append(Issue("error", "model_default_missing", "config.yaml missing model.default"))
    if memory.get("memory_enabled") is not True:
        issues.append(Issue("warning", "memory_disabled", "Hermes memory.memory_enabled is not true"))
    if memory.get("user_profile_enabled") is not True:
        issues.append(Issue("warning", "user_profile_disabled", "Hermes memory.user_profile_enabled is not true"))
    if "child_timeout_seconds" not in delegation:
        issues.append(
            Issue(
                "warning",
                "delegation_timeout_missing",
                "delegation.child_timeout_seconds is not set",
                "set it if delegate_task timeout needs a stable baseline",
            )
        )
    if "max_concurrent_children" not in delegation:
        issues.append(
            Issue(
                "warning",
                "delegation_concurrency_missing",
                "delegation.max_concurrent_children is not set",
                "set it if delegate_task batch concurrency needs a stable baseline",
            )
        )
    return {"model": model, "memory": memory, "delegation": delegation}


def add_status_issues(
    issues: list[Issue],
    status: dict[str, Any] | None,
    *,
    main_input_tokens_target: int,
) -> dict[str, Any] | None:
    if not isinstance(status, dict):
        return None
    sessions = status.get("sessions")
    recent = sessions.get("recent") if isinstance(sessions, dict) else None
    if not isinstance(recent, list):
        return None
    for row in recent:
        if not isinstance(row, dict) or row.get("agentId") != "main":
            continue
        input_tokens = row.get("inputTokens")
        if isinstance(input_tokens, int) and input_tokens > main_input_tokens_target:
            issues.append(
                Issue(
                    "warning",
                    "main_input_tokens_high",
                    f"recent main inputTokens {input_tokens} exceeds target {main_input_tokens_target}",
                    "inspect injected context and tool schemas before changing model settings",
                )
            )
        return {
            "key": row.get("key"),
            "model": row.get("model"),
            "inputTokens": input_tokens,
            "totalTokens": row.get("totalTokens"),
            "percentUsed": row.get("percentUsed"),
        }
    return None


def collect_budget(
    root: Path = ROOT_DIR,
    workspace: Path = WORKSPACE_DIR,
    *,
    bootstrap_target_chars: int = DEFAULT_BOOTSTRAP_TARGET_CHARS,
    memory_get_max_chars: int = DEFAULT_MEMORY_GET_MAX_CHARS,
    memory_get_default_lines: int = DEFAULT_MEMORY_GET_DEFAULT_LINES,
    tool_result_max_chars: int = DEFAULT_TOOL_RESULT_MAX_CHARS,
    main_input_tokens_target: int = DEFAULT_MAIN_INPUT_TOKENS,
    status_json: Path | None = None,
) -> dict[str, Any]:
    root = root.resolve()
    workspace = workspace.resolve()
    issues: list[Issue] = []

    config = load_json(root / "config.yaml", issues)
    config = config if isinstance(config, dict) else {}
    hermes_config = add_hermes_config_issues(issues, config)
    main_agent = find_main_agent(config) if isinstance(config, dict) else None
    if main_agent is None:
        main_agent = {}

    bootstrap_files, bootstrap_total = count_bootstrap_files(workspace)
    check_excluded_bootstrap_files(workspace, issues)
    if bootstrap_total > bootstrap_target_chars:
        issues.append(
            Issue(
                "warning",
                "bootstrap_chars_high",
                f"bootstrap files total {bootstrap_total} chars exceeds target {bootstrap_target_chars}",
                "keep AGENTS/MEMORY as indexes and move details to rules or skills",
            )
        )

    context_limits = main_agent.get("contextLimits")
    context_limits = context_limits if isinstance(context_limits, dict) else {}
    add_context_limit_issues(
        issues,
        context_limits,
        memory_get_max_chars=memory_get_max_chars,
        memory_get_default_lines=memory_get_default_lines,
        tool_result_max_chars=tool_result_max_chars,
    )
    if main_agent:
        add_main_policy_issues(issues, main_agent)

    status = load_json(status_json, issues) if status_json else None
    status_main = add_status_issues(
        issues,
        status,
        main_input_tokens_target=main_input_tokens_target,
    )

    issue_dicts = [issue.to_dict() for issue in issues]
    return {
        "summary": {
            "errors": sum(1 for issue in issues if issue.level == "error"),
            "warnings": sum(1 for issue in issues if issue.level == "warning"),
            "bootstrapTotalChars": bootstrap_total,
            "bootstrapTargetChars": bootstrap_target_chars,
        },
        "bootstrap": {
            "files": bootstrap_files,
            "totalChars": bootstrap_total,
            "targetChars": bootstrap_target_chars,
        },
        "config": {
            "root": str(root),
            "workspace": str(workspace),
            "hermes": hermes_config,
            "main": {
                "model": main_agent.get("model"),
                "skills": main_agent.get("skills", []),
                "skillsLimits": main_agent.get("skillsLimits", {}),
                "contextLimits": context_limits,
                "tools": main_agent.get("tools", {}),
                "thinkingDefault": main_agent.get("thinkingDefault"),
            },
        },
        "status": {"mainRecent": status_main},
        "issues": issue_dicts,
    }


def write_report(report: dict[str, Any], workspace: Path) -> Path:
    report_dir = workspace / "reports" / "system_health"
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "hermes_main_context_budget.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT_DIR)
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_DIR)
    parser.add_argument("--status-json", type=Path)
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--fail-on-warning", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = collect_budget(
        args.root,
        args.workspace,
        status_json=args.status_json,
    )
    if args.write_report:
        report["reportPath"] = str(write_report(report, args.workspace.resolve()))

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        summary = report["summary"]
        print(
            "Hermes main context budget: "
            f"{summary['errors']} errors, {summary['warnings']} warnings, "
            f"bootstrap {summary['bootstrapTotalChars']}/{summary['bootstrapTargetChars']} chars"
        )
        for issue in report["issues"]:
            print(f"[{issue['level']}] {issue['code']}: {issue['message']}")

    if report["summary"]["errors"]:
        return 1
    if args.fail_on_warning and report["summary"]["warnings"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
