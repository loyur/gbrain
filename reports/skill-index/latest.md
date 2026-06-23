# Skill 索引报告

- 生成时间: 2026-06-23T01:14:50+00:00
- 模式: **apply**
- skill 总数: 145 (active 36 / disabled 109)
- 分类分布: core=12  occasional=22  standby=41  unused=70
- 数据源: usage_file=True / state_db=ok (rows=313 ok=268 fail=45)

## 自动动作

- **已执行 disable**: audiocraft-audio-generation, segment-anything-model, serving-llms-vllm, evaluating-llms-harness, macos-chrome-cdp, macos-cleanup-external-tool, skillopt-workflow, rainevo-eval, hermes-memory-provider-authoring, credential-management, pending-tree-rollup, test-driven-development, systematic-debugging, ponytail-lazy-dev, codegraph, debugging-tools, spike, smallcode, hermes-memory-provider, huggingface-hub, lark-mail, zsxq-group, lark-minutes, zsxq-user, understand-anything, perplexity-search, lark-openapi-explorer, lark-skill-maker, lark-calendar, lark-workflow-standup-report, lark-wiki, lark-markdown, lark-okr, autoskill, lark-doc, zsxq-note, lark-contact, understand-anything-candidate, lark-vc-agent, lark-vc, lark-drive, lark-workflow-meeting-summary, lark-event, lark-attendance, lark-shared, lark-base, lark-slides, lark-im, lark-sheets, lark-task, lark-whiteboard, lark-approval, github-auth, github-repo-management, github-pr-workflow, github-issues, training, excalidraw, claude-design, design-md, architecture-diagram, sketch, finance-stock-sweep, yuanbao, subagent-failure-recovery, glm-mcp, openrouter-wiki, notebooklm
- **已执行 enable**: 无

- 建议 disable (active + 连续 3 期 unused + 非 pinned): 无
- 建议 enable (disabled + 90d 内有命中): 无

## 🟢 Core 核心高频 (12)

| skill | score | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---|---|
| `hermes-routing-brain` | 323 | 45 | 45 | 45 | 0 | 2026-06-23 | active |
| `auto-evolution` | 169 | 23 | 23 | 23 | 0 | 2026-06-21 | active |
| `hermes-cron-ops` | 155 | 21 | 21 | 21 | 0 | 2026-06-23 | active |
| `hermes-cron-health-watcher` | 120 | 16 | 16 | 16 | 0 | 2026-06-23 | active |
| `hermes-agent` | 113 | 15 | 15 | 15 | 0 | 2026-06-20 | active |
| `hermes-multi-role-system` | 113 | 15 | 15 | 15 | 0 | 2026-06-23 | active |
| `news-data-ingest` | 57 | 7 | 7 | 7 | 0 | 2026-06-22 | active |
| `hermes-config-mgmt` | 43 | 5 | 5 | 5 | 0 | 2026-06-23 | active |
| `supremeformless-modules-operations` | 36 | 4 | 4 | 4 | 0 | 2026-06-22 | active |
| `hermes-agent-skill-authoring` | 29 | 3 | 3 | 3 | 0 | 2026-06-18 | active |
| `hermes-review-gate` | 29 | 3 | 3 | 3 | 0 | 2026-06-22 | active |
| `rainevo` | 29 | 3 | 3 | 3 | 0 | 2026-06-19 | active |

## 🟡 Occasional 偶尔使用 (22)

| skill | score | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---|---|
| `coding-agent` | 22 | 2 | 2 | 2 | 0 | 2026-06-18 | active |
| `fxbaogao-research` | 22 | 2 | 2 | 2 | 0 | 2026-06-22 | active |
| `github-code-review` | 22 | 2 | 2 | 2 | 0 | 2026-06-20 | active |
| `skill-index` | 22 | 2 | 2 | 2 | 0 | 2026-06-23 | active |
| `supremeformless` | 22 | 2 | 2 | 2 | 0 | 2026-06-17 | active |
| `supremeformless-crawler-arch` | 22 | 2 | 2 | 2 | 0 | 2026-06-22 | active |
| `unified-upgrader` | 22 | 2 | 2 | 2 | 0 | 2026-06-22 | active |
| `xunfei` | 22 | 2 | 2 | 2 | 0 | 2026-06-22 | active |
| `zsxq-shared` | 22 | 2 | 2 | 2 | 0 | 2026-06-18 | active |
| `gbrain-embeddings` | 15 | 1 | 1 | 1 | 0 | 2026-06-22 | active |
| `hermes-self-rules-mutation` | 15 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `image-vlm` | 15 | 1 | 1 | 1 | 0 | 2026-06-22 | active |
| `kanban-orchestrator` | 15 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `obsidian` | 15 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `ocr-and-documents` | 15 | 1 | 1 | 1 | 0 | 2026-06-22 | active |
| `opencode` | 15 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `qwen27b` | 15 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `requesting-code-review` | 15 | 1 | 1 | 1 | 0 | 2026-06-18 | active |
| `routing-dispatch-preflight` | 15 | 1 | 1 | 1 | 0 | 2026-06-23 | active |
| `codex` | 11 | 1 | 1 | 1 | 0 | 2026-06-12 | active |
| `supremeformless-xingxuan` | 11 | 1 | 1 | 1 | 0 | 2026-06-12 | active |
| `zsxq-topic` | 11 | 1 | 1 | 1 | 0 | 2026-06-12 | active |

## ⚪ Standby 待命保留 (41)

| skill | score | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---|---|
| `kanban-worker` | 8 | 0 | 0 | 0 | 0 | 2026-06-18 | active |
| `nano-pdf` | 3 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `powerpoint` | 3 | 0 | 0 | 0 | 0 | 2026-06-18 | disabled |
| `plan` | 0 | 0 | 0 | 0 | 0 | - | active |
| `agent-to-agent-network` | -1 | 0 | 0 | 0 | 0 | 2026-06-11 | disabled |
| `dogfood` | -1 | 0 | 0 | 0 | 0 | 2026-06-11 | disabled |
| `airtable` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `apple-notes` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `apple-reminders` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `arxiv` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `ascii-art` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `ascii-video` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `baoyu-infographic` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `blogwatcher` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `comfyui` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `findmy` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `gif-search` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `google-workspace` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `heartmula` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `himalaya` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `humanizer` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `imessage` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `jupyter-live-kernel` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `llama-cpp` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `llm-wiki` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `macos-computer-use` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `manim-video` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `maps` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `notion` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `openhue` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `p5js` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `polymarket` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `popular-web-designs` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `pretext` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `research-paper-writing` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `songsee` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `songwriting-and-ai-music` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `teams-meeting-pipeline` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `touchdesigner-mcp` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `weights-and-biases` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `xurl` | -5 | 0 | 0 | 0 | 0 | - | disabled |

## 🔴 Unused 长期未用 (70)

| skill | score | 30d | 90d | 365d | 连续unused | 最近活动 | 状态 |
|---|---:|---:|---:|---:|---:|---|---|
| `architecture-diagram` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `claude-design` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `credential-management` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `debugging-tools` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `design-md` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `excalidraw` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `finance-stock-sweep` | 8 | 0 | 0 | 0 | 9 | 2026-06-19 | disabled ⟶ disabled |
| `github-auth` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `github-issues` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `github-pr-workflow` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `github-repo-management` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `hermes-memory-provider` | 8 | 0 | 0 | 0 | 9 | 2026-06-20 | disabled ⟶ disabled |
| `hermes-memory-provider-authoring` | 8 | 0 | 0 | 0 | 9 | 2026-06-20 | disabled ⟶ disabled |
| `macos-chrome-cdp` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `macos-cleanup-external-tool` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `pending-tree-rollup` | 8 | 0 | 0 | 0 | 6 | 2026-06-23 | disabled ⟶ disabled |
| `ponytail-lazy-dev` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `sketch` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `skillopt-workflow` | 8 | 0 | 0 | 0 | 9 | 2026-06-21 | disabled ⟶ disabled |
| `spike` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `systematic-debugging` | 8 | 0 | 0 | 0 | 9 | 2026-06-23 | disabled ⟶ disabled |
| `test-driven-development` | 8 | 0 | 0 | 0 | 9 | 2026-06-18 | disabled ⟶ disabled |
| `autoskill` | 4 | 0 | 0 | 0 | 9 | 2026-06-12 | disabled ⟶ disabled |
| `audiocraft-audio-generation` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `codegraph` | 0 | 0 | 0 | 0 | 7 | - | disabled ⟶ disabled |
| `evaluating-llms-harness` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `glm-mcp` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `huggingface-hub` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-approval` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-attendance` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-base` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-calendar` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-contact` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-doc` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-drive` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-event` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-im` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-mail` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-markdown` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-minutes` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-okr` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-openapi-explorer` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-shared` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-sheets` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-skill-maker` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-slides` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-task` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-vc` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-vc-agent` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-whiteboard` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-wiki` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-workflow-meeting-summary` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `lark-workflow-standup-report` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `notebooklm` | 0 | 0 | 0 | 0 | 4 | - | disabled ⟶ disabled |
| `openrouter-wiki` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `perplexity-search` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `rainevo-eval` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `segment-anything-model` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `serving-llms-vllm` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `smallcode` | 0 | 0 | 0 | 0 | 7 | - | disabled ⟶ disabled |
| `subagent-failure-recovery` | 0 | 0 | 0 | 0 | 3 | - | disabled ⟶ disabled |
| `training` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `understand-anything` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `understand-anything-candidate` | 0 | 0 | 0 | 0 | 7 | - | disabled ⟶ disabled |
| `yuanbao` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `zsxq-group` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `zsxq-note` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `zsxq-user` | 0 | 0 | 0 | 0 | 9 | - | disabled ⟶ disabled |
| `reports` | -5 | 0 | 0 | 0 | 0 | - | disabled |
| `youtube-content` | -5 | 0 | 0 | 0 | 0 | - | disabled |
