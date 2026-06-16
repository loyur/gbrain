# Unified Upgrader Dry-Run Report

**Run ID**: 20260614_143304
**Timestamp**: 2026-06-14T14:33:04.680981+08:00
**Mode**: dry-run (no updates applied)

## Summary

| Metric | Count |
|---|---|
| Total components | 32 |
| Reported (dry-run) | 14 |
| Health-check only | 5 |
| Bundled (follows core) | 2 |
| Unknown / skipped | 11 |
| High-risk components | 16 |

## Component Details

| # | Name | Type | Source | Risk | Auto | Current | Latest | Status |
|---|---|---|---|---|---|---|---|---|
| 1 | hermes-agent-core | npm | hermes-cli | high | false | Hermes Agent v0.16.0 (2026.6.5)
Project: | 0.4.4 | dry-run-report |
| 2 | bundled-omlx | bundled | hermes-release | high | false | Hermes Agent v0.16.0 (2026.6.5)
Project: | 0.4.4 | bundled-follows-core |
| 3 | bundled-hermes-weixin | bundled | hermes-release | high | false | Hermes Agent v0.16.0 (2026.6.5)
Project: | 0.4.4 | bundled-follows-core |
| 4 | hermes-lark | npm | npm-registry | low | true | /opt/homebrew/lib
└── (empty) | unknown | dry-run-report |
| 5 | smallcode | npm | npm-registry | low | true | /opt/homebrew/lib
└── smallcode@1.6.0 | 1.6.0 | dry-run-report |
| 6 | codegraph | npm | npm-registry | low | true | /opt/homebrew/lib
└── @colbymchenry/code | 1.0.1 | dry-run-report |
| 7 | openai-codex-cli | npm | npm-registry | medium | false | /opt/homebrew/lib
└── @openai/codex@0.13 | 0.139.0 | dry-run-report |
| 8 | opencode | npm | npm-registry | low | true | /opt/homebrew/lib
└── opencode-ai@1.16.2 | 1.17.6 | dry-run-report |
| 9 | claude-code | npm | npm-registry | low | true | /opt/homebrew/lib
└── @anthropic-ai/clau | 2.1.177 | dry-run-report |
| 10 | antigravity-cli | npm | npm-registry | low | false | /opt/homebrew/lib
└── (empty) | 0.0.1 | dry-run-report |
| 11 | understand-anything-candidate | git | github | low | true | unknown | unknown | unknown |
| 12 | understand-anything-active | git | local-symlink | medium | false | unknown | unknown | unknown |
| 13 | rainevo-workspace | git | local-workspace | high | false | unknown | unknown | unknown |
| 14 | gbrain | bun-package | local-git | high | false | 0.42.23.0 | unknown | dry-run-report |
| 15 | llama-cpp | brew | homebrew | high | false | llama.cpp 9620 | unknown | dry-run-report |
| 16 | python | brew | homebrew | high | false | python@3.11 3.11.15_1
python@3.13 3.13.1 | python@3.11
python@3.13 | dry-run-report |
| 17 | nodejs | brew | homebrew | high | false | node 26.3.0 | unknown | dry-run-report |
| 18 | bun | brew | homebrew | high | false | 1.3.14 | unknown | dry-run-report |
| 19 | hermes-agent-venv | pip | uv | high | false | unknown | unknown | unknown |
| 20 | hermes-runtime-venv | pip | pip | medium | false | unknown | unknown | unknown |
| 21 | mlx-lm-venv | pip | pip | medium | false | unknown | unknown | unknown |
| 22 | omlx-venv | pip | pip-editable | high | false | unknown | unknown | unknown |
| 23 | cloakbrowser | vendored | local-cache | medium | false | unknown | 0.3.31 | skipped |
| 24 | gguf-qwen27b | artifact | huggingface | high | false | unknown | unknown | unknown |
| 25 | gguf-gemma12b | artifact | huggingface | high | false | unknown | unknown | unknown |
| 26 | gguf-gte-embedding | artifact | huggingface | high | false | unknown | unknown | unknown |
| 27 | rainevo-mcp-server | mcp | launchd | high | false | {
	"StandardOutPath" = "/Users/loyuruan/ | unknown | dry-run-report |
| 28 | zhipu-web-search-mcp | mcp-saas | remote-saas | low | false | unknown | n/a | health-only |
| 29 | zhipu-web-reader-mcp | mcp-saas | remote-saas | low | false | unknown | n/a | health-only |
| 30 | zsxq-lark-jiuyan-mcp | credential | external-credential | low | false | unknown | n/a | health-only |
| 31 | launchd-localmodel-plists | launchd | local-config | high | false | unknown | n/a | health-only |
| 32 | codex-cli-launchd-autoupdate | launchd | user-launchd | medium | false | unknown | n/a | health-only |

## High-Risk Components (auto_update: false)

- **hermes-agent-core** (npm/hermes-cli): current=Hermes Agent v0.16.0 (2026.6.5)
Project: /Users/lo, status=dry-run-report
  - Note: Hermes 核心；默认 dry_run_only；更新前备份；最后更新；更新后 doctor+status
- **bundled-omlx** (bundled/hermes-release): current=Hermes Agent v0.16.0 (2026.6.5)
Project: /Users/lo, status=bundled-follows-core
  - Note: Bundled plugin；版本随 Hermes core；不独立升级
- **bundled-hermes-weixin** (bundled/hermes-release): current=Hermes Agent v0.16.0 (2026.6.5)
Project: /Users/lo, status=bundled-follows-core
  - Note: Bundled plugin；版本随 Hermes core；不独立升级
- **rainevo-workspace** (git/local-workspace): current=unknown, status=unknown
  - Note: ~/.hermes 主工作区；含 rainevo/SupremeFormless/omlx forks；脏工作区阻塞
- **gbrain** (bun-package/local-git): current=0.42.23.0, status=dry-run-report
  - Note: GBrain package in skills/rainevo/gbrain/
- **llama-cpp** (brew/homebrew): current=llama.cpp 9620, status=dry-run-report
  - Note: ABI 变更可能影响 GGUF 加载；升级后逐模型 smoke（qwen/gemma/gte）
- **python** (brew/homebrew): current=python@3.11 3.11.15_1
python@3.13 3.13.12_1, status=dry-run-report
  - Note: 不自动升级；只健康检查
- **nodejs** (brew/homebrew): current=node 26.3.0, status=dry-run-report
  - Note: 不自动升级；只健康检查
- **bun** (brew/homebrew): current=1.3.14, status=dry-run-report
  - Note: 不自动升级；只健康检查
- **hermes-agent-venv** (pip/uv): current=unknown, status=unknown
  - Note: hermes-agent/.venv；默认 dry_run_only
- **omlx-venv** (pip/pip-editable): current=unknown, status=unknown
  - Note: Editable install; source in _forks/omlx; 随 Hermes 升级
- **gguf-qwen27b** (artifact/huggingface): current=unknown, status=unknown
  - Note: 大文件；.new 下载 + sha256 验证 + atomic rename
- **gguf-gemma12b** (artifact/huggingface): current=unknown, status=unknown
  - Note: 大文件；atomic swap
- **gguf-gte-embedding** (artifact/huggingface): current=unknown, status=unknown
  - Note: 嵌入模型；大文件
- **rainevo-mcp-server** (mcp/launchd): current={
	"StandardOutPath" = "/Users/loyuruan/.gbrain/gb, status=dry-run-report
  - Note: launchd com.gbrain.mcp
- **launchd-localmodel-plists** (launchd/local-config): current=unknown, status=health-only
  - Note: ~/.hermes/config/launch_agents/ 下的 plist

---
*Generated by unified-upgrader dry-run. No updates were applied.*