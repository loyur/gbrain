---
name: rainevo-agentops
version: 1.1.0
description: Rainevo 内部跨 Agent 运维编排模块。用于上下文种子、接口聚合、门禁检查、cron/Wiki 自愈与一致性巡检；只编排 canonical 入口，不承接其他领域实现。
triggers:
  - "agent ops"
  - "cron 自愈"
  - "系统运维巡检"
---

# Rainevo Agent Ops — 跨 Agent 运维编排模块

## 定位

`agent_ops` 是 Rainevo 内部的**跨 Agent 运维编排模块**。

核心原则：**分离 + 入口级聚合**。

- `agent_ops`：定义运维模式、派工上下文、接口表、检查清单和修复闭环；只调用稳定入口。
- `rainevo`：统一记忆、知识库、知识进化、自愈脚本等领域入口。
- 其他模块：继续维护各自领域逻辑；`agent_ops` 不吞并、不搬运、不改写领域实现。

> 边界红线：`agent_ops` 不直接实现 Wiki 编译、Rainevo 索引、cron 自愈、系统自愈、收口结晶、Skill 追踪等领域逻辑；只通过 `references/interface.md` 中的 canonical 入口编排。

核心能力：

1. **Planner → Generator → Healer 模式**：先规划运维目标，再生成/调用标准入口，最后执行保守修复与验证。
2. **上下文种子模板**：派工前读取 `templates/dispatch-seed-<module>.md` 注入必要上下文。
3. **入口级聚合**：把 Rainevo / scripts 的稳定 CLI 统一记录在 `references/interface.md`。
4. **一致性检查**：按 `references/checklist.md` 检查 Agent 配置、cron、Wiki、seed、文档路径与脚本引用。
5. **门禁与自愈闭环**：编排 Gate → Check → Heal，但具体实现留在所属模块。

---

## 架构图

```text
agent_ops（跨 Agent 运维编排层）
├─ 模式层：Planner → Generator → Healer / Gate → Check → Heal
├─ 上下文层：templates/dispatch-seed-<module>.md
├─ 接口层：skills/rainevo/agent_ops/references/interface.md
├─ 检查层：skills/rainevo/agent_ops/references/checklist.md
└─ 编排层：只调用 canonical 入口，不实现领域逻辑

rainevo（领域入口层）
├─ Wiki 编译：python3 -m skills.rainevo.cli wiki compile
├─ Wiki 门禁：python3 -m skills.rainevo.cli quality gate
├─ Wiki 自动修复：python3 -m skills.rainevo.cli heal wiki
├─ cron 自愈：python3 -m skills.rainevo.cli heal cron
├─ 系统自愈：python3 -m skills.rainevo.cli heal system
├─ 知识索引：python3 -m skills.rainevo.cli index
└─ 进化审计：python3 -m skills.rainevo.cli evolve audit

workspace scripts（通用运维实现）
├─ Agent 一致性：~/.hermes/scripts/agents_consistency_check.py
├─ cron 健康：~/.hermes/scripts/cron_health_report.py
├─ 收口结晶：skills/rainevo/scripts/memory_consolidation/auto_crystallize.py
└─ Skill 追踪：skills/rainevo/scripts/memory_consolidation/skill_card_tracker.py
```

---

## 1. 上下文种子模板

### 1.1 设计理念

类似 Playwright 的 `seed.spec.ts`：每个业务模块保留一份结构化上下文模板。派工前由主会话读取并摘取关键信息，避免执行 Agent 因路径、入口或验收标准漂移而误操作。

Rainevo Wiki 编译可通过 `--context-seed` 注入稳定编译规范：

```bash
python3 -m skills.rainevo.cli wiki compile --domain ai --context-seed templates/dispatch-seed-rainevo.md
```

注入范围应限于稳定规则段落：
- `## 目录规范`
- `## Frontmatter` / `## Frontmatter 标准`
- `## 输出结构` / `## 输出结构要求`
- `## 验收标准`

### 1.2 模板位置

```text
templates/dispatch-seed-<module>.md
```

### 1.3 现有模板

| 模块 | 模板文件 | 覆盖领域 |
|------|----------|----------|
| dxwx | `templates/dispatch-seed-dxwx.md` | 大象无形相关数据、情绪与评分上下文 |
| rainevo | `templates/dispatch-seed-rainevo.md` | Wiki 编译、知识索引、知识提取、收口结晶、Wiki check/heal |
| qmt | `templates/dispatch-seed-qmt.md` | 交易规则、持仓成本、QMT 委托与风控红线 |

---

## 2. Planner → Generator → Healer 模式

### Planner

- 确认任务语义：配置一致性、cron 健康、Wiki 编译、Wiki 修复、索引、审计、收口结晶等。
- 读取 `references/interface.md`，选择 canonical 入口。
- 读取 `references/checklist.md`，明确检查项与验收口径。

### Generator

- 生成最小可执行命令或派工 brief。
- 不生成新的领域实现；如入口缺失，只记录路径漂移和阻塞，不在 `agent_ops` 中补实现。

### Healer

- 对可修复问题调用所属模块的自愈入口。
- 修复后必须重跑对应 check/gate。
- 认证、权限、实盘、删除、覆盖、对外发送等敏感动作必须先确认。
- 失败归类必须区分核心任务失败与辅助 edit/write 失败；日志追加、记录整理、非关键配置建议写入失败不能直接污染任务整体 verdict。
- edit/write 类辅助操作失败时最多重试 3 次，每次间隔 5 秒；仍失败则记录为 auxiliary failure，不升级为 core failure，除非核心脚本 exit 非 0、timeout、Traceback 或认证/权限错误同时出现。

---

## 3. 与 Rainevo 的边界规则

| 事项 | agent_ops | Rainevo |
|------|-----------|--------|
| Wiki 编译逻辑 | 只调用入口 | 实现编译器、状态、分类、LLM adapter |
| Wiki 门禁/一致性 | 编排 gate/check/heal 顺序 | 实现 gate/check/heal 脚本 |
| Wiki 自动修复 | 判断是否调用、记录验收 | 实现保守修复策略 |
| 知识索引 | 调用索引入口 | 实现索引逻辑 |
| cron/系统自愈 | 编排和检查清单 | 实现 watcher / shell 脚本 |
| 文档与路径治理 | 维护 interface/checklist | 维护领域 API 与实现文档 |

### 禁止事项

- 不把 Rainevo 领域代码搬到 `skills/rainevo/agent_ops/*`。
- 不在 `agent_ops` 中复制 Wiki 编译、索引、自愈逻辑。
- 不引用不存在的旧入口；旧路径必须改为 `references/interface.md` 的 canonical 路径。
- 不把领域参数硬编码进 `agent_ops` 文档之外的执行脚本。

---

## 4. Canonical 入口

### Cron 任务登记

`~/.hermes/cron/jobs.json` 是 Hermes `cron` 的统一登记入口；工作区不再保留 `cron-jobs.json` symlink。

- 新增、迁移、禁用、改时间、改日志路径时，必须同步更新 `~/.hermes/cron/jobs.json`。
- 系统 crontab 任务已迁移到 Hermes cron；不要再新增系统 crontab 任务作为常规调度入口。
- 需要 agent、LLM、复核、Wiki 编译提炼、对话式总结或失败告警编排的任务保留在 Hermes cron。

### Heal 任务状态（~/.hermes/cron/jobs.json）

| 任务 | 调度 | 状态 | 说明 |
|------|------|------|------|
| `weekly-plan-monday` | 每周一 08:30 | ✅ 已启用 | 制定当周 PLAN：使用 Asia/Shanghai 当前日期的 ISO week 文件名，在稳定性维护、新功能吸收、数据/交易质量、Wiki/Rainevo 治理之间选择主线并拆解落地调试步骤 |
| `cron-heal-watcher` | 每天 1/7/13/19 点 | ✅ 已启用 | 轻量 cron 自愈：扫描失败 job → retry/opencode repair/opencode review/suspend |
| `system-heal` | 每天凌晨 4 点 | ✅ 已启用 | 重度系统自愈：收集 24h 未修复错误 → opencode 诊断 → opencode review |
| `wiki-heal` | 每天 5:00/17:00 | ✅ 已启用 | Wiki 保守自愈：修复 frontmatter、目录结构、索引等低风险问题 |

### 运行稳定性约定

- 张良使用 Codex runtime 时，运行时配置应为 `agentRuntime.id=codex` + `model.primary=openai-codex/<model>`，例如 `openai-codex/gpt-5.5`，以走 Codex OAuth 路径；`openai/<model>` 仅作为历史兼容形态，一致性巡检脚本可识别但不作为新配置首选。
- Hermes 内置 memory / memory-core 已退役：运行记忆、召回、长期上下文、知识进化与 Wiki 治理统一走 Rainevo。`agents.defaults.memorySearch`、`compaction.memoryFlush` 不应重新启用，`plugins.bundledDiscovery` 应保持 `allowlist` 以避免 `memory-core` 被兼容发现加载。
- Hermes 升级、`hermes doctor --fix` 或配置重写后，先用 `python3 -m skills.rainevo.cli recall "Hermes Runtime Config Guardrails"` 读取守护记忆，按其中清单恢复 memory-core 退役、张良 Codex route、groupChat visibleReplies、每日路由复盘轻量化等配置，再跑 smoke/doctor 验证。
- 纯命令型 Hermes cron 应优先使用 `payload.message` 的 `exec:` 前缀，并配合 `lightContext: true`、`toolsAllow: ["exec"]`，避免长日志灌入 agent 上下文。
- `星选资讯分析` 保留在 Hermes cron，但入口采用 `exec:bash .../run_xingxuan.sh` + `lightContext`；脚本自行负责日志和输出，不通过 agent 对话承载长结果。
- 当前 Hermes home canonical 路径为 `/Users/loyuruan/.hermes`。运行脚本、Skill 文档和 cron payload 不应再引用旧 Hermes workspace 路径；历史 memory/archive 文件可不做追溯改写。

稳定入口以 `skills/rainevo/agent_ops/references/interface.md` 为准。常用命令：

```bash
# Wiki 编译
python3 -m skills.rainevo.cli wiki compile --domain ai --limit 50

# Wiki 门禁：pending → compile → check → heal → recheck
python3 -m skills.rainevo.cli quality gate --domain ai --threshold 5 --post-check --auto-heal --json

# Wiki 一致性
python3 -m skills.rainevo.cli quality check --domain ai --json

# Wiki 自动修复
python3 -m skills.rainevo.cli heal wiki --domain ai --dry-run

# cron 自愈
python3 -m skills.rainevo.cli heal cron

# 知识索引
python3 -m skills.rainevo.cli index --domain ai --incremental

# 进化审计
python3 -m skills.rainevo.cli evolve audit --domain all --json

# Agent 一致性
python3 ~/.hermes/scripts/agents_consistency_check.py --json

# cron 健康
python3 ~/.hermes/scripts/cron_health_report.py
```

---

## 5. 一致性检查清单

执行巡检或改路径前，按 `skills/rainevo/agent_ops/references/checklist.md` 检查：

1. `AGENTS.md` / `~/.hermes/config.yaml` / `~/.hermes/cron/jobs.json` 的 agent 配置一致性。
2. `~/.hermes/cron/jobs.json` 中每个 `agentId` 是否存在。
3. Wiki raw / compiled / state 是否一致。
4. `templates/dispatch-seed-*.md` 是否存在且路径引用有效。
5. 文档引用路径是否漂移。
6. cron、shell、Python 脚本中的引用路径是否存在。

---

## 6. 相关文件索引

| 文件 | 路径 | 用途 |
|------|------|------|
| Rainevo Skill 入口 | `skills/rainevo/SKILL.md` | Rainevo 统一入口与模块索引 |
| 本模块说明 | `skills/rainevo/agent_ops/SKILL.md` | 跨 Agent 运维编排模块 |
| 接口契约 | `skills/rainevo/agent_ops/references/interface.md` | canonical 入口表 |
| 检查清单 | `skills/rainevo/agent_ops/references/checklist.md` | 一致性与路径漂移检查 |
| Rainevo 种子模板 | `templates/dispatch-seed-rainevo.md` | Wiki/记忆模块上下文与编译规范段落 |
| cron 任务登记 | `~/.hermes/cron/jobs.json` | Hermes cron 的统一登记入口 |
| cron jobs 配置 | `~/.hermes/cron/jobs.json` | 定时任务定义与 agentId 绑定 |
| 角色与路由规则 | `AGENTS.md` / `rules/routing.md` | 派工权威文件 |
| 运行时配置 | `~/.hermes/config.yaml` | Hermes 实际运行配置 |

---

## 触发短语

- agent_ops / 跨 Agent 运维 / 入口级聚合 / canonical 入口
- 上下文种子 / 派工前读取模板 / `--context-seed`
- wiki 编译门禁 / compile gate / compile check heal
- cron 自动修复 / cron 自愈 / system heal
- Wiki 自动修复 / wiki heal / wiki_consistency_check
- 一致性检查 / 配置校验 / agents 对齐检查 / 路径漂移
- Planner → Generator → Healer / Gate → Check → Heal
