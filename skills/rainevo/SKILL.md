---
name: rainevo
description: >-
  Use when handling Hermes long-term memory, recall/query/facts,
  Wiki raw→compiled→index workflows, knowledge evolution, memory crystallization,
  quality gates, conservative healing, or the unified memory/evolution/knowledge-base
  operating layer.
triggers:
  - "rainevo"
  - "memory"
  - "Wiki 编译"
  - "主动召回"
  - "recall eval"
  - "生命周期治理"
  - "实体关系清单"
  - "知识进化"
  - "记忆系统"
  - "知识库"
  - "agent ops"
  - "cron 自愈"
  - "系统运维巡检"
---

# rainevo

Rainevo is the unified operating layer for memory, evolution, and the knowledge base.
Operationally, Rainevo is GBrain plus the local LLM Wiki system: GBrain is the
retrieval, graph, and MCP substrate; the Wiki raw -> compiled -> index workflow
is the canonical source and curation layer.

## System Boundary

- `rainevo` is the canonical user-facing skill, CLI, and routing name.
- The canonical GBrain runtime entry is `skills/rainevo/scripts/gbrain_exec.sh`.
  It runs the source CLI by default so bundled schema-pack assets resolve
  correctly; use `GBRAIN_USE_COMPILED=1` only after verifying
  `gbrain_exec.sh schema active`.
- Every functional surface lives in an independent Rainevo module; do not create a new top-level skill for Rainevo subdomains.
- Existing legacy data may remain in archived reports for provenance, but runtime docs, prompts, routes, and commands should use Rainevo naming.
- Legacy memory-core remains retired; do not re-enable `memorySearch`, `memoryFlush`, or memory-core plugin discovery.
- Workspace orientation and canonical storage paths are documented in `docs/hermes_workspace_layout.md`.

## Dual Vault Model（macraw / macwiki）

知识库采用双 vault 模型，物理位置均在 `skills/rainevo/memory/`：

| Vault | 定位 | 性质 | 版本控制 |
|---|---|---|---|
| `macraw/` | **原始文档库** | 未经编译的原始素材（采集稿、session 日志、研报原文等） | 无 git（纯本地素材） |
| `macwiki/` | **LLM 编译后的知识库** | 由 raw 经 LLM 编译产出，**人机共读**的 Obsidian vault | 有 git（版本跟踪，含 frontmatter/结构化） |

核心约束：
- **macraw 是原料，macwiki 是成品**。raw 不得写入 macwiki，compiled 不得写入 macraw。
- **目录冻结**：未经主公授权，不得在任一 vault 新增/删除/改名域或板块目录。板块权威清单见各域 `index.md`。
- **LLM 归类**：后续新增内容由 LLM 判断归入现有板块，不得自行新建目录。

## Module Layout

| Module | Scope |
|---|---|
| `core/` | Shared paths, runtime helpers, LLM/config adapters, and context utilities. |
| `memory/` | Durable memory models, recall/index storage, wiki-backed memory data. |
| `wiki_manager/` | WikiOps module for compile, quality gate, consistency checks, pipeline, and compiled-page policy. Module docs live in `wiki_manager/README.md`; its `SKILL.md` is only a compatibility pointer. |
| `heal/` | Conservative cron, system, and Wiki healing entry points. |
| `agent_ops/` | Cross-Agent ops orchestration, interface contracts, checklists, and ops diagnostics. |
| `scripts/` | Rainevo command implementations for wiki, index, active recall, eval, governance, audit, and migration helpers. |
| `sag_retrieval/` | SAG 三阶段多跳检索子模块。通过 gbrain CLI 封装模拟多跳语义。纯 Python 模块，可被 import 或 CLI 调用。入口：`build_sag_arm()` 异步函数 + `python3 -m skills.rainevo.sag_retrieval.cli`。设计文档：`docs/sag-multi-hop-retrieval-rainbow.md`。测试用 `MagicMock(spec=GbrainClient)` 模式见 `references/sag-testing-patterns.md`。 |

## Routing

| Intent | Canonical entry |
|---|---|
| Recall/search remembered knowledge | `python3 -m skills.rainevo.cli recall "<query>"` |
| Write operational memory | `python3 -m skills.rainevo.cli write ...` |
| Crystallize verified task conclusions | `python3 -m skills.rainevo.cli crystallize ...` |
| Compile/manage Wiki raw→compiled | `python3 -m skills.rainevo.cli wiki ...` |
| Quality gate / check / heal Wiki | `python3 -m skills.rainevo.cli quality ...` |
| Run cron self-heal | `python3 -m skills.rainevo.cli heal cron` |
| Run system self-heal | `python3 -m skills.rainevo.cli heal system` |
| Index compiled Wiki to Rainevo memory | `python3 -m skills.rainevo.cli index ...` |
| SAG multi-hop retrieval (Python API) | `await build_sag_arm("query", opts=SagOpts())` |
| SAG multi-hop retrieval (CLI) | `python3 -m skills.rainevo.sag_retrieval.cli "query" --json` |
| Cleanup raw/state/index after compiled deletion | `python3 skills/rainevo/scripts/wiki.py cleanup-orphans --domain finance --dry-run` |
| Discover gaps/stale knowledge | `python3 -m skills.rainevo.cli evolve audit ...` |
| Build dispatch seed with active recall | `python3 -m skills.rainevo.cli evolve seed --task "<task>"` |
| Run bounded active recall directly | `python3 -m skills.rainevo.cli evolve active-recall --task "<task>" --json` |
| Run recall regression cases | `python3 -m skills.rainevo.cli evolve recall-eval --cases tests/fixtures/rainevo_recall_cases.jsonl --json` |
| Build entity/relation manifest | `python3 -m skills.rainevo.cli evolve manifest --domain all --scope all` |
| Build lifecycle governance report | `python3 -m skills.rainevo.cli evolve lifecycle --domain all --write-report --json` |
| Cross-Agent ops interface/checklist/doctor | `python3 -m skills.rainevo.cli ops ...` |
| Health and integration diagnosis | `python3 -m skills.rainevo.cli doctor` |

## Active Context and Governance

- `evolve seed` includes bounded/fail-open active recall by default; use `--no-active-recall` only when dispatch must avoid recall latency entirely.
- `evolve active-recall` builds a compact query plan from the task and optional `--query` hints, then queries Rainevo memory with a timeout. Missing indexes or timeouts must fail open.
- `evolve recall-eval` runs JSONL regression cases. Keep `tests/fixtures/rainevo_recall_cases.jsonl` at 20+ cases so recall quality has a stable floor.
- `evolve manifest` writes `state/rainevo/entity_manifest.json` from existing raw/compiled Markdown, frontmatter, headings, wikilinks, and provenance. It is a governance index, not a canonical knowledge page.
- `evolve lifecycle` reads the manifest plus compiled-state metadata and writes `state/rainevo/lifecycle_report_latest.json`. It reports candidates only; it must not delete, archive, or rewrite Wiki content.
- `dispatch_seed.py` may surface lifecycle candidates from the latest report. Treat those as review prompts, not automatic cleanup instructions.

## WeChat and Article Intake

- 微信入站内容（链接/文档/音频）已由 `wiki_manager/weixin_intake.py` 实现自动入库，经 `weixin_intake_adapter.py` 旁路接入 `gateway/platforms/weixin.py` 消息入口（fire-and-forget，绝不阻塞微信主消息流）。收到的内容自动提取文本 → 智能分类（`_classify_content`）→ 写入 `macraw/<domain>/raw/<category>/` → 触发编译 → 索引到 Rainevo 记忆。
- 三类输入处理：**链接**（从消息文本正则提取 URL → GLM web-reader / httpx 抓正文）；**文档**（.docx/.pdf/.xlsx/.txt → 复用 ingest.py 提取器）；**音频**（.mp3/.m4a/.wav 直接转写，.silk 先经 ffmpeg 转 wav → `transcription_tools.transcribe_audio`）。
- 开关与白名单（`.env`）：`WEIXIN_INTAKE_ENABLED=1`（总开关，默认开）；`WEIXIN_INTAKE_WHITELIST_ONLY=1`（仅处理 `pairing/weixin-approved.json` 白名单内的 chat/sender，默认开）；`WEIXIN_INTAKE_COMPILE=1`（入库后自动触发编译，默认开）。白名单为空时全部拒绝（安全默认）。
- 去重基于内容 hash（frontmatter `content_hash` 字段），同 URL/同文件不重复入库。
- 手动测试入口：`python3 -m skills.rainevo.wiki_manager.weixin_intake <url>` 或 `--file <path>` / `--text <带URL的文本>`。
- Crawled article HTML lives under `data/wechat_articles/`; use those as the raw source for manual ingestion.
- Use `--compile --index` only when the article should enter the Wiki raw→compiled→memory path.
- Prefer the canonical Rainevo index route after compilation: `python3 -m skills.rainevo.cli index --domain <domain> --incremental`.
- For a single target article compile, create a bounded compile plan with `wiki compile --plan-only --run-id <id> --since <ISO8601>`, verify the plan contains only the intended raw file, then resume with `--max-jobs 1`.

## codebase-memory-mcp Context

Rainevo recall may reference `codebase-memory-mcp` indexed knowledge graph as
candidate architecture context when a repository has been mapped. Treat that
graph as an auxiliary index only: verify important claims against source files
or compiled Wiki pages before crystallizing knowledge.

## Write Policy

- Ephemeral notes stay local to the task; do not force every observation into long-term memory.
- Verified operational conclusions go through `crystallize`, which writes the fusion queue.
- Direct memory writes go through `write`, which uses the Rainevo fusion path.
- External or raw source material goes into Wiki `raw/`; structured human-readable knowledge is compiled to Wiki `compiled/` and then indexed into Rainevo memory.
- Never use `compiled/` as a source for fusion writes; it is an output layer.
- Governance outputs under `state/rainevo/` are derived indexes/reports. Do not commit them unless a task explicitly asks for state artifacts.
- If a compiled Wiki page is deleted from Obsidian, run `python3 skills/rainevo/scripts/wiki.py cleanup-orphans --domain finance --dry-run` to list the matching raw/state/gbrain cleanup plan, then rerun with `--apply` to delete the raw file, remove the compiled_state record, and soft-delete the gbrain index page.
- `note/` 目录为主公个人笔记，视为 raw 级别，不纳入自动编译流水线；编译时人工触发、手工提取关键知识合并到对应的 `compiled/` 页面。
  - **个股 wiki 必须唯一**：每只股票只能有一篇 `compiled/个股分析/<CODE>-<名称>.md`，新增内容合并进去而非新建文件。
  - **概念 wiki 保留大类目录**：Finance 非个股内容写入 `compiled/<大类>/<概念>.md`；禁止去掉大类目录，也禁止继续写入 `compiled/<大类>/<概念>/...` 子目录。
  - **命名规范**：`{ts_code}-{name}.md`（不带 `-2026` 等年份后缀），杜绝冗余副本。
  - **位置统一**：`finance/compiled/个股分析/` 下直接存放，不按机器人/新能源等子目录分流。
  - **独立序列页例外**：`每日信息汇总`、`宏观分析`、`市场热点`、`投资复盘` 可按日期/事件序列命名，不强行并入普通概念页；但仍应直接放在对应大类目录下，避免 `ima-*`、`news_data-*`、深层子目录或临时 slug 成为长期 compiled 文件名。`每日信息汇总/YYYY-MM-DD.md` 是 finance compiled 当日总览页，用于集中查看当天全部编译信息；`小作文`/段子群总结统一 append 到 `每日信息汇总` 当日页，不再独立建顶层目录。
  - **严格大类目录**：Finance compiled 只允许稳定大类目录：`个股分析`、`AI算力`、`新能源`、`消费医药`、`高端制造`、`周期行业`、`金融地产`、`行业基本面研究`、`宏观研究`、`宏观分析`、`市场热点`、`每日信息汇总`、`投资复盘`、`方法论`、`QMT实盘`、`交易规则`、`系统运维`。`archive`、`概念`、`政策`、`复盘`、`小作文` 等不得作为长期 compiled 顶层目录，内容需二次编译归入上述稳定大类。
  - **命名审计入口**：先跑 `python3 skills/rainevo/scripts/finance_compiled_naming_audit.py --json` 生成只读问题清单和清理候选；不合规 compiled 页应重新提取内容并二次编译/归类到对应 canonical wiki，确认合并成功后再移除源页，不使用 quarantine 作为长期处理方式。
  - **超大 compiled 拆分页规则**：单篇 compiled 超过 `2500` 行或 `100k` chars 时，标记为 `split_required`，不得继续作为单篇长期 canonical 页硬编译。拆分页目标控制在 `35k-60k` chars，单页硬上限 `80k` chars；按语义主题拆分，不按固定行号机械切块。
  - **拆分页命名**：同一概念拆分后使用原中文标题加罗马数字且不加空格，通用格式为 `compiled/<大类>/<概念>I.md`、`compiled/<大类>/<概念>II.md`、`compiled/<大类>/<概念>III.md`、`compiled/<大类>/<概念>IV.md`。原概念页可改为索引页，链接到拆分页并说明拆分边界。
  - **拆分仍需 LLM 最终编译**：脚本只能辅助统计大小、生成候选分段或更新队列；每个拆分页和索引页都必须由玄武/LLM 审阅理解后最终编译，保留独立 frontmatter、来源锚点、provenance/finality 标记。混入其他主题的内容应迁移或剔除，不得原样硬切。

## Operating Checks

- Before changing memory/evolution behavior, read [architecture](references/architecture.md).
- For exact commands, read [commands](references/commands.md).
- For legacy path migration, read [migration](references/migration.md).
- For cross-Agent ops contracts, read [agent_ops interface](agent_ops/references/interface.md) and [agent_ops checklist](agent_ops/references/checklist.md).
- For 小作文/段子群文档自动入库流程，read [小作文入库](references/小作文入库.md)（收到文件不询问直接合并到每日信息汇总）。
- For gbrain embedding backfill/recovery (stale chunks, model migration, wall-clock budgets, stuck-chunk diagnosis), read [embedding backfill](references/embedding_backfill.md).
- After changes, run the narrow relevant checks plus `python3 -m skills.rainevo.cli doctor` when practical.

## Ops Hygiene

- Treat browser profiles, runtime logs, generated reports, temporary workdirs, model artifacts, and agent forks as noisy runtime surfaces unless a task explicitly targets them.
- `~/.hermes/scripts/security_permission_audit.py` excludes `.chrome-profile-zsxq`, `.opencode`, `_forks`, `logs`, `models`, `reports`, and `tmp` by default; use `--include-noisy` only for a deliberate deep scan.
- Cron definitions live in `~/.hermes/cron/jobs.json`; do not rely on a workspace `cron-jobs.json` symlink. Validate JSON after edits and note that historical cron-health failures remain visible until the next successful scheduled run.
- Model routing is owned by `~/.hermes/config.yaml`; keep repo docs aligned, but do not create duplicate model truth inside this skill.

## Guardrails

- Keep legacy imports working until all cron jobs, tests, and scripts are migrated.
- Prefer adding rainevo wrappers and compatibility aliases before renaming files.
- Keep each new Rainevo capability in one focused module with an explicit CLI or document entry from this skill.
- Do not inspect or commit legacy Wiki compiled output paths unless the task explicitly targets Wiki outputs.

## System Maintenance Log

### 2026-07-01 — ollama 升级 0.30.9 → 0.31.1 + gbrain 版本基线核对

| 项目 | 变更前 | 变更后 | 说明 |
|------|--------|--------|------|
| ollama（`/Applications/Ollama.app`） | 0.30.9 | **0.31.1** | GitHub 最新 v0.31.1（2026-06-30 发布），落后 1 个小版本 |
| gbrain（vendored 引擎） | 0.42.53.0 | **0.42.53.0**（无变化） | 已是上游 master 最新，7 天无新提交，无需升级 |
| bge-m3 embedding 服务 | 在跑 | **已恢复** | 升级重启后由 keepalive 重新 warmup 加载 |

**ollama 升级方式（.app 安装，非 brew 管理）：**
- brew 显示 ollama "Not installed"——`/opt/homebrew/bin/ollama` 是指向 `/Applications/Ollama.app/Contents/Resources/ollama` 的软链，由 .app 提供，brew 不参与管理。**不能用 `brew upgrade`。**
- 升级路径：`curl` 下载官方 `Ollama.dmg`（v0.31.1）→ `shasum -a 256` 校验与 release `sha256sum.txt` 一致（`a03d657c…`）→ 退出旧 app → `ditto` 覆盖 `/Applications/Ollama.app` → `open -a Ollama` 重启。
- 关键：必须用 `open -a Ollama` 走 app 标准启动，**不要用 `nohup ollama serve` 裸起**。裸进程不继承 launchd 注入的 `OLLAMA_KEEP_ALIVE=5m` 和认证环境，导致 `ensure-keepalive.sh` 的 bge-m3 warmup 报"无 key 跳过"。app 启动带完整 launchd gui domain 上下文。

**embedding 服务恢复机制（核对结论）：**
- 常规 keepalive：`~/Library/LaunchAgents/com.ollama.env.plist`（`RunAtLoad` + `StartInterval=3600`）每小时跑 `~/.ollama/ensure-keepalive.sh`，向 launchd gui domain 注入 `OLLAMA_KEEP_ALIVE=5m` 并 warmup `bge-m3`（端口 11434，模型在 `~/.ollama/models`）。
- openclaw embedding：按需调用型，`llama-server --embedding` 用 `~/.openclaw/workspace/model/ollama/models`，**动态端口**（非固定 59843），随 `ollama serve` 起来后自动重建。升级后已在跑，无需手动干预。

**gbrain 版本核对结论（无需升级）：**
- 本地 vendored 0.42.53.0 == GitHub master VERSION 0.42.53.0，最新 commit（2026-06-24）即该版本发布 commit，7 天无新提交。
- `gbrain check-update` 报 `no_releases` 是正常现象：gbrain 不发 GitHub release，上游走 `bun install -g github:garrytan/gbrain`，本实例跑 vendored 源码（非编译二进制），升级走 rsync 覆盖上游改动文件（见 2026-06-24 记录的升级路径），不走 `gbrain upgrade`。
- npm registry 上的 `gbrain@1.3.1` 是 stormcolor 的**同名无关项目**（GPU JS 库），不是本项目，勿被版本号差异误导。

**验证方式：**
- `ollama --version` → 0.31.1；`curl /api/version` → `{"version":"0.31.1"}`
- `gbrain --version` → 0.42.53.0（VERSION 文件 / package.json / CLI 三处一致）
- `gbrain doctor --fast` → 健康度 95/100，52 skills 全部 conformance 通过，无 FAIL
- bge-m3 已加载进显存（664MB，`/api/ps` 可见），keepalive warmup 日志显示"bge-m3 warmup 完成"

**下次升级 ollama 注意：** 升级前先用 `lsof -nP -iTCP:<port>` / `launchctl list | grep ollama` / 查 keepalive 脚本，完整测绘"谁在依赖它、怎么拉起"，不要升级中遇到进程消失才被动解释。

### 2026-06-24 — brain 孤儿数据清理 + embed 超时根治

| 项目 | 变更前 | 变更后 | 说明 |
|------|--------|--------|------|
| brain 存活页面 | 16168 | **9546** (-41%) | 清理 6583 个非业务孤儿页面 |
| stale chunks | 498 | **0** | 超长 chunk 全清零 |
| autopilot embed phase | 95s 超时 → exit 78 反复重启 | **秒过, 进程稳定** | embed_staleness 从 WARN → OK |
| autopilot.err | 422MB（被旧 bug 刷爆） | **0** | 已清空 |

**根因：** brain 里累积了 6583 个非业务孤儿页面（40%），含大量超长 chunk（>8192 token）超过 bge-m3 context window，导致 ollama embed 超时 → embed phase 95s 超过 30s force-evict 阈值 → autopilot 被 SIGTERM (exit 78) 反复重启。

**清理范围（软删 deleted_at，可恢复；chunks 物理删，派生数据）：**
- `<已删除的旧系统>/*` 6077 个：该系统已下线，纯孤儿（磁盘无文件）
- `memory/*` 207 个、`skills/rainevo/memory/wiki/*` 70 个、`skills/rainevo/memory/macclaw/*` 79 个：旧路径残留
- `finance/compiled/*` 53 个：compiled/ 中间层已废弃（磁盘在 finance/ 下直接分类）
- `reports/*` 46 个、`logs/*` 42 个、`ops/*` 9 个：运行时产物/日志误入 brain

**去软链连带修复：** 删除 `~/.bun/bin/gbrain` 软链后，autopilot 内部 `resolveGbrainCliPath()` 用 `which gbrain` 找不到 CLI。新建 `skills/rainevo/scripts/bin/gbrain` 实体 wrapper（非软链），autopilot-run.sh 注入 PATH。autopilot-run.sh 编辑后执行权限丢失（Edit 重置 chmod），导致 launchd exit 78 (EX_CONFIG)，`chmod +x` 修复。

**验证方式：**
- `embed --stale` → 0 stale found, 无 exceeds context length 错误
- autopilot cycle: `Embedded 0 chunks (0 stale found)`, force-evict 计数 0, 进程稳定运行（PID 19757, last exit 0）
- `gbrain doctor` → exit 0, embed_staleness OK, embed 35/35

### 2026-06-24 — gbrain 引擎升级 0.42.42.0 → 0.42.53.0

| 项目 | 变更前 | 变更后 | 说明 |
|------|--------|--------|------|
| vendored 引擎 VERSION | 0.42.42.0 | **0.42.53.0** | 落后上游 11 个版本 |
| schema 版本 | 116 | **119** | 3 个迁移：context_volunteer_events / page_generation_clock_sequence_swap / op_checkpoints_array_check |
| autopilot dead-job storm | sync age 涨至 170min+ 不收敛，反复刷 `[health] Possible stall` | **已修复** | 0.42.52 cycle 拆分 + supervisor 退避自愈 |
| postgres sync checkpoint abort | 多 source sync 首个 checkpoint 即 abort（postgres 独有 bug） | **已修复** | 0.42.53 JSONB double-encode 修复 |
| autopilot.err 日志 | 422MB（被旧 bug 刷爆） | **0** | 已清空 |

**升级方式（最小侵入，零定制丢失）：**
- 本地 vendored 副本有 3 个 Hermes 定制文件：`src/core/ai/gateway.ts`（自定义 embedding model + anthropic baseURL）、`src/core/model-pricing.ts`（DeepSeek 定价）、`src/core/budget/budget-tracker.ts`（非 Anthropic provider 定价回退）。确认上游 0.42.42→0.42.53 期间**未改动**这三个文件。
- 用 `git diff --name-only 4ee530f..HEAD` 精确算出上游改动文件集（119 个），`rsync --files-from` 只覆盖这些文件；本地定制、Hermes 本地 skill（hermes-routing-brain/hermes-review-gate/technical_forecast/trade_audit/bin 等）原样保留。
- 备份：`/tmp/gbrain-vendored-backup-0.42.42-20260624-213810.tar.gz`（58M，排除 node_modules/.context）。

**升级中额外处理：**
- 清理了旧版本遗留的孤儿子进程（`embed --stale`/`jobs work`，周日就在跑）和 stale `autopilot.lock`，它们导致 launchd respawn 风暴。清理后干净重启。
- 升级路径定型：升级 = 「停 autopilot/MCP → rsync --files-from 覆盖上游改动文件 → `bun run src/cli.ts migrate` → 重启服务 → `gbrain doctor`」。无需 `gbrain upgrade` 换二进制（本实例跑 vendored 源码，非编译二进制）。

**验证方式：**
- `cat VERSION` → 0.42.53.0
- `bun run src/cli.ts doctor` → exit 0，70/100 brain + 100 skill/ops，无 FAIL；stale_locks/wedged_queue/queue_health/sync_freshness 全 OK
- autopilot.log 出现新 `autopilot-global-maintenance` handler 和 fanout cooldown 字段，确认 0.42.52 修复生效
- `launchctl list | grep gbrain` → autopilot + mcp 均在线

### 2026-05-17 — 系统巡检与修复

| 项目 | 变更前 | 变更后 | 说明 |
|------|--------|--------|------|
| omlx Gemma 4 31B 4bit contextWindow | 32768 (32K) | **131072 (128K)** | 模型原生支持 256K，提升至 128K 缓解会话 overflow |
| gbrain autopilot `--interval` | 300s (5min) | **600s (10min)** | timeout 自动变为 1200s (20min)，慢周期不再 timeout |
| `com.gbrain.minion` launchd | 与 autopilot worker 重复 | **已 unload** | autopilot 自带 worker 管理，不需要独立 minion 服务 |

**配置位置：**
- `config.yaml` → `models.providers.omlx.models[].contextWindow`
- `~/.gbrain/autopilot-run.sh` → `--interval 600` 参数
- `~/Library/LaunchAgents/com.gbrain.minion.plist` → 已通过 `launchctl bootout` 卸载

**验证方式：**
- `gbrain doctor` 检查 brain 健康度
- `ps aux | grep gbrain` 确认单 worker 状态
- `launchctl list | grep gbrain` 确认无 minion 服务
