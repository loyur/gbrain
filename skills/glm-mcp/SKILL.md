---
name: glm-mcp
description: GLM Coding Plan MCP usage policy for Hermes; read-only external context via BigModel/Zhipu reader and search MCP services.
triggers:
  - GLM MCP
  - BigModel MCP
  - Zhipu MCP
  - 智谱 MCP
  - Coding Plan MCP
  - 网页读取 MCP
  - 联网搜索 MCP
---

# glm-mcp

Hermes uses GLM Coding Plan MCP services only as a read-only external-context layer.
They are not model providers, not memory storage, and not a replacement for local
repo tools.

## Active Servers

Configured in `config.yaml` and `profiles/xuanwu/config.yaml`:

- `glm-web-reader`: `https://open.bigmodel.cn/api/mcp/web_reader/mcp`
- `glm-web-search-prime`: `https://open.bigmodel.cn/api/mcp/web_search_prime/mcp`

Both use:

- `Authorization: Bearer ${GLM_API_KEY}`
- `connect_timeout: 30`
- `timeout: 120`

Expected Hermes tool names follow the native MCP prefix rule:

- `mcp_glm_web_reader_*`
- `mcp_glm_web_search_prime_*`

## Routing Policy

Use these MCP tools for:

- external documentation reading before implementation;
- current web information checks when freshness matters;
- Zhuque research briefs that need public-source evidence;
- Xuanwu Wiki compilation where a public source page must be parsed.

Do not use them for:

- local repo-contained tasks, where `rg` and filesystem reads are superior;
- Rainevo/GBrain long-term memory storage;
- high-frequency cron, bulk crawling, or unbounded source collection;
- credentials, private URLs, internal dashboards, trading operations, or other high-consequence data.

## Disabled Candidates

Keep disabled until separately approved and smoke-tested:

- `glm-zread`: `https://open.bigmodel.cn/api/mcp/zread/mcp`
- `glm-vision`: local `npx -y @z_ai/mcp-server@latest`

Reasoning:

- ZRead is useful for external GitHub repository research, but should not replace
  local source reads for the Hermes workspace.
- Vision is useful for screenshots and diagrams, but Hermes already has Browser
  and Computer Use paths; enable only for image-heavy workflows.

## Quota And Failure Handling

Official Coding Plan quota is shared across search, reader, and ZRead:

- Lite: 100 calls/month
- Pro: 1000 calls/month
- Max: 4000 calls/month

Vision uses the plan prompt resource pool. If an MCP call fails, times out, or
hits quota, fail open and continue with existing web/local tools. Do not retry in
tight loops.

## Source References

- https://docs.bigmodel.cn/cn/coding-plan/mcp/reader-mcp-server
- https://docs.bigmodel.cn/cn/coding-plan/mcp/search-mcp-server
- https://docs.bigmodel.cn/cn/coding-plan/mcp/zread-mcp-server
- https://docs.bigmodel.cn/cn/coding-plan/mcp/vision-mcp-server
