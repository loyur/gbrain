from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

spec = importlib.util.spec_from_file_location(
    "agents_consistency_check",
    ROOT / "scripts" / "agents_consistency_check.py",
)
assert spec and spec.loader
check = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = check
spec.loader.exec_module(check)


def test_parse_roles_supports_hermes_profile_column() -> None:
    agents_md = """
## 角色

| 角色 | agentId | profile | 场景 |
|---|---|---|---|
| 大象 | `main` | `default` | 问答、分类、派工 |
| 青蛇 | `qingshe` | `qingshe` | 中低难度执行 |

## 流程
"""

    assert check.parse_roles(agents_md) == {
        "main": {
            "role": "大象",
            "agentId": "main",
            "profile": "default",
            "description": "问答、分类、派工",
        },
        "qingshe": {
            "role": "青蛇",
            "agentId": "qingshe",
            "profile": "qingshe",
            "description": "中低难度执行",
        },
    }


def test_parse_roles_keeps_legacy_three_column_table() -> None:
    agents_md = """
## 角色

| 角色 | agentId | 场景 |
|---|---|---|
| 玄武 | `xuanwu` | Wiki 编译 |
"""

    assert check.parse_roles(agents_md)["xuanwu"] == {
        "role": "玄武",
        "agentId": "xuanwu",
        "profile": "xuanwu",
        "description": "Wiki 编译",
    }


def test_cron_agent_ids_validate_against_role_table(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text(
        """
## 角色

| 角色 | agentId | profile | 场景 |
|---|---|---|---|
| 大象 | `main` | `default` | 问答 |
| 青蛇 | `qingshe` | `qingshe` | 执行 |
""",
        encoding="utf-8",
    )
    (tmp_path / "rules").mkdir()
    (tmp_path / "skills").mkdir()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
model:
  default: test-model
agent:
  gateway_timeout: 1800
""",
        encoding="utf-8",
    )
    cron_path = tmp_path / "jobs.json"
    cron_path.write_text('{"jobs":[{"id":"j1","agentId":"qingshe"}]}', encoding="utf-8")

    result = check.build_result(tmp_path, config_path, cron_path)

    assert result.errors == 0
    assert result.cron_job_counts == {"qingshe": 1}
