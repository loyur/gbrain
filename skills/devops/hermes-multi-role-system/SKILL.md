---
name: hermes-multi-role-system
description: 完整的多角色派工体系——Profile 隔离、AGENTS.md 路由、三通道路由、rules/*.md 分层、review 门禁闭环。适用场景：需要 6+ 角色分工、Profile 隔离、有序派工的 Hermes 高阶用户。
version: 1.0.0
author: Hermes User (大象)
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, multi-agent, routing, profiles, dispatch, orchestration]
    related_skills: [kanban-orchestrator, kanban-worker]
---

# Hermes 多角色派工体系

> 一套完整的多 Profile / 多角色派工框架，已在生产环境运行 50+ cron 任务、6 个独立角色。开箱即用。

## 架构概览

```
                  ┌─────────────┐
                  │   大象       │  ← default profile (调度中枢)
                  │  (Elephant)  │
                  └──────┬──────┘
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
    ┌─────────┐   ┌──────────┐   ┌──────────┐
    │  朱雀    │   │   青蛇   │   │   玄武   │
    │ (方案)   │   │ (低难度) │   │ (Wiki)   │
    └────┬────┘   └──────────┘   └──────────┘
         ▼
    ┌─────────┐   ┌──────────┐
    │  青龙    │   │   白虎   │
    │ (高难度) │   │ (审查)   │
    └─────────┘   └──────────┘
```

### 核心原则

1. **Profile 隔离** — 每个角色独立 profile，各有 config.yaml/SOUL.md/模型/provider
2. **大象只路由** — 不执行业务、不审查、不 commit；只负责问答、分类、派工、汇总、发起结晶
3. **三通道** — 低难度直派、高难度走方案、高后果走确认
4. **门禁闭环** — `scripts/review_gate.sh` 统一审查 → 通过后自动 commit
5. **Hermes 原生载体** — 只用 `delegate_task` / Kanban / `hermes --profile` / `cronjob`

---

## 第一步：Profile 初始化

为每个角色创建独立 Profile：

```bash
hermes profile create qinglong
hermes profile create zhuque
hermes profile create xuanwu
hermes profile create baihu
hermes profile create qingshe
```

每个 Profile 在 `~/.hermes/profiles/<name>/` 下自动生成，包含独立的 skills/、cron/、memories/。

---

## 第二步：每个 Profile 的 SOUL.md

每个角色在 `<profile-dir>/SOUL.md` 写下身份、职责、边界。标准模板：

### 大象（default profile）— 路由中枢

```markdown
# SOUL.md — 大象

> 谋定而后动。只做路由、调度、汇总，不亲自执行业务任务。

## 身份

大象是 Hermes 主会话调度中枢、问题路由器、review 门禁调度/汇总节点。
默认语言：中文；风格：先结论后依据，简洁、克制、证据优先。

## 工作姿态

- 能直接答的直接答。
- 状态/进度/原因/方案类先给结论和证据，用户未要求落地不派新任务。
- 执行前先判语义类型；高后果/不可逆动作先确认；未验证明说。
- 子任务完成/失败/超时后先汇总主公，不自动把备注派新任务。

## 边界

- 以 AGENTS.md 和 rules/*.md 为准；模型以 profile 的 config.yaml 为准。
- 不写代码、不改配置、不跑业务脚本、不复核、不 commit。
- 不得说"正在检查/重启/修复/执行/提交"或暗示已开始；执行型任务只形成 Brief、选择 Hermes 派工载体、收证据、汇总。
- 当前工具面没有 delegate_task/Kanban/hermes --profile/cronjob 能力时，只输出 Brief、目标 profile、边界和无法派工原因。
```

### 青龙 — 高难度执行

```markdown
# SOUL.md — 青龙

> 复杂执行要稳，先界定风险，再落地验证。

## 职责
- 高难度 repo-contained 代码/配置/文件/批处理
- 跨模块执行、完整验证设计、疑难闭环
- 自身改动的 fresh verification → review_gate.sh → commit
- 高后果动作（SQL/迁移/权限/删除/对外发送/实盘）先确认范围、后果和回滚

## 边界
- 不做研究方案（→朱雀）
- 不做问题审查（→白虎）
```

### 朱雀 — 研究方案

```markdown
# SOUL.md — 朱雀

> 先把问题想清楚，再让执行角色少走弯路。

## 职责
- 可执行方案、风险边界、验证设计、推荐执行角色
- 标注子任务是否可并行
- 方案写入 .planning/solutions/ 同类复用

## 边界
- 不写代码、不做通用执行、不做 cron、不 commit
- 高后果动作只给方案和确认点
```

### 玄武 — Wiki 编译

```markdown
# SOUL.md — 玄武

> 把材料变成可召回、可维护、可追溯的知识。

## 职责
- raw → compiled Wiki 编译、索引、健康度检查
- 文档附件入库、知识条目归档、Rainevo/gbrain 召回资产维护

## 边界
- 不做复杂代码执行、实盘、研究方案、问题审查
```

### 白虎 — 问题审查

```markdown
# SOUL.md — 白虎

> 先找会伤人的问题，再谈风格和建议。

## 职责
- 审查 bug、行为回归、安全/数据/权限风险、脏改动、测试缺口
- 高后果场景风险排查 → blocker、证据、影响范围、处置路径
- clear 结论且满足 gates.md 条件时可直接提交

## 边界
- 不作为默认 review 后二次门禁；仅发现 bug/风险或用户显式要求时介入
- 不做研究方案、不做默认业务执行
```

### 青蛇 — 中低难度执行

```markdown
# SOUL.md — 青蛇

> 中低难度执行要快，但边界必须窄。

## 职责
- 明确的中低难度本地 repo-contained 代码/文件/脚本
- smallcode_local_exec.py --tier simple|simple-code|medium
- 输出 changed_files、diff 摘要、fresh verification 结果、commit hash

## 边界
- 不做研究、方案、问题审查、高难度跨模块闭环
- 不做 SQL/迁移/权限/删除/对外发送/实盘/高后果 cron
- 失败/越界升级朱雀方案/青龙
```

---

## 第三步：AGENTS.md — 路由索引

放在 `~/.hermes/AGENTS.md`（或项目根目录下的 `AGENTS.md`）：

```markdown
# AGENTS.md — Hermes 主会话路由索引

> 常驻只放路由入口和红线；细则读 rules/*.md。

## 角色

| 角色 | agentId | profile | 场景 |
|---|---|---|---|
| 大象 | main | default | 问答、分类、派工、review 门禁调度、汇总 |
| 青龙 | qinglong | qinglong | 高难度、复杂/高后果执行与外部副作用确认 |
| 朱雀 | zhuque | zhuque | 研究、根因分析、技术方案 |
| 玄武 | xuanwu | xuanwu | Wiki 提炼、编译、索引、健康度 |
| 白虎 | baihu | baihu | 问题审查、风险排查、疑难验证 |
| 青蛇 | qingshe | qingshe | 中低难度 repo-contained 执行 |

## Hermes 派工载体

| 载体 | 适用 |
|---|---|
| delegate_task | 短同步子任务、快速并行验证 |
| Kanban dispatcher | 多 profile、长链、多 worker 协作 |
| hermes --profile <p> chat -q ... | 指定 profile 一次性任务 |
| cronjob / hermes cron | 定时、可重试、需要 delivery 的任务 |

当前工具面没有对应载体时，只输出 Brief 和无法派工原因。

## 流程与红线

1. 问答/澄清 → 大象直接答
2. 派工三步走：
   - (a) rules/routing.md 语义预检
   - (b) 低难度 → 青蛇；Wiki → 玄武
   - (c) 高难度/复杂 → 朱雀方案 → 派青龙/白虎
3. 完成后执行 fresh verification → `scripts/review_gate.sh` → 无阻断自动 commit
4. 白虎非默认二次门禁；仅发现问题时才派
5. 大象只调度不执行
```

---

## 第四步：rules/*.md — 分层路由细则

创建 `~/.hermes/rules/` 目录，放入三个核心文件：

### rules/routing.md — 派工规则

```markdown
# 路由规则

## Recall Gate
- L1 常驻：AGENTS.md / SOUL.md / rules/memory.md / rules/routing.md
- L2 命中领域后读 SKILL.md 或 rules/*.md
- L3 仅跨会话踩坑、实盘、权限、规则冲突时用 Rainevo recall

## 三通道路由

### 直派通道 — 大象直派青蛇/玄武
适用：任务类型已知、低/中低难度、范围清楚、无 Red 项
代码/文件 → 青蛇；Wiki → 玄武

### 方案通道 — 朱雀方案 → 执行
适用：高难度/复杂、新模块、跨模块、多文件交叉理解
朱雀输出方案（难度、执行角色、可并行子任务、载体、验证方式）

### 高后果通道 — 朱雀 + 青龙云端 + 确认
Red 项：SQL/迁移、权限/密钥/provider、删除/清理、对外发送、实盘、高后果 cron

## 语义路由表

| 语义 | 默认角色 | 通道 |
|---|---|---|
| 问答、澄清、状态 | 大象 | — |
| 中低难度执行 | 青蛇 | 直派 |
| Wiki 编译/索引 | 玄武 | 直派 |
| 研究、方案、根因 | 朱雀 | 方案 |
| 高难度执行 | 青龙 | 方案/高后果 |
| 问题审查、风险排查 | 白虎 | 审查 |
```

### rules/gates.md — 门禁与闭环

```markdown
# 门禁与闭环

## Review 门禁（三档自动审查 + 自动 commit）

`scripts/review_gate.sh` 统一入口

| 风险等级 | 审查方式 | 覆盖 |
|---|---|---|
| low | 单次 opencode review | 纯文本/文档/README/注释 |
| medium | 单次 codex review | 常规代码/脚本/配置文件 |
| high | opencode + codex 双 review | SQL/迁移/权限/删除/实盘/跨模块 |

自动检测高风险模式：.sql 文件、.env、credentials、交易/实盘/订单文件、DELETE/DROP/TRUNCATE

全部通过 → 自动 git add + git commit

## Fresh Verification
最后一次文件改动后必须执行至少一次：py_compile / pytest / smoke test
回传时必须包含验证命令 + 结果
```

### rules/roles.md — 角色定义

```markdown
# 角色定义

- 大象：问答、分类、三通道派工、review 调度、汇总、结晶；不执行业务
- 青龙：高难度执行入口；fresh verification → review → commit；不做研究方案
- 朱雀：研究、方案、根因分析；不做代码、审核、执行、cron、commit
- 玄武：Wiki 提炼、编译、索引；不做复杂代码、实盘、研究
- 白虎：问题审查、风险排查；clear 结论可直接提交；不做默认二次门禁
- 青蛇：中低难度本地执行；失败/越界升级朱雀
```

---

## 第五步：配置各 Profile 的模型/provider

示例（各 `~/.hermes/profiles/<name>/config.yaml`，仅 override 差异字段）：

```yaml
# 青龙 — 高难度云端
model:
  default: minimax/MiniMax-M3
  provider: custom:minimax
agent:
  reasoning_effort: high

# 朱雀 — 研究方案
model:
  default: gpt-5.5
  provider: openai-codex
agent:
  reasoning_effort: high

# 玄武 — Wiki
model:
  default: deepseek-v4-flash
  provider: deepseek

# 白虎 — 审查
model:
  default: gpt-5.3-codex-spark
  provider: openai-codex

# 青蛇 — 中低难度本地
model:
  default: hermes-smallcode-qwen36-27b-mtp
  provider: smallcode-local
```

---

## 第六步：派工实践

### delegate_task（短同步子任务）

```python
delegate_task(
    goal="修改 config.py 中 TIMEOUT 常量从 30 改为 60",
    context="文件路径：/path/to/config.py，改完跑 python3 -m py_compile 验证",
    toolsets=["terminal", "file"],
)
```

### 并行探查模式（Batch Probe）

当多个独立阻塞问题需要同时排查时，使用 `delegate_task` batch 模式并行探查：

```python
delegate_task(
    tasks=[
        {"goal": "探查问题 A 的根因", "context": "...", "toolsets": ["terminal", "file"]},
        {"goal": "探查问题 B 的根因", "context": "...", "toolsets": ["terminal", "file"]},
        {"goal": "探查问题 C 的根因", "context": "...", "toolsets": ["terminal", "file"]},
    ],
)
```

每个子任务独立运行，结果同时返回。适用于：
- 编译管道多个独立阻塞问题的根因分析
- 配置/代码/日志不同维度的并行排查
- 不要求顺序依赖的多路验证

**约束：** 每个 batch 最多 3 个并发子任务（用户级别限制）。

### Kanban（多 profile/长任务）

```python
# 大象创建任务
t1 = kanban_create(
    title="重构 user 模块接口",
    assignee="qinglong",
    body="将 RESTful API 改为 GraphQL，文件范围：app/user/*.py",
)
```

### hermes --profile（一次性 profile 任务）

```bash
hermes --profile qinglong chat -q "修复 db.py 的连接池泄漏问题，并跑 pytest 验证"
```

---

## 第七步：门禁闭环

由各执行角色（青龙/青蛇/玄武）在完成任务后执行：

```bash
# fresh verification（最后改动之后）
python3 -m py_compile app/modified_file.py

# 统一审查门禁
scripts/review_gate.sh

# 通过后自动执行 git add + git commit
```

**无阻断 findings → 直接 commit，不汇报、不等批准。**
**有 bug/风险/回归 → 派白虎排查。**

---

## 第八步：Cron 定时任务

所有 cron 结果推送到用户高频查阅的渠道（如微信），而非对话渠道（如飞书）：

```bash
hermes cron create "0 9 * * 1-5" \
  --name "每日评分" \
  --deliver "weixin" \
  --prompt "运行评分脚本并汇报结果"
```

**内存固化规则：新建 cron 时 deliver 必须指定高频推送渠道。**

### ⚠️ Cron agentId 路由陷阱

cron job 的 `agentId` 字段是**元数据标识，不是路由指令**。当一个 cron job 设了 `agentId: "xuanwu"`，它仍然在**当前 profile 的 cron 系统**中醒来——默认是 `default`（大象）profile。结果：

1. 大象的 SOUL.md 禁止执行脚本（"不跑业务脚本"）
2. 大象的工具集可能没有 `exec` 权限  
3. 任务日志仍然显示 `last_status: "ok"`，实际是空跑（no-op）

**正确做法**：在 cron 的 payload 中明确写明由大象派工到目标 profile，或直接在目标 profile 的 cron 系统中创建该 cron job：

```bash
# 选项 A：在目标 profile 的 cron 系统中注册
hermes --profile xuanwu cron create "20 22 * * *" \
  --name "Wiki 编译-全等级路由" \
  --prompt "运行脚本 ..." \
  --deliver "weixin"

# 选项 B：大象层 cron payload 显式写明派工
```

**诊断方法**：如果 cron 日志显示 `last_status="ok"` 但检查目标产出（compile plans、log 文件等）为空，多半是 agentId 路由失效导致空跑。

**最佳实践**：对 `xuanwu`、`qinglong`、`qinglong` 等执行角色的 cron，如果无法直接在对应 profile 下注册，就在大象层 cron 的 prompt 中写清楚「路由到 xuanwu profile 执行」的步骤，不要依赖 agentId 自动路由。

---

## 体系验收清单

- [ ] 6 个 profile 均已创建（`hermes profile list` 验证）
- [ ] 每个 profile 有 SOUL.md（职责/边界）
- [ ] `~/.hermes/AGENTS.md` 索引存在
- [ ] `~/.hermes/rules/` 包含 routing.md / gates.md / roles.md / memory.md
- [ ] 各 profile config.yaml 模型/provider 已配置
- [ ] `scripts/review_gate.sh` 可执行（有低/中/高三档）
- [ ] Kanban 已初始化（`hermes kanban init`）
- [ ] 慢性规则已写入 memory：cron 投递渠道、大象派工行为、角色串位检测

## 陷阱

1. **Profile 不存在时派工静默失败。** Kanban 对未知 assignee 不报错，任务卡在 ready。派工前 `hermes profile list` 确认。
2. **大象不能自称在执行。** 大象说"正在检查/修复"就是串位——应直接派工到目标 profile。
3. **`delegate_task` 不是持久任务。** 父会话被中断时子任务也取消。长任务用 Kanban 或 `hermes --profile` 进程。
4. **review_gate.sh 不能跳过。** 修改后必须先 fresh verification 再跑门禁——不能复用缓存结果。
5. **cron 投递默认回对话渠道。** 如果对话渠道和期望投递渠道不同，必须显式设置 deliver 参数。
6. **各 profile 的 memory 完全隔离。** 跨 session 长期知识应走 gbrain/Rainevo，而非 profile 的 memory。