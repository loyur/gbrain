---
name: smallcode
description: "AI coding agent for small LLMs — local TUI/CLI and MCP server for code editing with budget-conscious models (qwen2.5-coder:14b etc)."
version: 1.0.0
metadata:
  hermes:
    tags: [coding-agent, small-model, local-llm, mcp-server, tui]
    related_skills: [codegraph, opencode, codex]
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
