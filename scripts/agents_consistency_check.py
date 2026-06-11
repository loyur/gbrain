#!/usr/bin/env python3
"""Check Hermes home/runtime consistency.

The runtime source of truth is ~/.hermes/config.yaml and
~/.hermes/cron/jobs.json, so this checker validates Hermes-native files and
flags any legacy agent-home paths that still leak into active cron jobs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


ROLE_TABLE_RE = re.compile(r"^\|(.+)\|\s*$")


@dataclass
class Issue:
    level: str
    category: str
    message: str
    suggestion: str | None = None


@dataclass
class CheckResult:
    roles: dict[str, dict[str, str]] = field(default_factory=dict)
    hermes_config: dict[str, Any] = field(default_factory=dict)
    cron_jobs_total: int = 0
    cron_job_counts: dict[str, int] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    summaries: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def warnings(self) -> int:
        return sum(1 for issue in self.issues if issue.level == "warning")

    @property
    def errors(self) -> int:
        return sum(1 for issue in self.issues if issue.level == "error")

    def add_issue(self, level: str, category: str, message: str, suggestion: str | None = None) -> None:
        self.issues.append(Issue(level, category, message, suggestion))


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()


def default_config_path() -> str:
    env_config = os.environ.get("HERMES_CONFIG")
    if env_config:
        return env_config
    return str(hermes_home() / "config.yaml")


def default_cron_path() -> str:
    return str(hermes_home() / "cron" / "jobs.json")


def load_text(path: Path, result: CheckResult, label: str) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        result.add_issue("error", label, f"文件不存在: {path}")
    except OSError as exc:
        result.add_issue("error", label, f"读取失败: {path}: {exc}")
    return None


def load_json(path: Path, result: CheckResult, label: str) -> Any | None:
    text = load_text(path, result, label)
    if text is None:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        result.add_issue("error", label, f"JSON 解析失败: {path}: {exc}")
        return None


def load_hermes_yaml(path: Path, result: CheckResult) -> dict[str, Any]:
    text = load_text(path, result, "Hermes 配置")
    if text is None:
        return {}
    try:
        import yaml  # type: ignore

        parsed = yaml.safe_load(text)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        # Minimal fallback for environments without PyYAML: enough for health checks.
        config: dict[str, Any] = {}
        current_section: str | None = None
        for raw_line in text.splitlines():
            line = raw_line.rstrip()
            if not line or line.lstrip().startswith("#"):
                continue
            if not line.startswith(" ") and line.endswith(":"):
                current_section = line[:-1]
                config.setdefault(current_section, {})
                continue
            if current_section and line.startswith("  ") and ":" in line:
                key, value = line.strip().split(":", 1)
                config.setdefault(current_section, {})[key] = value.strip().strip("'\"")
        return config


def nested_get(data: dict[str, Any], *keys: str) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def parse_roles(agents_md: str) -> dict[str, dict[str, str]]:
    roles: dict[str, dict[str, str]] = {}
    in_target_section = False
    for line in agents_md.splitlines():
        stripped = line.strip()
        if stripped.startswith("## 角色"):
            in_target_section = True
            continue
        if in_target_section and stripped.startswith("## "):
            break
        if not in_target_section:
            continue
        match = ROLE_TABLE_RE.match(line)
        if not match:
            continue
        cells = [part.strip() for part in match.group(1).split("|")]
        if len(cells) < 3:
            continue
        if all(set(cell) <= {"-"} for cell in cells if cell):
            continue
        if cells[0] == "角色" or cells[1] == "agentId":
            continue
        role = cells[0]
        agent_id = cells[1].strip("`")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", agent_id):
            continue
        if len(cells) >= 4:
            profile = cells[2].strip("`")
            description = cells[3]
        else:
            profile = agent_id
            description = cells[2]
        roles[agent_id] = {
            "role": role,
            "agentId": agent_id,
            "profile": profile,
            "description": description,
        }
    return roles


def cron_jobs_from_data(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        jobs = data.get("jobs", [])
        if isinstance(jobs, list):
            return [item for item in jobs if isinstance(item, dict)]
    return []


def job_text_values(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from job_text_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from job_text_values(child)


def check_workspace(result: CheckResult, workspace: Path) -> None:
    required = ["AGENTS.md", "rules", "skills"]
    missing = [name for name in required if not (workspace / name).exists()]
    if missing:
        result.add_issue("error", "Hermes home", f"缺少 Hermes home 项: {', '.join(missing)}")
        result.summaries.append(("❌", "Hermes home", "关键路径缺失"))
    else:
        result.summaries.append(("✅", "Hermes home", str(workspace)))


def check_config(result: CheckResult, config_path: Path) -> None:
    config = result.hermes_config
    default_model = nested_get(config, "model", "default")
    gateway_timeout = nested_get(config, "agent", "gateway_timeout")
    if not default_model:
        result.add_issue("error", "Hermes 配置", f"{config_path} 缺少 model.default")
    if gateway_timeout is None:
        result.add_issue("error", "Hermes 配置", f"{config_path} 缺少 agent.gateway_timeout")
    if not any(issue.category == "Hermes 配置" for issue in result.issues):
        result.summaries.append(("✅", "Hermes 配置", f"default model={default_model}"))
    else:
        result.summaries.append(("❌", "Hermes 配置", "配置项缺失"))


def check_roles(result: CheckResult, workspace: Path) -> None:
    agents_md = load_text(workspace / "AGENTS.md", result, "角色定义")
    if agents_md is None:
        return
    result.roles = parse_roles(agents_md)
    if not result.roles:
        result.add_issue("error", "角色定义", "AGENTS.md 未提取到角色表")
        result.summaries.append(("❌", "角色定义", "未提取到角色表"))
    else:
        result.summaries.append(("✅", "角色定义", f"{len(result.roles)} roles declared"))


def check_cron_jobs(result: CheckResult, cron_path: Path) -> None:
    cron_data = load_json(cron_path, result, "Hermes cron")
    if cron_data is None:
        result.summaries.append(("❌", "Hermes cron", "jobs.json 不可读"))
        return

    jobs = cron_jobs_from_data(cron_data)
    result.cron_jobs_total = len(jobs)
    counts: Counter[str] = Counter()
    legacy_agent_home_paths: list[str] = []
    known_ids = set(result.roles)
    unknown_ids: Counter[str] = Counter()

    for job in jobs:
        agent_id = job.get("agentId")
        if agent_id is None and isinstance(job.get("target"), dict):
            agent_id = job["target"].get("agentId")
        agent_id = str(agent_id or "<missing>")
        counts[agent_id] += 1
        if known_ids and agent_id not in known_ids:
            unknown_ids[agent_id] += 1
        for text in job_text_values(job):
            legacy_home_name = "." + "open" + "claw"
            if f"/{legacy_home_name}" in text or f"~/{legacy_home_name}" in text:
                legacy_agent_home_paths.append(str(job.get("id") or job.get("name") or "<unknown>"))
                break

    result.cron_job_counts = dict(sorted(counts.items()))
    if legacy_agent_home_paths:
        result.add_issue(
            "error",
            "Hermes cron",
            f"{len(legacy_agent_home_paths)} 个 cron job 仍引用旧 agent home 路径",
            "将命令、说明、验收路径改为 ~/.hermes 与 Hermes home。",
        )
    if unknown_ids:
        result.add_issue(
            "error",
            "Hermes cron",
            "cron job 使用未知 agentId: " + ", ".join(f"{k}={v}" for k, v in sorted(unknown_ids.items())),
            "修正 agentId，或更新 AGENTS.md 角色表。",
        )

    if not any(issue.category == "Hermes cron" for issue in result.issues):
        detail = ", ".join(f"{agent_id}={count}" for agent_id, count in sorted(counts.items()))
        result.summaries.append(("✅", "Hermes cron", f"{len(jobs)} jobs ({detail})"))
    else:
        result.summaries.append(("❌", "Hermes cron", f"{len(jobs)} jobs, 存在迁移问题"))


def build_result(workspace: Path, config_path: Path, cron_path: Path) -> CheckResult:
    result = CheckResult()
    check_workspace(result, workspace)
    result.hermes_config = load_hermes_yaml(config_path, result)
    if result.hermes_config:
        check_config(result, config_path)
    check_roles(result, workspace)
    check_cron_jobs(result, cron_path)
    return result


def result_to_json(result: CheckResult) -> dict[str, Any]:
    return {
        "roles": result.roles,
        "hermes": {
            "modelDefault": nested_get(result.hermes_config, "model", "default"),
            "gatewayTimeout": nested_get(result.hermes_config, "agent", "gateway_timeout"),
        },
        "cronJobs": {
            "total": result.cron_jobs_total,
            "byAgentId": result.cron_job_counts,
        },
        "summary": {
            "warnings": result.warnings,
            "errors": result.errors,
        },
        "issues": [issue.__dict__ for issue in result.issues],
        "checks": [
            {"status": status, "category": category, "message": message}
            for status, category, message in result.summaries
        ],
    }


def print_text(result: CheckResult, fix: bool = False) -> None:
    print("=== Hermes home 一致性检查 ===")
    print()
    for status, category, message in result.summaries:
        print(f"[{status}] {category}: {message}")
    if result.issues:
        print()
        print("问题明细:")
        for issue in result.issues:
            icon = "❌" if issue.level == "error" else "⚠️"
            print(f"- [{icon}] {issue.category}: {issue.message}")
            if fix and issue.suggestion:
                print(f"  建议: {issue.suggestion}")
    elif fix:
        print()
        print("--fix: 未发现需修复项。")
    print()
    print(f"总结: {result.warnings} warnings, {result.errors} errors")


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="检查 Hermes home 与运行时配置一致性")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    parser.add_argument("--fix", action="store_true", help="仅打印修复建议，不自动修改")
    parser.add_argument(
        "--workspace",
        default=str(Path(__file__).resolve().parents[1]),
        help="Hermes home 路径，默认取脚本所在 Hermes home",
    )
    parser.add_argument("--config", default=default_config_path(), help="Hermes config.yaml 路径")
    parser.add_argument("--cron", default=default_cron_path(), help="Hermes cron jobs.json 路径")
    return parser.parse_args(list(argv))


def main(argv: Iterable[str] = sys.argv[1:]) -> int:
    args = parse_args(argv)
    workspace = Path(args.workspace).expanduser().resolve()
    config_path = Path(args.config).expanduser().resolve()
    cron_path = Path(args.cron).expanduser()
    if not cron_path.is_absolute():
        cron_path = workspace / cron_path
    cron_path = cron_path.resolve()

    result = build_result(workspace, config_path, cron_path)
    if args.json:
        print(json.dumps(result_to_json(result), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print_text(result, fix=args.fix)
    return 2 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
