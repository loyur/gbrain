---
name: localmodel
description: Manage and invoke Hermes local models as on-demand modules, including training plans and trained runtime models.
triggers:
  - "localmodel"
  - "本地模型"
  - "模型训练"
  - "按需调用模型"
  - "8B 预处理"
---

# localmodel

`localmodel` is the unified skill for local model work. It absorbs the active
`model-tuning` scope and separates it into two modules:

| Module | Scope | Entry |
|---|---|---|
| `training/` | datasets, adapters, gates, promotion policy, and model iteration plans | `skills/localmodel/training/SKILL.md` |
| `runtime/` | trained/on-demand local model calls for production tasks | `skills/localmodel/runtime/SKILL.md` |

Use this skill instead of adding new model-specific top-level skills.

## Current Runtime Modules

| Model module | Purpose | Runtime | Default call |
|---|---|---|---|
| `crawler-8b` | SupremeFormless crawler/news preprocessing; strict JSON metadata | MLX, production path | `python3 -m skills.localmodel.cli run crawler-8b --title ... --content ...` |
| `crawler-8b-omlx` | Canary route for the same crawler/news preprocessing worker after fusing the v11 adapter | oMLX, disabled until fused model exists | `python3 -m skills.localmodel.cli run crawler-8b-omlx --title ... --content ...` |
| `xuanwu-qwen36-27b-mtp` | Read-only 27B helper for log summaries, commit summaries, simple routing, JSON repair, and Wiki/news prechecks | oMLX, Qwen3.6 27B OptiQ 4bit, native MTP, 64k context | `python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode log-summary --text ...` |
| `smallcode-qwen36-27b-mtp` | Qingshe SmallCode model for low/medium repo-contained tasks | llama.cpp, Qwen3.6 27B Q4_K_M, Native MTP, 64k context, 8192 output tokens, 15m idle TTL | `python3 scripts/smallcode_local_exec.py --tier medium --prompt ...` |
| `smallcode-gemma4-12b-llama` | Qingshe fallback SmallCode model for simple/simple-code tasks | llama.cpp, Gemma 4 12B Q4_K_M + Q8_0 MTP drafter, 64k context, 8192 output tokens, 5m idle TTL | `python3 scripts/smallcode_local_exec.py --tier simple --prompt ...` |
| `gemma4-12b-sidecar` | Low-risk read-only sidecar for daily boundary probes, log triage candidates, simple canary checks, and autoresearch candidate generation | llama.cpp, Gemma 4 12B Q4_K_M + Q8_0 MTP drafter, 64k context, 5m idle TTL | `python3 -m skills.localmodel.cli run gemma4-12b-sidecar --mode log-summary --text ...` |
| `image-vlm` / `gemma4-e4b-vlm` | Local image/OCR understanding for crawlers, screenshots, and extracted document frames | oMLX, Gemma 4 E4B VLM, 32k context, 30m idle TTL | `python3 -m skills.localmodel.cli run image-vlm --image ...` |
| `omlx-embedding` | Hermes/Rainevo local embedding endpoint | oMLX, GTE-Qwen2 1536 dimensions, pinned resident | `hermes infer embedding create --provider omlx --model llama.cpp/hermes-embedding-gte-qwen2-1.5b-1536 --text ... --json` |
| `openrouter` | OpenRouter remote model for Wiki preflight/draft compilation and text tasks; Nemotron 3 Super 120B A12B MoE, 1M context, free tier | OpenRouter API, text-only | `python3 -m skills.localmodel.cli run openrouter --mode wiki-simple-draft --title ... --text ...` |

## Placement Inventory

角色路由模型直接写入 `~/.hermes/config.yaml` 的 agent/provider 路由；按任务调用的能力保留为 `localmodel` 独立模块，不作为角色主模型。

| Local model | Placement | Owner / caller | Keep reason |
|---|---|---|---|
| `qwen27b` | Role route | `qingshe` primary via `smallcode-local/qwen27b` | 青蛇 27B 中低难度执行主模型；必须通过 SmallCode + CodeGraph，失败或越界升级青龙。 |
| `gemma12b` | Role fallback | `qingshe` fallback via `smallcode-llama/gemma12b` | 青蛇 12B 低成本 simple/simple-code fallback；底层为 llama.cpp MTP，必须通过 SmallCode + CodeGraph。 |
| `qwen27b` | Shared weights, separated providers | `qingshe` via `smallcode-local`; read-only helpers via `localmodel-local` | 同一套 27B MTP 权重按 provider 区分青蛇执行和只读预处理；不进入玄武正式编译 fallback。 |
| `crawler-8b` | Independent `localmodel` module | SupremeFormless crawler/news preprocessors | 生产爬虫严格 JSON 元数据预处理；不作为角色模型。 |
| `hermes-crawler-8b` | Independent canary module | `crawler-8b-omlx` canary only | 8B adapter fuse 后灰度验证；未晋级前不承接生产。 |
| `gemma12b` | Independent sidecar module and Qingshe SmallCode route | 12B daily probes / autoresearch candidate generation / Qingshe simple tiers | 只读 sidecar 仍只作候选；独立 `smallcode-gemma4-12b-llama` 路由承接青蛇低端写链，不作为主会话、正式 review 或 commit authority。 |
| `hermes-gemma4-e4b` | Independent `localmodel` module | `image-vlm` OCR/VLM callers | 图片、截图、PDF/image frame 本地识别；不作为角色模型。 |
| `hermes-embedding-gte-qwen2-1.5b-1536` | Independent infrastructure module | Hermes/Rainevo embedding calls | 本地 embedding 能力；不参与角色对话和每周模型迭代。 |
| `openrouter` (nvidia/nemotron-3-super-120b-a12b:free) | Independent remote `localmodel` module | OpenRouter remote Wiki preflight/draft and text tasks | 远程免费模型，用作讯飞(medium-tier)Wiki 编译的替代/分担路由；text-only，不走 VLM。 |

## Wiki Compile Routing

`scripts/wiki_orphans/batch_compile.py --model auto` is the default cloud route
for orphan Wiki compilation. Xuanwu formal compile/fallback stays on cloud
models; local 27B only produces explicit preflight or simple draft artifacts.

| Batch | Route |
|---|---|
| `stock` | `mimo/mimo-v2.5` -> `unicom-cloud/DeepSeek-V4-Flash` -> `minimax/MiniMax-M3` -> `deepseek/deepseek-v4-flash` |
| `sector` / `strategy` / `all` | `mimo/mimo-v2.5` -> `unicom-cloud/DeepSeek-V4-Flash` -> `minimax/MiniMax-M3` -> `deepseek/deepseek-v4-flash` |

`crawler-8b` remains a preprocessing/metadata worker. Do not use it as a Wiki
body compiler.

## Launchd Service Lifecycle Policy

Hermes localmodel services run via launchd agents under `config/launch_agents/`. Two lifecycle classes:

| Service | Port | Lifecycle | Rationale |
|---|---|---|---|
| `llama-embedding` | 18086 | **常驻** — `KeepAlive=true`, `RunAtLoad=true` | Embedding is infrastructure; must always be available |
| `llama-embedding-proxy` | 18088 | **常驻** — `KeepAlive=true`, `RunAtLoad=true` | Proxies embedding requests; must match upstream |
| `llama-27b` (Qwen 27B) | 18085 | **按需** — `KeepAlive=false`, `RunAtLoad=false`, `--sleep-idle-seconds 300` | Heavy GPU model; auto-stops after 5 min idle, auto-starts via `llama_task_helper._ensure_server()` on demand |
| `llama-12b` / `gemma4-12b-sidecar` | varies | **按需** — same pattern as 27b | Lighter model but same on-demand principle |

**Pitfall**: Do NOT set `KeepAlive=true` on 27b/12b inference services. They consume significant RAM/GPU. The `--sleep-idle-seconds 300` flag handles graceful auto-shutdown, and `_ensure_server()` in `llama_task_helper.py` handles on-demand startup via `scripts/localmodel_start_llama.sh`.

**Start/stop**: `scripts/localmodel_start_llama.sh {start|chat|embedding|stop|stop-chat|stop-embedding}`

**Review gate note**: Changing 27b plist `KeepAlive` from `true→false` triggers a false-positive "regression" finding. This is expected — the on-demand design is intentional. Override and commit when the change is correct per the policy above.

## Ollama Model Operations

Ollama 模型管理（GGUF 导入、Modelfile 编写、Gemma 模板修复）见 `references/ollama-gguf-import.md`。

关键注意事项：
- Ollama `create` 不支持可靠的 heredoc 输入，始终使用 `-f <Modelfile>` 文件方式
- Gemma 4 系列模型必须在 Modelfile 中显式提供 TEMPLATE，否则返回空 content
- 验证使用 `/v1/chat/completions` endpoint（`/api/generate` 可能因 TEMPLATE 不匹配返回空）
- **模型默认按需加载，不要常驻。** Ollama 推理模型默认 5 分钟无请求自动卸载（无需额外配置，Modelfile 中不设 `keep_alive`）。**只有 embedding 模型需要常驻**（`keep_alive: -1` 或启动时预加载）。不设 `keep_alive: -1` 到非 embedding 模型。不写常驻策略到 Modelfile。

## Common Pitfalls

1. **27b/12b 是按需服务，不是常驻** — `llama-27b`（port 18085）的 plist 设 `KeepAlive=false` + `RunAtLoad=false`，依赖 `--sleep-idle-seconds 300` 自动停和 `llama_task_helper._ensure_server()` 按需拉起。如果模型 GGUF 被移动、`llama-server` 未安装、或 `_ensure_server` 找不到启动脚本，青蛇任务会 fallback。检查方法：

    ```bash
    # 确保模型文件存在
    ls -lh /Users/loyuruan/.hermes/models/gguf/qwen3.6-27b-mtp/Qwen3.6-27B-Q4_K_M.gguf
    # 确保 llama-server 可用
    which llama-server
    # 手动启动测试
    bash ~/.hermes/scripts/localmodel_start_llama.sh chat
    # 验证
    curl -s http://127.0.0.1:18085/v1/models
    ```

**【注意】** review gate 看到 27b plist 改回 `KeepAlive=false` 会误报 "regression"。这是按需设计的预期行为——忽略该 finding 即可。

2. **模型 GGUF 文件移动后 launchd 启动失败** — plist 中 `ProgramArguments` 的 `-m` 路径是绝对路径。移动模型后需要更新 plist 并 `launchctl bootout/bootstrap` 重新注册。`launchctl` 在文件不存在时静默失败。

- Keep `crawler-8b` as the active production preprocessing worker. Do not mix
  main-session, Rainevo, or Wiki training data into it. `crawler-8b-omlx`
  is a canary-only migration route and must not receive production crawler
  traffic until the fused model passes the existing 8B preprocess gates.
- Use `xuanwu-qwen36-27b-mtp` for read-only prechecks: `log-summary`,
  `commit-summary`, `simple-exec`, `generic`, and lightweight `wiki-news`.
- Prefer cloud models before local helpers for heavyweight Wiki/news
  classification, large-log compression, large-diff prescan, commit-summary, or
  Qinglong high-difficulty cloud execution drafts.
  Do not invoke it for direct execution, secrets, permissions, database
  migrations, destructive cleanup, or final review gates.
- Use `xuanwu-qwen36-27b-mtp --mode simple-exec` to classify whether a small task is
  eligible for a future local restricted-execution trial. It still does not
  execute commands; it emits the allowed actions, forbidden actions,
  verification, Baihu review requirement, and Qinglong commit handoff
  requirement.
- Use `gemma4-12b-sidecar` as a read-only helper only for daily probes,
  autoresearch candidate generation, log triage, and simple canary evidence.
  Qingshe's primary writable path is the separate 27B `smallcode-qwen36-27b-mtp`
  role route through SmallCode isolated worktrees; 12B remains fallback/canary.
  Neither path is a
  main-session model, final router, final review, or commit authority.
- Prefer `keep_alive=0` or equivalent for heavyweight runtime helpers unless a
  task explicitly needs a warm batch run.
- Hermes's built-in `local` embedding backend depends on `node-llama-cpp`.
  Keep it disabled after the oMLX migration. Use the `omlx` embedding provider
  directly against the oMLX OpenAI-compatible `/v1/embeddings` endpoint.
- Promotion still requires gates and evidence in `reports/model_tuning/`.
- Model routing truth remains in `~/.hermes/config.yaml`; this skill is an
  invocation and governance surface, not a second routing source of truth.

## Task Chain Placement

| Chain | First local model | Escalation | Boundary |
|---|---|---|---|
| SupremeFormless content crawlers | `crawler-8b` | `crawler-8b-omlx` only for canary after adapter fuse | Extract strict JSON metadata before database writes. |
| Routine logs / commit context / small diffs | `xuanwu-qwen36-27b-mtp` | Remote model if large or low confidence | Read-only compression and risk candidates. |
| Wiki raw/news precheck | `xuanwu-qwen36-27b-mtp` | Cloud model for long raw, multi-symbol, low confidence, or health scans | Candidate routing only; not final Wiki writing. |
| Daily info summary | `xuanwu-qwen36-27b-mtp` | Xuanwu/cloud model consumes triage only after deterministic pack generation | `scripts/daily_info_preprocess.py --localmodel-triage` writes `local27b_triage.json` as candidate themes/evidence/routing notes. |
| Daily localmodel boundary probe | `gemma4-12b-sidecar` | `smallcode-gemma4-12b-llama` remains Qingshe's low-cost fallback route; review gates remain authoritative | `scripts/localmodel_gemma12b_daily_probe.py` writes evidence under `reports/model-tests/`; advisory only. |
| Autoresearch candidate generation | `gemma4-12b-sidecar` for low-cost first-pass ideas | 27B/cloud models for validation, implementation planning, and review gates | Generates bounded hypotheses and smoke evidence; no direct writes or commits. |
| Rainevo compile fallback | none | `mimo/mimo-v2.5` -> `unicom-cloud/DeepSeek-V4-Flash` -> `minimax/MiniMax-M3` | Formal Xuanwu compile uses cloud fallback only; local 27B may produce preflight/simple draft context before compile. |
| Wiki medium-tier compile | `openrouter` | Xunfei Astron Code primary; OpenRouter Nemotron Super fallback/alternative | OpenRouter 免费远程 120B MoE 模型可替代讯飞处理 medium 级 Wiki 编译，减少讯飞 API 调用量。 |
| Qingshe local execution | `smallcode-qwen36-27b-mtp` for low/medium repo-contained tasks | Qinglong MiniMax-M3 cloud on first local failure, boundary overflow, or external-side-effect work | Runs in isolated git worktree with CodeGraph and optional Understand-Anything context. |
| Review / commit gate | `xuanwu-qwen36-27b-mtp` for commit summary/review prescan | Cloud model if low confidence | Advisory pre-scan only; formal gate remains authoritative. |
| SmallCode local execution | `smallcode_local_exec.py --tier simple|simple-code|medium` (`qwen27b`) | 12B is fallback/canary; Qinglong MiniMax-M3 handles high difficulty | Runs in isolated git worktree; applies only validated allowlisted diffs; tier models cannot be overridden to Xuanwu or unrelated remote fallbacks. |
| Qingshe restricted execution | `qwen27b` through SmallCode simple/simple-code/medium tiers | Qinglong MiniMax-M3 on first local failure or boundary overflow | Handles low/medium bounded tasks; never owns high-risk restart, migration, secrets, provider changes, or external-side-effect work. |

## CLI

```bash
python3 -m skills.localmodel.cli list
python3 scripts/localmodel_assist.py --task log --file /tmp/run.log
python3 scripts/localmodel_assist.py --task review --file /tmp/diff.txt
python3 scripts/localmodel_assist.py --task commit --text "变更上下文"
python3 scripts/localmodel_assist.py --task simple --text "错峰 cron 分钟"
python3 scripts/localmodel_assist.py --task crawler-news --title "标题" --text "正文"
python3 scripts/localmodel_assist.py --task wiki-draft --title "标题" --file raw.md
python3 -m skills.localmodel.cli run crawler-8b --title "标题" --content "正文"
scripts/localmodel_prepare_crawler8b_omlx.sh dry-run
python3 -m skills.localmodel.cli run crawler-8b-omlx --title "标题" --content "正文"
python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode wiki-news --title "标题" --text "正文"
python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode wiki-simple-draft --title "标题" --file raw.md
python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode log-summary --text "日志/Diff摘要"
python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode commit-summary --text "变更提交上下文"
python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode qinglong-plan --file /tmp/task.txt
python3 -m skills.localmodel.cli run xuanwu-qwen36-27b-mtp --mode simple-exec --text "B2 错峰调度"
python3 -m skills.localmodel.cli run gemma4-12b-sidecar --mode log-summary --text "短日志"
python3 scripts/localmodel_gemma12b_daily_probe.py --skip-smallcode
python3 scripts/daily_info_preprocess.py --window evening --localmodel-triage
python3 scripts/smallcode_local_exec.py --tier simple --prompt "单文件配置小改"
python3 scripts/smallcode_local_exec.py --tier simple-code --prompt "单文件代码小改"
python3 scripts/smallcode_local_exec.py --tier medium --prompt "小型脚本修复"
python3 scripts/smallcode_local_exec.py --tier medium --prompt "小型脚本修复" --apply --confirm-apply
python3 -m py_compile <changed.py> && scripts/review_gate.sh
python3 scripts/localmodel_embedding_health.py --json
# OpenRouter remote model
python3 -m skills.localmodel.cli run openrouter --mode wiki-news --title "标题" --text "正文"
python3 -m skills.localmodel.cli run openrouter --mode wiki-simple-draft --title "标题" --file raw.md
python3 -m skills.localmodel.cli run openrouter --mode wiki-health --text "体检数据"
python3 -m skills.localmodel.cli run openrouter --mode log-summary --text "日志摘要"
python3 -m skills.localmodel.cli run openrouter --mode commit-summary --text "变更提交上下文"
```

`xuanwu-qwen36-27b-mtp` 支持模式与输出字段：

| 模式 | 输入 | 输出 |
|---|---|---|
| `log-summary` | `--text`/`--file` | `summary`, `key_findings`, `risk_points`, `open_questions`, `change_impact`, `suggested_next_actions`, `confidence` |
| `wiki-news` | `--title` + `--text`/`--file` | `symbols`, `industries`, `themes`, `summary`, `evidence`, `routing_notes`, `risks`, `confidence` |
| `wiki-health` | `--text`/`--file` | `issues`, `stale_candidates`, `duplicate_candidates`, `orphan_candidates`, `evidence`, `confidence` |
| `wiki-simple-draft` | `--title` + `--text`/`--file` | `title`, `source_anchors`, `current_findings`, `timeline`, `open_questions`, `draft_markdown`, `confidence` |
| `qinglong-plan` | `--file` 或 `--text` | `plan`, `risk_points`, `verification`, `forbidden_actions`, `commit_scope`, `confidence` |
| `review-prescan` | `--text`/`--file` | `findings`, `risk_level`, `evidence`, `suggested_checks`, `confidence` |
| `simple-exec` | `--text`/`--file` | `eligible`, `tier`, `allowed_actions`, `forbidden_actions`, `target_files`, `max_files`, `max_diff_lines`, `verification`, `baihu_review_required`, `baihu_commit_allowed`, `qinglong_commit_required`, `rationale` |
| `commit-summary` | `--text`/`--file` | `file_changes`, `impacted_domains`, `risk_level`, `regression_risk`, `verification_plan`, `suggested_blockers`, `confidence` |
| `generic` | `--text`/`--file` | `summary`, `candidates`, `risks`, `evidence`, `confidence` |
