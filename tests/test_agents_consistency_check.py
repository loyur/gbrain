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


def test_codex_runtime_openai_model_uses_openai_codex_provider() -> None:
    result = check.CheckResult(
        roles={
            "zhangliang": {
                "role": "张良",
                "agentId": "zhangliang",
                "description": "研究与方案",
            }
        },
        runtime_agents={
            "zhangliang": {
                "id": "zhangliang",
                "model": {"primary": "openai/gpt-5.5"},
                "agentRuntime": {"id": "codex"},
            }
        },
        providers={
            "openai-codex": {
                "authHeader": True,
                "models": [{"id": "gpt-5.5"}],
            }
        },
    )

    check.check_model_config(result)

    assert result.errors == 0
    assert not any("provider 未在 models.providers 中定义" in issue.message for issue in result.issues)


def test_codex_runtime_openai_codex_model_is_valid() -> None:
    result = check.CheckResult(
        roles={
            "zhangliang": {
                "role": "张良",
                "agentId": "zhangliang",
                "description": "研究与方案",
            }
        },
        runtime_agents={
            "zhangliang": {
                "id": "zhangliang",
                "model": {"primary": "openai-codex/gpt-5.5"},
                "agentRuntime": {"id": "codex"},
            }
        },
        providers={
            "openai-codex": {
                "authHeader": True,
                "models": [{"id": "gpt-5.5"}],
            }
        },
    )

    check.check_model_config(result)

    assert result.errors == 0


def test_codex_runtime_codex_model_uses_openai_codex_provider() -> None:
    result = check.CheckResult(
        roles={
            "zhangliang": {
                "role": "张良",
                "agentId": "zhangliang",
                "description": "研究与方案",
            }
        },
        runtime_agents={
            "zhangliang": {
                "id": "zhangliang",
                "model": {"primary": "codex/gpt-5.5"},
                "agentRuntime": {"id": "codex"},
            }
        },
        providers={
            "openai-codex": {
                "authHeader": True,
                "models": [{"id": "gpt-5.5"}],
            }
        },
    )

    check.check_model_config(result)

    assert result.errors == 0


def test_claude_cli_provider_is_independent() -> None:
    result = check.CheckResult(
        roles={
            "baiqi": {
                "role": "白起",
                "agentId": "baiqi",
                "description": "问题审查与风险排查",
            }
        },
        runtime_agents={
            "baiqi": {
                "id": "baiqi",
                "model": {"primary": "claude-cli/claude-sonnet-4-6"},
                "agentRuntime": {"id": "claude-cli"},
            }
        },
        providers={},
    )

    check.check_model_config(result)

    assert result.errors == 0


def test_parse_timeout_baselines_from_current_routing_table() -> None:
    routing_md = """
### 2.7 上下文、超时与排队基线

**超时基线**：

| 类型 | 默认 runTimeoutSeconds | 上浮条件 |
|------|--------------------:|----------|
| 张良研究 / 方案 | 1800 | 跨系统、外部资料研究 → 2400 |
"""

    assert check.parse_timeout_baselines(routing_md) == {"张良研究 / 方案": 1800}
