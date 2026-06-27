---
name: smallcode
description: "AI coding agent for small LLMs — local TUI/CLI and MCP server for code editing with budget-conscious models (qwen2.5-coder:14b etc)."
version: 1.1.0
metadata:
  hermes:
    tags: [coding-agent, small-model, local-llm, mcp-server, tui]
    related_skills: [opencode, codex]
---

# SmallCode

> AI coding agent for small LLMs. Supports interactive TUI, single-prompt mode, and MCP server.

## Overview

SmallCode is a lightweight AI coding agent designed to work with smaller, locally-run LLMs (default: qwen2.5-coder:14b). It supports multiple providers (ollama, openai, anthropic, llamacpp) and can be used interactively or as a non-interactive CLI/MCP server.

## When to Use

- Local coding tasks where a full-size model is overkill
- Budget-constrained scenarios requiring small model inference
- MCP server integration for agent toolchains
- Quick code edits, fixes, and refactoring via single prompt

## Commands

```bash
# Interactive TUI
smallcode

# Single prompt (non-interactive)
smallcode "fix the bug in main.ts"
smallcode -m qwen3:8b "refactor this module"

# MCP server mode
smallcode --mcp

# Resume last session
smallcode --resume

# Prompt evaluation
smallcode --eval <suite>
```

## Key Flags

| Flag | Use |
|------|-----|
| `-m, --model` | Model name (default: qwen2.5-coder:14b) |
| `-p, --provider` | Provider: ollama, openai, anthropic, llamacpp |
| `--endpoint` | OpenAI-compatible API endpoint |
| `-P, --prompt` | Single non-interactive prompt |
| `-r, --resume` | Resume last active session |
| `--non-interactive` | Single prompt, no TUI |
| `--mcp` | Run as MCP server (JSON-RPC over stdio) |
| `-v, --verbose` | Show tool I/O |
| `--classic` | Classic readline TUI (no alternate screen) |

## Installed Via

```bash
npm install -g smallcode
```

## Integration Notes

- Default model targets 14B parameter range for local inference
- MCP server mode exposes coding tools for agent orchestration
- Session save/resume for iterative workflows
- Evaluation suite for prompt benchmarking
- CodeGraph 联动已死（2026-06-27）：`CODE_GRAPH_DB` 环境变量指向的 `~/.hermes/state/smallcode-codegraph/graph.db` 始终为空，CodeGraph 已退役。无需替代配置。

## Baihu Integration (CLI Mode)

> SmallCode 是白虎（baihu profile）的默认编码工具链。**只走 CLI 模式**，不走 MCP server。

### 推荐用法：通过 `smallcode_local_exec.py` 封装

直接调用 `smallcode --non-interactive` 不安全（无 worktree 隔离、无 diff 验证）。
`~/.hermes/scripts/smallcode_local_exec.py` 提供了安全执行封装：

| 特性 | 封装脚本 | 裸 smallcode |
|------|---------|-------------|
| git worktree 隔离 | ✅ 自动创建/清理 | ❌ 直接在 workspace 改 |
| diff 验证（tier 约束） | ✅ 文件数/行数/后缀/路径前缀 | ❌ 无内置验证 |
| 关 thinking（qwen27b） | ✅ `reasoning_effort: none` 已注入 | ❌ 需手动设环境变量 |
| CodeGraph 联动 | ❌ 已死（CodeGraph 退役，目标目录 `~/.hermes/state/smallcode-codegraph/` 始终为空） | ❌ 无 |
| 串行锁防并发 OOM | ✅ `localmodel_serial_lock` | ❌ 无 |
| 端点可达检查 | ✅ 等待 Ollama 就绪 | ❌ 无 |

### Pre-built Tiers

| tier | 上限 | 场景 |
|------|------|------|
| `simple` | 2 文件 / 80 行 diff | 单文件改配置/修复 |
| `simple-code` | 2 文件 / 80 行 / 仅代码后缀 | 单源文件改代码 |
| `medium` | 7 文件 / 350 行 diff | 多文件中等修改 |

### 调用方式

```bash
# 安全执行（推荐）
python3 ~/.hermes/scripts/smallcode_local_exec.py \
  --tier simple --prompt "修改配置" --json

# 确认 diff 后 apply
python3 ~/.hermes/scripts/smallcode_local_exec.py \
  --tier simple --prompt "..." \
  --apply --confirm-apply --json

# 直接调用（需手动设 thinking 和 provider 参数）
smallcode -p openai \
  --endpoint http://127.0.0.1:11434/v1 \
  -m qwen27b \
  --non-interactive \
  --prompt "..."
```

### 指向的模型

- 本地 Ollama qwen27b（`http://127.0.0.1:11434/v1`）
- `reasoning_effort: none` 关 thinking（主 config ollama provider 已配）
- 不需要云端 API key
