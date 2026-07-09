---
name: auto-evolution
version: 0.3.0
description: |
  Daily auto-evolution workflow using Zhuque for research,
  autoresearch for bounded experiments, the local 27B model tier,
  and the unified review gate before landing.
changelog: |
  0.3.0 (2026-07-04): Phase 3 自动闭环 — 候选池注册脚本 + auto-crystallize +
    每周自我审计 cron + 中文摘要汇总 cron
  0.2.0 (2026-07-04): Phase 1 安全重构 — pitfalls/ 外迁（22 条 pitfall → 9 个独立文件）
    reference 精简（删除 5 个过时文件，合并 2 个精华到现存文件）
    SKILL.md 合约层重构（1351 行 → ~300 行）
    version bump + changelog 字段引入
  0.1.1 (2026-07-01): 补充 candidate pool replenish gap 和 dispatcher-skill 差距审计
  0.1.0 (2026-06-27): 初始版；集成 AE-21 fix、cron-false-green hardening、候选池工作流
triggers:
  - "自动进化"
  - "auto evolution"
  - "autoresearch evolution"
  - "每天自动优化"
tools:
  - exec
  - read
  - write
mutating: true
path_classification:
  source: scripts/*.py, package code, tests, executable config
  core_md: skills/local-imports/auto-evolution/SKILL.md, rules/*.md, AGENTS.md, MEMORY.md, workflow contracts
  wiki_record: skills/rainevo/memory/**, ai/compiled/**, run notes
  runtime_artifact: run/autoresearch/**, reports/agent_artifacts/**, captured metrics, snapshots
---

# Auto Evolution

## Contract（必读）

- **版本**：0.3.0（2026-07-04 Phase 3 自动闭环 — 候选池注册 + auto-crystallize + 每周审计 + 中文摘要汇总）
- **触发**：每日 cron 任务 `自动进化任务`；或 manual_single/manual_multi_round 由大象触发
- **Main session 职责**：只准备 Brief 和 summary；不修改业务文件。Zhuque 负责日常研究 brief。
- **落地门禁**：`~/.hermes/scripts/review_gate.sh --uncommitted`。medium-high risk 用 `REVIEW_TIER=high`。每 landing 需 fresh verification + review gate。
- **排除集**：provider/keys/permissions、live trading、destructive cleanup、system crontab、restart、migration。
- **Wiki record 规则**：每条 research/optimization run 必须写一条 AI wiki experience record（success/failure/blocked/no-change）。多轮 run 保留一个 run-level record 含 per-round 小结。所有 wiki/memory/runtime 文件是 no-git records — 无 wiki commit、rollback、或 gate 处理。
- **Git 路径规则**：仅 code 变更和 core Markdown 变更进入 outer source git path。Core Markdown 包括：本 skill 文件、`rules/*.md`、`AGENTS.md`、`MEMORY.md` 及同类策略文件。

## Run Modes（快速入口）

| Mode | Scope | AI wiki record |
|---|---|---|
| `daily_cron` | 一次调度的每日 target（从 cron evidence/logs/failures/recurring cost 选取） | 一次 run-level entry |
| `manual_single` | 一次用户请求的 target + 一次 landing attempt | 一次 run-level entry（含 commit hash/no-commit reason） |
| `manual_multi_round` | 一次用户请求 + 多次顺序 landing checkpoint | 一次 run-level entry（含 per-round 小结，无 per-round wiki entry） |

**候选池纪律**：池空 >= 3 天 → wiki record 标记 `need_zhuque_replenish: true`。池空 + 无 pending bugfix + 无 cron error → 考虑 `outcome: skipped` 避免浪费模型调用。

### manual_single idempotency guard

当同一 manual_single brief 被 re-dispatch（cron retry / dispatcher timeout 但实际成功 / human re-trigger），27B 无内置记忆已落地。guard 在 brief 接收后、fresh verification 前运行：

**Check**：若 brief 带 `expected_commit_hash`，`git log -1 -- <allowed_files>` 匹配该 hash → 已落地，exit 0（outcome=no_change）。若 brief 不带 → no-op。

**Why `git log -- <allowed_files>` not `git status`**：working tree 常有 pre-existing M（hermes update 残留等）。See `references/manual-single-preflight.md`。

### Dispatch strategy（27B session context 容量）

**一条经验法则：一个 session 一个 target**。`manual_multi_round` ≤ 3 轮且每轮简短时才可一个 session。N 个独立 `manual_single` = N 个 session（不要合入一个 brief 一次 dispatch）。

症状：27B 报告 "summary generation was unavailable, this is a best-effort deterministic fallback for N compacted message(s)" → 剩余轮次已丢失，从最后一个确认的 commit 重派。

若主公说"全部 N 项逐项落地"(N≥4)，预写 N 个 brief 文件 `/tmp/qingshe_F{N}_brief.md` 逐个 dispatch。每个 dispatch 前跑 `preflight_per_round_check.sh`。

## 必读纪律（不可外迁）

- **时效铁律（AE-10 升级版）**：Subagent 回执 1 turn 内跑 review_gate + auto-commit + trace + wiki。不堆。
- **一轮一个主假设**：每轮 Brief 必须包含「本轮假设」和「本轮不碰」字段。派工前必跑 `preflight_per_round_check.sh` 验证。
- **Trailess round = failed round**：每轮必写 trace 文件。没有 trace = round 未完成。
- **Wiki record mandatory**：没有 silent exit。若无 target，outcome=no_change 加说明。
- **每条 tracked file 改动 = 必须 commit**。Config/launchd 改动不是 no_commit 的合理理由。

## 快速检查索引

| 需要 | 路径 |
|---|---|
| 激活检查清单 | `references/activation-checklist.md` |
| Dispatch Strategy | `references/dispatch-strategy.md` |
| Patch Loop 完整步骤 | `references/patch-loop.md` |
| Review Gate 故障 | `references/review-gate-outage-playbook.md` |
| Pitfalls（全量） | `pitfalls/index.md` |
| Action Preflight | `references/dispatch-preflight-checklist.md` |
| Trace 冲突规避 | `references/trace-namespace-preflight-2026-06-19.md` |
| Idempotency Guard | `references/manual-single-preflight.md` |
| Manual Multi-Round | `references/manual-multi-round-boundaries.md` |
| 验证账本 | `references/verification-ledger.md` |
| Trace Schema | `references/trace-schema.md` |
| Anti-Patterns（全量） | `references/anti-patterns.md` |
| 候选池工作流 | `references/candidate-pool-workflow.md` |
| Phase 3 自动闭环 | `references/phase3-auto-close.md` |
| Dispatcher 退路 | `references/dispatcher-fallback-manual-delegate.md` |
| 27B Broken Pipe | `references/27b-broken-pipe-delegate-path.md` |
| 27B Mixed Commit 规避 | `references/27b-mixed-commit-avoidance.md` |
| No-Change 诊断 | `references/no-change-diagnostic.md` |
| GLM-5.2 Heredoc 盲区 | `references/glm-5.2-heredoc-blindspot.md` |
| Hermes 升级残留 | `references/hermes-upgrade-residue-handling.md` |
| Review Gate 2026-06-19 Incident | `references/review_gate_outage_2026-06-19.md` |
| 轮次隔离 | `references/round-isolation.md` |
| 模型分层 | `references/model-tiers.md` |
| Autoresearch 命令 | `references/autoresearch-commands.md` |
| Dispatcher 空内容修复 | `references/dispatcher-empty-content-impl-2026-06-27.md` |
| Cron False Green 加固 | `references/cron-false-green-hardening.md` |
| Stale Tracking | `references/deli-autoresearch-phase1-stale-tracking.md` |

## Path Classification

| Class | Examples | Gate + commit |
|---|---|---|
| `source` | `scripts/*.py`, package code, tests, executable config | Include in CODEX_REVIEW_PATHS; commit after gate passes |
| `core_md` | `skills/local-imports/auto-evolution/SKILL.md`, `rules/*.md`, `AGENTS.md`, `MEMORY.md`, workflow contracts | Same as `source` |
| `wiki_record` | `skills/rainevo/memory/**`, `ai/compiled/**`, run notes | Write, report path, leave uncommitted |
| `runtime_artifact` | `run/autoresearch/**`, `reports/agent_artifacts/**` | Leave outside source commits |

分类不明时 stop 并 record `blocked`，不要猜测。

## Medium-High Acceptance

Medium-high risk candidates 只 landing 当全部条件真：
1. Paths 分类为 `source` 或 `core_md`，在 allowed list 中
2. Named baseline/repro/contract check 在 patch 前后都跑
3. After-patch result strictly better（metric improves, repro fixed, or contract tightens）
4. Patch 可从 preimage/snapshot 回滚，不触及 wiki/memory/runtime/provider/cron/DB/permissions
5. High-tier unified gate PASS；landed commit 仅含 allowed paths

Discard（outcome failure）当 verification inconclusive / metric flat / diff 超出 allowed files。Mark blocked 当需要排除 authority 或无法与 no-git records 分离。

## AI Wiki Record Template

```markdown
- mode: <daily_cron|manual_single|manual_multi_round>
- target: <path or workflow>
- risk_tier: <low|medium-low|medium-high>
- trace_dir: <path to trace_*.json, or none>
- outcome: <success|failure|blocked|no_change>
- source_changes/commits: <paths + hashes, or none>
- no_commit_reason: <reason or none>
- verification: <command + short verdict per check>
- source_gate: <command + verdict>
- rounds: <per-round summary, result>
- lessons/follow_up_risks: <or none>
```

Outcome 取值：`success`（source landed, gate passed）、`failure`（attempted but didn't land）、`blocked`（excluded boundary/missing authority）、`no_change`（no safe patch found）。对于 failure/blocked/no_change，包含 run 停在哪、已跑的命令、下一个安全动作。

## Daily Flow（每日流程摘要）

1. **选一个 target 只**：偶数日→优化（高频或高成本工作流）；奇数日→修错（failures/review findings/cron errors/recurring manual fixes）
   - **选前读近期 traces**：最近 3 天 `trace_*.json` 和 `raw_output_log`，看上次哪个 stage 失败。下一 target 应解决最近 unresolved failure mode
   - **优先 heal-loop recurrences**：`python3 ~/.hermes/scripts/heal_pitfall_recurrence_scan.py --days 7 --min-hits 2 --format md`
2. **确认执行工具可用**（至少 delegate_task/terminal/cronjob/Kanban 之一）。无 → write-only 模式
3. **建 measurable baseline 或 repro** 后再 patching
4. **每轮一个 candidate loop**：snapshot → baseline → patch → bounded eval → keep only if metric improves or repro fixed
5. **Wiki record mandatory**：每 run 必写。无 target → outcome=no_change + 说明。不要 return [SILENT]

## Per-Round 操作纪律

- **每轮 brief 必含**「本轮假设」和「本轮不碰」字段
- **一轮只验证一个假设**。其他候选写到 `pending_hypotheses` 供下轮用
- **派工前必跑 preflight**：`bash ~/.hermes/scripts/preflight_per_round_check.sh --brief <file>`
- **排他性约束**：「本轮不碰」列出的路径/模块/操作，subagent 不得触碰。违反 = governance violation

## Review Gate Outage Handling（快速参考）

当 `~/.hermes/scripts/review_gate.sh --tier high --uncommitted` FAIL：

1. **不要 auto-commit 或 skip-and-continue**。暂停 run。
2. **Escalate to Zhuque**（L4 governance）做根因分析。
3. **Concurrent diagnostic**：`bash ~/.hermes/scripts/glm_review.sh --paths <harmless-file>` + `env -u CODEX_API_KEY codex doctor` + 捕获 provider error body。
4. **GLM-5.2 HTTP 422**：heredoc `<<'PY')` 多余 `)` → 422。Variant A（有 `)`）→ 422；Variant B（无）→ 200。
5. **Codex HTTP 401**：CODEX_API_KEY sentinel 让 Codex CLI 走 openai.com Responses API auth。Fix：`env -u CODEX_API_KEY` 隔离。
6. **Accept Round 01 exception** 仅当：test-only/docs-only + post-hoc GLM 独立 review PASS + 全部 metadata 标记。
7. **Timebox recovery**：10-30min。超时 escalate to user。

详见 `references/review-gate-outage-playbook.md`。

## Trace Namespace Preflight（快速参考）

manual 和 cron 共享 `trace_<NN>.json` 命名空间。每次 manual run（manual_multi_round/single）前：

1. 检查 `~/.hermes/reports/agent_artifacts/<today>/` 已有旧 trace 否
2. 若有，归档到 `daily_cron_HHMMSS/` 子目录
3. 然后写 manual run 的 trace

**Why**：没有 preflight 时 27B 会 silent overwrite daily_cron 的 trace 数据，不可恢复。

详见 `references/trace-namespace-preflight-2026-06-19.md`。

## Round Isolation

Manual multi-round 优化请求中，每轮是独立 source landing checkpoint。pre-next-round checklist 和 stop conditions 见 `references/round-isolation.md`。

如果一轮 gate FAIL（reviewers 不可用），不要 auto-proceed。Escalate to Zhuque。

## Verification Ledger

记录确切命令和简短 verdict。不 summarize 一个没跑过的 check。完整的 before/after-gate 命令约定见 `references/verification-ledger.md`。

## Structured Evaluation（三段评测摘要）

每个 candidate patch 经三阶段判断，非单一眼估数字：

| Stage | Question | Fail action |
|---|---|---|
| `quick_validate` | Did the skill trigger? Output has required format/fields? | Discard candidate |
| `grader` | Does output satisfy target's rule checks? (contains/regex/section_present/max_chars...) | Discard candidate |
| `comparator` | Is candidate strictly better than baseline on same metric/repro? | Restore snapshot, record discard |

失败 stage = 下一次阅读的 lesson。Rule checks 复用 SkillOpt vocabulary。Comparator 用 `median-of-3 + epsilon=0.05` gate 的轻量版。

## Execution Trace（执行追踪摘要）

- 每轮写一个 trace 到 `~/.hermes/reports/agent_artifacts/<date>/trace_<NN>.json`
- Candidate 的完整 stdout 进 sibling `.log`
- Trace 文件是 `runtime_artifact`（no-git）。它们是两天前的 proposer 记忆
- 保持 traces indefinitely，不要 auto-clean

## Source Gate Scope

- CODEX_REVIEW_PATHS 和 CODEX_REVIEW_AUTO_COMMIT_PATHS 设为每轮 allowed source files。排除 no-git wiki/memory/runtime 目录
- Auto-commit 后，`git show --stat --name-only --oneline --no-renames HEAD` 验证。无关路径含入 → stop round, outcome failure

## Anti-Patterns（SSOT — 保留关键）

详见 `references/anti-patterns.md`。以下是常见陷阱的一行说明：

- **Cron editing files without Zhuque planning**；treating model output as final review
- **Optimizing multiple targets in one run**；landing speculative improvements without baseline
- **Calling legacy review scripts**（`scripts/codex_review_gate.sh` / `scripts/opencode_review_gate.sh`）而非统一 `~/.hermes/scripts/review_gate.sh` <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->
- **Treating macwiki AI wiki as git evidence**；trying to commit/rollback wiki records
- **Leaving stale script references** after refactor/rename
- **Returning [SILENT] instead of wiki record** — outcome is `no_change` with explanation, never silent
- **Unverified write-only records** — verify with `read_file` even in tool-gap fallback
- **Dispatching without execution tools** — outcome `blocked`, list missing tools, write wiki
- **Compressing execution trace to score/summary** — full stdout to sibling `.log`, never truncate
- **Judging by single eyeballed number** — three stages required
- **Skipping trace for discard** — `decision: restore` traces are the lessons
- **Judging 27B scope from `git status` instead of `git diff --cached`** — working tree M ≠ brief scope
- **Dispatching N independent `manual_single` in one 27B session** — one target per session

## Output（输出要求）

**Daily brief**：run date, mode, evidence, chosen target, scope, risk tier, model tier, and verification design.

**Execution summary**：baseline/repro, patch scope, before/after metrics or fix proof, verification commands, review/double-review result, source commit hash or explicit no-commit reason, AI wiki paths written, and AI wiki entry summary.

**Gate evidence**：exact verification command output, `~/.hermes/scripts/review_gate.sh --uncommitted` result, and any forced `REVIEW_TIER`.

## 已知系统 Gap

详见朱雀研究报告（`/tmp/auto_evolution_optimization_report.md`）。核心 gap 与当前状态：

- **Gap A**（候选池无自动 replenish 机制）→ **Phase 3 部分关闭**：`~/.hermes/scripts/register_candidates.py` 已提供标准化注册接口 + 去重 + index.md 自动更新；但自动 replenish（朱雀研究产出→自动调用 register_candidates）尚未闭环。池空 >= 3 天→标记 `need_zhuque_replenish`
- **Gap B**（Dispatcher 实现与 skill 描述差距）→ **Phase 3 部分关闭**：dispatcher 收口时自动触发 crystallize（success/blocked/no_change）；但 dispatcher 仍不做三段评测/idempotency guard/Patch Loop preflight

## References

- `references/activation-checklist.md` — 每日激活检查
- `references/patch-loop.md` — Patch loop 完整 12 步
- `references/dispatch-strategy.md` — dispatch 三件套 guard
- `references/dispatch-preflight-checklist.md` — 派工前 5 步 preflight
- `references/manual-single-preflight.md` — idempotency guard + brief guard + 27B scope check
- `references/manual-multi-round-boundaries.md` — manual_multi_round N-limit + preflight
- `references/review-gate-outage-playbook.md` — review gate 故障 5 步指南
- `references/review_gate_outage_2026-06-19.md` — 2026-06-19 incident 复盘
- `references/trace-namespace-preflight-2026-06-19.md` — trace 命名冲突 + preflight
- `references/round-isolation.md` — pre-next-round checklist + stop conditions
- `references/verification-ledger.md` — 验证命令和约定
- `references/trace-schema.md` — trace JSON schema
- `references/meta-harness-rationale.md` — trace 捕获理论依据
- `references/no-change-diagnostic.md` — no_change 三路诊断
- `references/anti-patterns.md` — 完整 anti-patterns 列表
- `references/candidate-pool-workflow.md` — 候选池工作流
- `references/dispatcher-fallback-manual-delegate.md` — dispatcher fallback 路径
- `references/dispatcher-marker-only-sigkill-false-positive.md` — marker-only SIGKILL 误判 fix
- `references/dispatcher-empty-content-impl-2026-06-27.md` — AE-21 dispatcher 侧修复实现
- `references/cron-false-green-hardening.md` — cron false green 加固
- `references/27b-broken-pipe-delegate-path.md` — 27B Broken pipe delegate 路径
- `references/27b-mixed-commit-avoidance.md` — 27B mixed commit 规避
- `references/glm-5.2-heredoc-blindspot.md` — GLM-5.2 heredoc 盲区
- `references/hermes-upgrade-residue-handling.md` — hermes 升级残留 5 步恢复
- `references/model-tiers.md` — 模型分层说明
- `references/autoresearch-commands.md` — autoresearch 命令面
- `references/deli-autoresearch-phase1-stale-tracking.md` — stale tracking + auto-pivot
- `references/phase3-auto-close.md` — Phase 3 自动闭环（候选池注册/crystallize/审计/摘要）

