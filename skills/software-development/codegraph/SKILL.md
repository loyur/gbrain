---
name: codegraph
description: "Code intelligence and knowledge graph for any codebase — symbol search, call graph analysis, impact analysis, and MCP server integration."
version: 1.0.0
metadata:
  hermes:
    tags: [code-intelligence, knowledge-graph, symbols, call-graph, mcp-server, code-analysis]
    related_skills: [smallcode, understand-anything, opencode]
---

# CodeGraph

> Code intelligence and knowledge graph for any codebase. Provides symbol search, call/callee analysis, impact analysis, and MCP server integration.

## Overview

CodeGraph builds a local knowledge graph of code symbols, enabling fast symbol search, call graph traversal, and change impact analysis. It supports multiple agents (Claude Code, Cursor, Codex CLI, OpenCode, Hermes Agent) via MCP server integration.

## When to Use

- Quick symbol lookup across a codebase
- Tracing callers/callees of a function
- Analyzing impact of changing a symbol
- Finding test files affected by source changes
- Exploring code areas with context + call paths in one shot

## Key Commands

```bash
# Initialize in a project
codegraph init [path]

# Index all files
codegraph index [path]

# Sync incremental changes
codegraph sync [path]

# Search symbols
codegraph query <search>

# Explore an area (symbols + call paths)
codegraph explore <query...>

# Single symbol details (source + caller/callee trail)
codegraph node <name>

# Call graph analysis
codegraph callers <symbol>    # who calls this?
codegraph callees <symbol>    # what does this call?

# Impact analysis
codegraph impact <symbol>     # what's affected if this changes?
codegraph affected <files...> # which tests are affected?

# Install MCP server into agents
codegraph install

# Upgrade
codegraph upgrade [version]
```

## Installed Via

```bash
npm install -g @colbymchenry/codegraph
```

## Data Location

- Local graph database: `~/.hermes/state/smallcode-codegraph/graph.db`

## Integration Notes

- MCP server auto-installable into Claude Code, Cursor, Codex CLI, OpenCode, Hermes Agent
- Background daemon mode for long-running indexing
- Lock file management for concurrent access safety
- Provides both CLI and MCP interface for agent/toolchain integration

## Relationship to Other Tools

| Dimension | CodeGraph | Understand-Anything |
|-----------|-----------|-------------------|
| Form | npm global + local graph.db | pnpm plugin + slash skills + JSON graph |
| Use | SmallCode execution-chain impact retrieval | Zhuque/Xuanwu codebase understanding |
| Data | `~/.hermes/state/smallcode-codegraph/graph.db` | `.understand-anything/knowledge-graph.json` |
| Role | Execution-time read-only backend | Research-time candidate context |
