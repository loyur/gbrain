# Skill 索引报告

- 生成时间: 2026-06-27T02:33:34+00:00
- 模式: **dry-run**
- skill 总数: 147 (active 50 / disabled 97)
- 分类分布: core=14  occasional=30  standby=103  cleanup=0
- 数据源: usage_file=True / state_db=ok (rows=447 ok=384 fail=63) / skill_lint=True

## 自动动作

- 建议 disable (active + 连续 3 期 unused + 非 pinned): 无
- 建议 enable (disabled + 90d 内有命中): 无
- 🗑️ 建议卸载清理 cleanup (unused + 闲置≥6期 + 低质量 + 无依赖; **只标记不执行**): 无

## 🟢 Core 常用 (14)

| skill | 综合 | 频率 | 质量 | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `hermes-routing-brain` | 392 | 372 | 66 | 52 | 52 | 52 | 0 | 2026-06-27 | active |
| `auto-evolution` | 246 | 218 | 95 | 30 | 30 | 30 | 0 | 2026-06-27 | active |
| `hermes-cron-ops` | 222 | 197 | 82 | 27 | 27 | 27 | 0 | 2026-06-27 | active |
| `hermes-agent` | 165 | 141 | 79 | 19 | 19 | 19 | 0 | 2026-06-25 | active |
| `hermes-cron-health-watcher` | 161 | 134 | 90 | 18 | 18 | 18 | 0 | 2026-06-27 | active |
| `hermes-multi-role-system` | 142 | 120 | 72 | 16 | 16 | 16 | 0 | 2026-06-27 | active |
| `rainevo` | 108 | 85 | 76 | 11 | 11 | 11 | 0 | 2026-06-26 | active |
| `news-data-ingest` | 106 | 78 | 95 | 10 | 10 | 10 | 0 | 2026-06-26 | active |
| `hermes-review-gate` | 92 | 64 | 92 | 8 | 8 | 8 | 0 | 2026-06-27 | active |
| `supremeformless-crawler-arch` | 75 | 50 | 84 | 6 | 6 | 6 | 0 | 2026-06-26 | active |
| `hermes-config-mgmt` | 65 | 43 | 72 | 5 | 5 | 5 | 0 | 2026-06-26 | active |
| `zai-coding-plan-ops` | 59 | 29 | 100 | 3 | 3 | 3 | 0 | 2026-06-26 | active |
| `unified-upgrader` | 58 | 29 | 95 | 3 | 3 | 3 | 0 | 2026-06-26 | active |
| `hermes-agent-skill-authoring` | 54 | 25 | 95 | 3 | 3 | 3 | 0 | 2026-06-18 | active |

## 🟡 Occasional 偶尔用 (30)

| skill | 综合 | 频率 | 质量 | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `coding-agent` | 52 | 22 | 100 | 2 | 2 | 2 | 0 | 2026-06-25 | active |
| `fxbaogao-research` | 52 | 22 | 100 | 2 | 2 | 2 | 0 | 2026-06-22 | active |
| `xunfei` | 52 | 22 | 100 | 2 | 2 | 2 | 0 | 2026-06-22 | active |
| `zsxq-topic` | 52 | 22 | 100 | 2 | 2 | 2 | 0 | 2026-06-26 | active |
| `skill-index` | 50 | 22 | 92 | 2 | 2 | 2 | 0 | 2026-06-23 | active |
| `github-code-review` | 49 | 22 | 90 | 2 | 2 | 2 | 0 | 2026-06-20 | active |
| `gbrain-embeddings` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-22 | active |
| `heartmula` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `ocr-and-documents` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-22 | active |
| `plan` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `smallcode` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `subagent-failure-recovery` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-23 | active |
| `understand-anything-candidate` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-25 | active |
| `xurl` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `youtube-content` | 45 | 15 | 100 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `codegraph` | 44 | 15 | 95 | 1 | 1 | 1 | 0 | 2026-06-25 | active |
| `macos-chrome-cdp` | 44 | 15 | 95 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `zsxq-shared` | 43 | 18 | 84 | 2 | 2 | 2 | 0 | 2026-06-18 | active |
| `hermes-memory-provider` | 42 | 15 | 90 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `pending-tree-rollup` | 42 | 15 | 90 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `routing-dispatch-preflight` | 42 | 15 | 90 | 1 | 1 | 1 | 0 | 2026-06-23 | active |
| `supremeformless` | 42 | 18 | 80 | 2 | 2 | 2 | 0 | 2026-06-17 | active |
| `hermes-self-rules-mutation` | 41 | 15 | 87 | 1 | 1 | 1 | 0 | 2026-06-27 | active |
| `codex` | 41 | 11 | 100 | 1 | 1 | 1 | 0 | 2026-06-12 | active |
| `obsidian` | 41 | 11 | 100 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `opencode` | 41 | 11 | 100 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `finance-stock-sweep` | 40 | 15 | 82 | 1 | 1 | 1 | 0 | 2026-06-24 | active |
| `qwen27b` | 40 | 11 | 95 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `requesting-code-review` | 40 | 11 | 95 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `kanban-orchestrator` | 38 | 11 | 90 | 1 | 1 | 1 | 0 | 2026-06-18 | active |

## ⚪ Standby 备用（含长期未用） (103)

| skill | 综合 | 频率 | 质量 | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `code-intelligence` | 38 | 8 | 100 | 0 | 0 | 0 | 0 | 2026-06-25 | active |
| `codebase-memory-mcp` | 38 | 8 | 100 | 0 | 0 | 0 | 0 | 2026-06-25 | active |
| `news-data-refine` | 38 | 8 | 100 | 0 | 0 | 0 | 0 | 2026-06-27 | active |
| `portfolio-accounting-rules` | 38 | 8 | 100 | 0 | 0 | 0 | 0 | 2026-06-25 | active |
| `zsxq-attachment-ingestion` | 38 | 8 | 100 | 0 | 0 | 0 | 0 | 2026-06-25 | active |
| `kanban-worker` | 34 | 4 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | active |
| `skillopt-workflow` | 32 | 3 | 95 | 0 | 0 | 0 | 0 | 2026-06-21 | disabled |
| `systematic-debugging` | 31 | 3 | 92 | 0 | 0 | 0 | 0 | 2026-06-23 | disabled |
| `agent-to-agent-network` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-11 | disabled |
| `architecture-diagram` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `autoskill` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-12 | disabled |
| `claude-design` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `dogfood` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-11 | disabled |
| `excalidraw` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `github-auth` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `nano-pdf` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `ponytail-lazy-dev` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `sketch` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `spike` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `test-driven-development` | 29 | -1 | 100 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `hermes-memory-provider-authoring` | 28 | 3 | 85 | 0 | 0 | 0 | 0 | 2026-06-20 | disabled |
| `credential-management` | 28 | -1 | 95 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `design-md` | 28 | -1 | 95 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `github-issues` | 28 | -1 | 95 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `powerpoint` | 28 | -1 | 95 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `debugging-tools` | 27 | -1 | 92 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `github-pr-workflow` | 26 | -1 | 90 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `macos-cleanup-external-tool` | 26 | -1 | 90 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `airtable` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `apple-notes` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `apple-reminders` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `ascii-art` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `ascii-video` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `baoyu-infographic` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `blogwatcher` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `codebase-memory-mcp-vs-understand-anything` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `findmy` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `gif-search` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `glm-mcp` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `huggingface-hub` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `imessage` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `jupyter-live-kernel` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-approval` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-attendance` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-calendar` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-contact` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-drive` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-event` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-im` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-markdown` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-okr` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-openapi-explorer` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-shared` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-sheets` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-task` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-vc` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-wiki` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-workflow-meeting-summary` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-workflow-standup-report` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `llama-cpp` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `macos-computer-use` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `manim-video` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `maps` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `notion` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `openhue` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `openrouter-wiki` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `perplexity-search` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `polymarket` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `pretext` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `rainevo-eval` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `reports` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `songsee` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `songwriting-and-ai-music` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `teams-meeting-pipeline` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `touchdesigner-mcp` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `yuanbao` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `zsxq-group` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `zsxq-note` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `zsxq-user` | 25 | -5 | 100 | 0 | 0 | 0 | 0 | - | disabled |
| `arxiv` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `himalaya` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `humanizer` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-skill-maker` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-slides` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-vc-agent` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `llm-wiki` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `popular-web-designs` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `serving-llms-vllm` | 24 | -5 | 95 | 0 | 0 | 0 | 0 | - | disabled |
| `github-repo-management` | 23 | -1 | 80 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `lark-whiteboard` | 23 | -5 | 92 | 0 | 0 | 0 | 0 | - | disabled |
| `google-workspace` | 22 | -5 | 90 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-mail` | 22 | -5 | 90 | 0 | 0 | 0 | 0 | - | disabled |
| `p5js` | 22 | -5 | 90 | 0 | 0 | 0 | 0 | - | disabled |
| `segment-anything-model` | 22 | -5 | 90 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-doc` | 21 | -5 | 87 | 0 | 0 | 0 | 0 | - | disabled |
| `notebooklm` | 21 | -5 | 87 | 0 | 0 | 0 | 0 | - | disabled |
| `comfyui` | 20 | -5 | 85 | 0 | 0 | 0 | 0 | - | disabled |
| `evaluating-llms-harness` | 20 | -5 | 85 | 0 | 0 | 0 | 0 | - | disabled |
| `audiocraft-audio-generation` | 19 | -5 | 80 | 0 | 0 | 0 | 0 | - | disabled |
| `research-paper-writing` | 19 | -5 | 80 | 0 | 0 | 0 | 0 | - | disabled |
| `weights-and-biases` | 19 | -5 | 80 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-minutes` | 13 | -5 | 60 | 0 | 0 | 0 | 0 | - | disabled |
| `lark-base` | 12 | -5 | 55 | 0 | 0 | 0 | 0 | - | disabled |

## 🗑️ Cleanup 建议卸载清理 (0)

_(无)_
