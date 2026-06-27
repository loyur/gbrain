---
name: hermes-multi-role-system
description: 完整的多角色派工体系——Profile 隔离、AGENTS.md 路由、三通道路由、rules/*.md 分层、review 门禁闭环。适用场景：需要 6+ 角色分工、Profile 隔离、有序派工的 Hermes 高阶用户。
version: 1.1.0
author: Hermes User (大象)
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, multi-agent, routing, profiles, dispatch, orchestration]
    related_skills: [kanban-orchestrator, kanban-worker]
---
> 🔁 路由决策 skill：`skills/devops/hermes-routing-brain/SKILL.md`（轻量派工推理）
> 本 skill 作为完整体系参考，不适合路由时快速加载。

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
    ┌─────────┐   ┌──────────┐
    │  朱雀    │   │   玄武   │
    │ (方案)   │   │ (Wiki)   │
    └────┬────┘   └──────────┘
         ▼
    ┌─────────┐   ┌──────────────────┐
    │  青龙    │   │       白虎        │
    │ (高难度) │   │ (审查+L1 执行)   │
    └─────────┘   └──────────────────┘
```

### 核心原则

1. **Profile 隔离** — 每个角色独立 profile，各有 config.yaml/SOUL.md/模型/provider
2. **大象只路由** — 不执行业务、不审查；只负责问答、分类、派工、汇总、发起结晶。自己的变更（rules/AGENTS/SOUL/skills 等非业务文件）允许走 `scripts/review_gate.sh` 后自动 commit。
3. **三通道** — 低难度直派、高难度走方案、高后果走确认
4. **门禁闭环** — `scripts/review_gate.sh` 统一审查 → 通过后自动 commit
5. **Hermes 原生载体** — 只用 `delegate_task` / Kanban / `hermes --profile` / `cronjob`

---

## 白虎边界（主公 2026-06-14 明确；2026-06-21 青蛇物理合并进白虎）

> **2026-06-21 角色合并（物理合并）**：原「青蛇 `qingshe`」已物理合并进白虎，`profiles/qingshe/` 目录已删除。白虎单一 `baihu` profile：主模型 qwen27b（本地 Ollama :11434），fallback deepseek-v4-flash（云端 opencode-go）。白虎同时承担：
> - **审查**：仅排查/审查、疑难验证、SIGKILL 阻断下 commit 收口。
> - **L1 简单执行**（原青蛇职责）：中低难度 repo-contained 执行（配置变更/单文件改/调用点迁移/shim 编写）。
>
> `agentId` 统一为 `baihu`。大象按任务语义派工：审查任务或 L1 简单执行都派白虎（单一 profile）。

- **白虎审查 = 仅排查/审查**；审查中发现的问题可自行修复（走 review gate）。
- 独立的"修某个 bug"任务仍按难度派青龙/白虎（L1 简单）。
- 大象的"自修 + review gate + auto commit"特权（rules/AGENTS/SOUL 变更）**不**适用于白虎——白虎 review 仓库 dirty 改动后，修复动作由执行角色承担。

## 朱雀权限/主责（主公 2026-06-15 重新明确：收回执行权限）

- **朱雀权限 = 研究与方案输出**——无执行/提交/外部副作用权限；不改代码/配置，不跑脚本，不 commit，不做 SQL/迁移/凭证/provider 轮换、删除/清理/重启、对外发送、实盘或 cron。
- **朱雀主责 = 研究/方案/根因复盘**——主公特别指定或其他角色连续 2 次失败升级时，也只派朱雀研究、定位根因、重出方案。
- 中高难度、高难度、跨模块、高后果任务全部由青龙执行；如需方案，朱雀先出方案，青龙再落地。
- 朱雀的 crystallize 用 `mcp_rainevo_put_page` 兜底（朱雀工具面无 terminal/code_execution）。

## 跨 profile 写规则


- `skills/rainevo/memory/macwiki/...` 属于 default profile；玄武/朱雀/白虎写时触发 cross-profile soft guard。
- 处置：派 default profile (m3) 写；**不**放宽其他 profile SOUL。

## 角色路由细化（主公 2026-06-14 明确）

| 角色 | 边界 | 工具链 | 典型任务 |
|---|---|---|---|
| **大象** | 路由、派工、汇总、结晶；不执行业务 | — | 问答 / 派工 Brief / 汇总 / 自己变更（rules/AGENTS/SOUL） |
| **白虎** | 审查/风险排查/疑难验证 + L1 简单 repo-contained 执行（原青蛇职责）；**例外**：主公明确授权时可做 commit 收口——SIGKILL 家族阻断场景 | qwen27b（本地 Ollama :11434，SmallCode CLI）+ fallback deepseek-v4-flash（云端 opencode-go，审查兜底） | L1 执行（SmallCode CLI）/ review dirty 改动 / 风险排查 / 验证 bug 修复 / SIGKILL 阻断下 commit 收口 / 配置变更 / 单文件改 / shim 编写 |
| **青龙** | 中高难度 / 高难度 / 跨模块 / 高后果 / 复杂集成；**仅次于朱雀的第二强模型**（GLM-5.2 1M ctx，主公 2026-06-18 授权全工具） | web, code_execution, delegation, cronjob, messaging, clarify, memory, session_search；timeout=1800s；禁 browser/vision/image_gen/tts/computer_use | 凭证轮换 / 多文件交叉 / provider 切换 / cron 注册 / 方案设计兜底（朱雀 429 时） |
| **玄武** | Wiki 编译 / 索引 / 健康度 | Rainevo cli + 显式调 skills/xunfei/ | AI wiki 重组 / 8 类固定 / finance compile |
| **朱雀** | **顶级模型：主责=研究/方案/根因复盘，权限=研究与方案输出**（2026-06-15 主公重新明确）：无执行/提交/外部副作用权限；不接手执行型任务 | mcp_rainevo_put_page 兜底 crystallize | 出方案 / 错误 root cause / 大重构设计 / 失败复盘 |

**关键澄清**（主公多次重申，2026-06-15 进一步明确）：
1. **白虎审查 ≠ 修复者**。白虎排查发现问题后，**修复动作转青龙/白虎（L1 简单执行）**。
2. **错误复盘升级到朱雀**。同一任务同一执行者连续失败 2 次 → 派朱雀调查根因 + 出新方案，随后派青龙执行落地。
3. **大象的"自修 + review gate + auto commit"是"大象自己 SOUL 的变更"**（rules/AGENTS/SOUL）；**不**是白虎的特权。
4. **朱雀 = 顶级模型：主责=研究/方案/根因复盘，权限=研究与方案输出，无执行/提交/外部副作用权限**（2026-06-15 主公重新明确）。主公特别指定或 2 次失败升级时，也只派朱雀研究/出方案；执行落地统一交青龙。

### ⚠️ Pitfall A: Wiki 类任务直派玄武，不要默认派青龙（主公 2026-06-22 实战纠正）

**写代码 + Wiki 入库 混合任务易误派青龙**：当任务包含「写 Python 脚本 + 跑 sweep + 入 `finance/compiled/<industry>/`」时，直觉派青龙（写脚本 + 跑 sweep 听起来是执行活），但**主责 = 玄武**（入 wiki 是 Wiki 维护职责）。

主公原话："不要什么任务都派青龙，要经过派工路由。"

**正确路由**（看任务目标而不是任务形式）：
| 任务目标 | 主责角色 | 理由 |
|---|---|---|
| 往 `compiled/<industry>/` 入 wiki（含 finance/ai/reading/note 任一） | **玄武** | Wiki 维护是玄武本职；不论是否包含代码改动 |
| 跑 sweep dry-run 不入 wiki | 青龙 | 验证类执行 |
| 改 `rainevo_reading/` 模块代码 + 测试 | 青龙 | reading 模块主责青龙 |
| 改 reading 模块代码且涉及入库路径 | 玄武（先） | 入库是 Wiki 维护边界 |
| 研究 Wiki 维护方案 / 6 重门参数 / 关键词矩阵 | 朱雀 | L4 研究方案 |

**玄武 skill 范围**（已在路由表）：AI wiki 重组 / 8 类固定 / **finance compile** / 索引 / 健康度。
**玄武 SOUL**：`profiles/xuanwu/SOUL.md` "把材料变成可召回、可维护、可追溯的知识"。

**派工前自检清单**：
- [ ] 任务目标是"往 `~/.hermes/skills/rainevo/memory/macwiki/<dir>/` 写文件"吗？ → 玄武
- [ ] 任务目标是"调用 gbrain / Rainevo / Rainevo crystallize"吗？ → 玄武
- [ ] 任务目标是"跑脚本 / 改 cron / 改 config / 凭证轮换"吗？ → 青龙
- [ ] 任务目标是"出方案 / 根因 / 技术取舍"吗？ → 朱雀

参考案例（2026-06-22 finance industry wiki sweep）：
- 大象先派青龙跑 5 步全套 → 青龙 timeout 600s
- 拆 Step 1 派青龙 → OK（commit `c61bbcc8`）
- 拆 Step 2A dry-run 派青龙 → 连续 2 次 timeout
- **主公纠正**："不要什么任务都派青龙，要经过派工路由"
- 改派玄武 → 完成脚本并行化（commit `dc50c597`，dry-run 72.7s / 7 维度 244 候选）+ 收尾 review_gate + commit + 飞书
- 玄武抽检 12-15 条候选质量 → 推荐主公拍板实跑

### ⚠️ Pitfall B: `delegate_task` background 600s timeout 硬上限 + 拆任务原则

**`delegate_task` background 模式 timeout = 600s 硬上限（不可配）**。任何 subagent 任务必须确保 ≤ 600s（10min）完成。

实测算时参考：
- 简单 IO + 单脚本调用：< 5min
- 改代码 + smoke test + commit：~5-15min（临界）
- 跑 sweep / 长批处理 / 多 API 调用：极易超 600s

**拆任务原则**（MEMORY "派工偏好 wiki N 项 follow-up 全部逐项落地串行"，"小项~10-15min大项~30-60min"）：
- 单次派工估算 ≥ 10min → **必拆**
- 拆成 5min / 5min / 5min / ...（每段 ≤ 10min 安全）
- 拆任务边界 = 验证节点之间拆（review_gate / commit / 飞书）

**自适应降级策略**（subagent 内部 Brief 必含）：
- 5min 内 1 个子任务未完成 → 降为更小粒度（少维度 / 少关键词 / 单 keyword）
- 10min 内仍未完成 → 停下报大象（不要硬撑 timeout）

**root cause 诊断**（subagent timeout 时大象自检）：
1. `git status --short scripts/` 看是否有部分产物（脚本 / 报告）
2. `ls -la /tmp/<task>_*.md /tmp/<task>_*.json` 看是否有输出文件
3. `ps aux | grep -E "(python|fxbaogao)"` 看是否有残留进程
4. 看脚本本身的执行时间估算（API 慢 + 顺序执行 = timeout）

**常见根因 + 修法**：
- 顺序执行 N×M 子任务 > 600s → ThreadPoolExecutor 并行化（朱雀方案 → 青龙/玄武实施）
- 单 API 调用慢（fxbaogao 5xx 错误 → hang）→ 加 try/except + retry + timeout 参数
- 输出文件未生成 → main() 末尾强制 write_text() 到 stdout + tmp 文件（避免 stdout 丢失）

参考案例：2026-06-22 finance_industry_sweep.py 改造：
- 现状：顺序 for industry × for keyword ≈ 30-40min > 600s → 3 次 timeout
- 朱雀出 ThreadPoolExecutor 7×5 并行化方案（`~/.hermes/plans/finance-industry-sweep-parallelize-20260622.md`）
- 玄武实施：commit `dc50c597`，dry-run 72.7s / 7 维度 244 候选（~25 倍提速）
- 玄武抽检 12-15 条候选质量 → 推荐实跑

参考 skill：`kanban-orchestrator`（拆任务 + 派工）+ `kanban-worker`（pitfall + edge cases）。

#### ⚠ Pitfall B.1: 600s timeout 反复出现时的根因细分（2026-06-23 Rainevo 体检 5 项落地实战）

**3/3 subagent 同 session 内 timeout**（白虎 P3 / L1 / P3.5、玄武 onboarding）—— 不是偶然，是模式。

**已知 hang 触发器**：
- `mcp__rainevo__find_orphans` 返回 2.3MB 大数据 → MCP 序列化 + subagent 解析慢
- `gbrain autopilot --install` 涉及 launchd plist 写入 + load → subprocess 复杂
- `gbrain onboard --check --explain` 调用多个内置 phase handlers → chain 复杂
- `gbrain reindex --markdown` 逐 page 跑 embed → 撞 bge-m3 context length 后卡死
- `gbrain dream` 全 cycle 多 phase → embed 阶段撞 context length

**应对（按优先级）**：
1. **载体切换**：长任务改 `terminal(background=true, notify_on_complete=true)`，不消耗 LLM token、不被 600s 限制；适合"跑命令等结果"场景（`gbrain reindex/dream/onboard`）。
2. **MCP → CLI**：subagent 调 `gbrain` CLI 替代 MCP 工具（CLI 直接 SQL，更快 + 更可控）。例：`mcp__rainevo__find_orphans` → `gbrain orphans --type X --json | head -N`。
3. **拆任务到 5-8min 粒度**：即使 gbrain 子命令本身快，subagent 还会跑抽样+psql+写文件，多次叠加超 600s。拆"白虎 L1 修复"为"L1 主体 + L1.5 commit 收口"两步。
4. **Brief 强制**：
   - "如 gbrain 命令卡住超过 30s，立刻 abort 继续下一条，不要硬撑"
   - "抽样数量先小（30 而非 50），超时再缩"
   - "Strict timeout 边界：每条操作前加 `timeout 60` wrapper"

**root cause 诊断升级**（subagent timeout 时大象自检 add-on）：
- `gbrain <cmd> 2>&1 | head -5` 直接验证命令本身是否卡
- 查 `~/.gbrain/*.log` 看 daemon/launchd 状态
- 查 `~/.hermes/cron/output/<job_id>/latest.md` 看历史执行

参考案例：2026-06-23 Rainevo 体检 5 项落地：
- 玄武 P0 reindex 后台 21min 跑 0.5% + 撞 bge-m3 → kill
- 改 P0' dream EXIT=0，但效果有限（brain_score 仍 54）
- 白虎 P3 mcp find_orphans 600s timeout → 改 gbrain CLI 重做
- 白虎 L1 autopilot --install + review_gate 600s timeout → 拆 L1 + L1.5

#### ⚠ Pitfall B.2: subagent "completed" 但没写出文件 — `max_iterations` 截断（2026-06-23）

**症状**：subagent `status=completed`、`exit_reason=max_iterations`，但目标文件 `/tmp/<report>.md` 不存在。

**根因**：subagent 在 final response 前需要 write_file 落盘，但工具迭代次数用完。

**大象补救模式**：
1. 检查 subagent summary 是否含完整数据（多数情况有，summary 会包含表格/JSON 草稿）
2. 大象用 `write_file` 替 subagent 写报告（基于 summary 数据 + 已有产物文件）
3. 大象用 `read_file /tmp/<subagent-tmp>/data.json` 抢救中间产物
4. 不重派（避免二次超时）

**预防**（Brief 必含）：
- "**强制**：所有产出（报告 / JSON / md）必须 write_file 落盘，**早写增量**而不是最后才写"
- "summary 里不要展开大段表格，只回传关键行 + 文件路径"
- "如果写文件卡住，立刻 dump 到 stdout 让大象兜底"

参考案例：白虎 P3 / P3.5 都遇到这模式：
- summary 含完整 30 行表 + JSON 草稿
- 大象基于 summary 写 `/tmp/orphan-sample-report-v2-20260623.md` + `/tmp/link-injection-list-20260623-v2.json`
- 派下一轮玄武 P1.5 时直接喂 JSON v2，无需重派白虎

#### ⚠ Pitfall B.3: subagent 输出 slug 必须 psql 验证后再写入 JSON（2026-06-23 Rainevo P3 vs P3.5）

**症状**：subagent 凭标题猜测 slug（如 `skills/dayinxisheng/SKILL.md`）写入 JSON → 玄武执行时 0/13 失败（slug 不存在）。

**强制规则**（所有"产出 machine-readable slug list"任务 Brief 必含）：
```
【硬规则】每个 slug 写入 JSON 前必须用 psql / gbrain get 验证存在：
  psql -h localhost -U loyu -d gbrain -t -c \
    "SELECT slug FROM pages WHERE deleted_at IS NULL AND slug = '<slug>';"
  输出非空 → 写入；空 → drop 或替换。
JSON 每条带 verified_at 时间戳便于审计。
```

**psql 双端验证**：
- orphan_slug 真实存在（id 非空, deleted_at IS NULL）
- target_slug 真实存在（同上）

**反例**（P3 失败）：subagent 凭标题 `回望-skill` 推断 slug `skills/dayinxisheng/SKILL.md`——实际 DB 中是 `skills/skill`。13 条 0 成功。
**正例**（P3.5）：强制 psql 双端 + 30/30 成功 + 30/30 link 注入。

#### ⚠ Pitfall B.4: 白虎 L1 + L1.5 拆 commit 收口模式（2026-06-23）

**症状**：白虎 L1 修复 autopilot 完成全部 5 步操作（重写 wrapper + reinstall plist + cron 兜底 + 验证），但未 commit；working tree 堆积 424 项其他任务的 D 文件。

**问题**：`git add -A` 会把其他 D 文件一起提交，违反"gitignore 的不 commit"主公铁律（2026-06-14 明确）。手动 `git add <single-file>` 是规范路径。

**拆任务模式**：
- **L1**：执行主体（重写 wrapper / reinstall plist / 加 cron）— **不 commit**
- **L1.5**：白虎自收口（review_gate scoped via `CODEX_REVIEW_PATHS` 只覆盖白虎产物 → git add 单文件 → commit → verify）

**Brief 模板**（L1.5 必含）：
```
git add profiles/xuanwu/config.yaml scripts/cron/no_agent/<id>.sh  # 单文件
git commit -m "fix(rainevo): <具体描述>"
```
**禁止**：`git add -A` / `git add .` / `git add profiles/xuanwu/`（整个目录）

参考 commit：`9121b748 fix(rainevo): restore autopilot daemon wrapper + add dream fallback cron`（+61/-1）

## 汇报格式标准（主公 2026-06-14 确认 "你定标准"）

两段式 + 跑/完/阻计数 + 关键行：

```
🏃 N跑 | ✅ N完 | ⏸ N阻

关键：
- ✅ <标题>（<关键数据>）
- 🏃 <标题>（pid XXXXX、xx分钟）
- ⏸ <标题>（原因 + 等主公/等结果）
```

**规则**：
- 默认不汇报（按 SOUL.md）；被问起/出错/阻塞/被决策时再报
- 计数仅列**当前 session** 内
- 关键行 ≤ 5 条；每条一行
- **不**展开 diff / **不**打印 key / **不**展开日志
- 完成时用 ✅ + 标题（关键数据）；跑中用 🏃 + pid + 预估；阻塞用 ⏸ + 原因
- 不通过大段文字解释，**让主公扫一眼**就懂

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
- 不写代码、不改配置、不跑业务脚本、不复核。
- 自己的变更（rules/AGENTS/SOUL/skills 等非业务文件）允许走 `scripts/review_gate.sh`，通过后自动 commit。
- 不得说"正在检查/重启/修复/执行/提交"（指业务任务）或暗示已开始；执行型任务只形成 Brief、选择 Hermes 派工载体、收证据、汇总。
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

### 朱雀 — 顶级模型：研究/方案/根因复盘（无执行权限）

```markdown
# SOUL.md — 朱雀

> 顶级模型+最强大角色：**主责=研究/方案/根因复盘**，**无执行/提交/外部副作用权限**（2026-06-15 主公重新明确）。

## 职责
- 可执行方案、风险边界、验证设计、推荐执行角色
- 标注子任务是否可并行
- 方案写入 .planning/solutions/ 同类复用
- 2 次连续失败的任务失败复盘和新方案
- 明确推荐执行角色；中高难度、高后果执行统一推荐青龙

## 边界
- **不接手执行型任务/问题**——大象不得把执行型任务或高后果任务派给朱雀落地
- 主公特别指定（"派朱雀"/"让朱雀做"/"让朱雀修"等）或其他角色连续 2 次失败升级时，也只做研究/方案/根因复盘
- 不做代码、配置、SQL、迁移、凭证、删除、重启、对外发送、实盘、cron、commit
- 不作为默认 review；问题审查交白虎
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

### 白虎 — 问题审查 + 排查修复

```markdown
# SOUL.md — 白虎

> 先找会伤人的问题，然后亲手收拾。

## 职责
- 审查 bug、行为回归、安全/数据/权限风险、脏改动、测试缺口
- 高后果场景风险排查 → blocker、证据、影响范围、处置路径
- 排查后**自行修复**并走 `scripts/review_gate.sh` + commit，不回派青龙
- clear 结论且满足 gates.md 条件时可直接提交

## 边界
- 不作为默认 review 后二次门禁；仅发现 bug/风险或用户显式要求时介入
- 不做研究方案（→朱雀）
- 走 hermes 内置 `openai-codex` OAuth 鉴权（与朱雀同套），不消耗 OpenAI API key
- profile 现状：启用 `code_execution`（供 SmallCode CLI 调 terminal），禁用 `web`；`terminal` + `write_file` + `patch` 齐全——足够「排查后自行修复」+ SmallCode L1 执行流程
```

> **2026-06-21 合并补充（物理合并）**：白虎单一 `baihu` profile 同时承担审查与原青蛇的 L1 简单执行职责。主模型 qwen27b（本地 Ollama :11434，SmallCode CLI 执行），fallback deepseek-v4-flash（云端 opencode-go，审查兜底）。L1 执行用 `smallcode_local_exec.py --tier simple|simple-code|medium` 生成受限 diff；审查任务经大象 Brief 指定 `--model` 覆盖或派青龙。失败/越界升级朱雀方案/青龙。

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
| 白虎 | baihu | baihu | 问题审查、风险排查、排查后自行修复 + L1 简单 repo-contained 执行（原青蛇职责） |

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
   - (b) 低难度 → 白虎（L1 执行，`qingshe` profile）；Wiki → 玄武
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

### 直派通道 — 大象直派白虎(L1 执行)/玄武
适用：任务类型已知、低/中低难度、范围清楚、无 Red 项
代码/文件 → 白虎（`qingshe` profile，本地兜底）；Wiki → 玄武

### 方案通道 — 朱雀方案 → 执行
适用：高难度/复杂、新模块、跨模块、多文件交叉理解
朱雀输出方案（难度、执行角色、可并行子任务、载体、验证方式）

### 高后果通道 — 朱雀 + 青龙云端 + 确认
Red 项：SQL/迁移、权限/密钥/provider、删除/清理、对外发送、实盘、高后果 cron

## 语义路由表

| 语义 | 默认角色 | 通道 |
|---|---|---|
| 问答、澄清、状态 | 大象 | — |
| 中低难度执行 | 白虎（`qingshe` profile） | 直派 |
| Wiki 编译/索引 | 玄武 | 直派 |
| 研究、方案、根因 | 朱雀 | 方案 |
| 高难度执行 | 青龙 | 方案/高后果 |
| 问题审查、风险排查 | 白虎（`baihu` profile） | 审查 |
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
- 白虎：问题审查、风险排查、自行修复（排查后走 review gate，不回派）+ L1 简单 repo-contained 执行（原青蛇职责）；clear 结论可直接提交；不做默认二次门禁；失败/越界升级朱雀
```

---

## 第五步：配置各 Profile 的模型/provider

示例（各 `~/.hermes/profiles/<name>/config.yaml`，仅 override 差异字段）：

```yaml
# 青龙 — 高难度云端（仅次于朱雀的第二强模型 GLM-5.2 1M ctx）
model:
  default: glm-5.2
  provider: zai
fallback_model:
  provider: deepseek
  model: deepseek-v4-flash
agent:
  reasoning_effort: none
  coding_context: focus
  disabled_toolsets:
  - browser
  - vision
  - image_gen
  - tts
  - computer_use
memory:
  memory_enabled: true
delegation:
  child_timeout_seconds: 1800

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

# 白虎 — 单一 profile（2026-06-21 物理合并：原青蛇并入）
>
> **2026-06-27 主公明确：白虎 default 模型改为 qwen27b（本地 Ollama），SmallCode 作为配套 CLI 编码工具链。**
>
> 详见 [`references/baihu-smallcode-integration.md`](skill://self/references/baihu-smallcode-integration.md)
>
> 白虎承担双重角色：
> - **L1 执行**（原青蛇职责）：本地 qwen27b + SmallCode CLI 执行编码任务
> - **审查/抽检**：需要更强模型时，大象在 Brief 中指定模型覆盖（如 `deepseek-v4-flash`/`kimi-k2.7-code`），或改派青龙

```yaml
# 当前方向：default = 本地 27B（L1 执行 + SmallCode CLI），审查时大象指定云端模型
# Thinking 已解决：reasoning_effort: none payload 参数 / SMALLCODE_THINKING_DISABLE=true
# base_url 不需要显式指定：Hermes 内置 ollama provider 默认指向 :11434
model:
  default: qwen27b
  max_tokens: 32768
  provider: ollama
# 审查/抽检时在大象 Brief 中显式 model override
fallback_model:
  provider: opencode-go
  model: deepseek-v4-flash
  max_tokens: 131072
agent:
  disabled_toolsets:
    - web
    - browser
    - vision
    - image_gen
    - tts
    - memory
    - session_search
    - clarify
    - delegation
    - cronjob
    - messaging
    - computer_use
  # 注：code_execution 不在禁用列表——SmallCode CLI 需要 terminal
```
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

### 朱雀方案→青龙逐任务串行执行模式（L4→L3 标准链路）

当主公说"让朱雀出方案" + "让青龙逐一落地"时，标准执行链路：

1. **大象写 Brief → 派朱雀（hermes --profile zhuque）**
   - Brief 写入临时文件（避免 bash EOF 解析错误）
   - 朱雀输出方案到 `.hermes/plans/<timestamp>-<topic>.md`

2. **大象读方案 → 拆为 N 个串行 Task**
   - 按朱雀方案的 Task 优先级（Task 0, 1, 2, ...）
   - 每个 Task 用 `delegate_task` 单独派青龙执行（非 batch）
   - 每个 Task 内包含验证命令（python -c / smoke test）

3. **每个 Task 独立 review + commit**
   - 青龙执行完后自动跑 review_gate.sh + commit
   - 每步可回滚

4. **关键路径原则**
   - "先改 import 再删旧包"型任务：import 改完必须 `python -c` 验证通过才继续
   - 前一个 Task 失败/阻塞时，不继续下一个 Task，先汇报主公

**参考案例：2026-06-21 个股分析模块重构。** 9 个 Task 串行执行，共 7 个 commit，12 小时完成 ~5000 行模块重构。

**适合场景：** 大重构、模块拆分、跨文件多步骤变更（"朱雀方案→逐 Task 串行青龙执行"链）。
**不适合场景：** 紧急修复、确定性脚本、独立原子变更（这些直派青蛇/青龙更快）。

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

**review gate 是执行的最后一步，不是单独派工。** 谁执行任务，谁在任务完成后自动走 review gate → auto commit。包括大象对自己的变更（rules/AGENTS/SOUL/skills）。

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

#### 根因（代码级）

cron job 的 `agentId` 字段是**元数据标识，不是路由指令**。Hermes cron scheduler 的 `run_job()` 函数在 `cron/scheduler.py` L1582-L1588 固定加载 `~/.hermes/config.yaml`（main/default profile），**完全不读取 `agentId`**。`job.get("agentId")` 在整个 scheduler 的 LLM agent 路径中从未被调用于 profile 切换。

这意味着 legacy 格式（`payload.kind: "agentTurn"`）的 cron job 无论设什么 `agentId`，都始终在 main profile 上运行。

#### 表现

1. 大象的 SOUL.md 禁止执行脚本（"不跑业务脚本"）
2. 大象的工具集可能与目标 profile 不同
3. **任务日志显示 `last_status: "ok"`，但实际是空跑**——agent 读取 prompt 后要么输出 `[SILENT]`，要么瞎编执行结果
4. 目标日志文件（如 `logs/system_crontab/xxx.log`）无更新

**验证案例**：`huben-forward-regular`（agentId: qinglong）连续两天路由到 main profile，shell 脚本从未执行。6/12 六轮发帖中仅 07:00 人工兜底的那轮成功，其余五轮全是空跑 `[SILENT]`。

#### 修复方案

| 路径 | 方式 | 适用场景 |
|------|------|----------|
| A. scheduler 代码修复（根治） | L1588 后加 profile config 深合并 | 所有 legacy agentTurn job |
| B. no_agent 模式转换 | 重建为 `no_agent=True` + `script` | 纯 shell 脚本 job（无 LLM 推理需求） |

**方案 B 细节（绕过路由问题的最快方式）：**

`scheduler.py` 的 `no_agent` 路径（L1333-L1416）直接运行 shell 脚本并投递 stdout，跳过所有 AIAgent 构造和 config 加载，完全不受 `agentId` 路由问题影响。

```python
cronjob(action="create",
    schedule="...",
    script="/absolute/path/to/script.sh",
    no_agent=True)
```

优点：零 token 开销、路由无关、无 LLM 幻觉
缺点：只适用于确定性脚本

#### 诊断方法

```bash
# 1. 检查目标日志文件是否存在
ls -la ~/.hermes/logs/system_crontab/<job-name>.log

# 2. 比对 cron output 内容（[SILENT] = 空跑）
cat ~/.hermes/cron/output/<job-id>/latest.md

# 3. 验证代码级根因
grep -n "config.yaml" ~/.hermes/hermes-agent/cron/scheduler.py | head -3
# L1585: _cfg_path = str(_get_hermes_home() / "config.yaml")
# 从不加载 profile 级 config
```

#### 最佳实践

- **对 `xuanwu`、`qinglong`、`qingshe` 等非 main profile 的 cron**，不要依赖 `agentId` 自动路由（无效）
- **纯脚本 cron** → 优先转为 `no_agent=True` 模式
- **需要 LLM 推理的 cron** → 在 prompt 中写明「本任务应由 <profile> 执行」由大象派工
- cron 系统是**集中式**的（`~/.hermes/cron/jobs.json`），profile 间不共享 cron 命名空间

#### Cron 输出编码陷阱

当 `no_agent` wrapper 脚本设置了 `PYTHONIOENCODING=gbk:replace`（如 Tushare SDK），`$run_log` 中混入 GBK 字节。cron supervisor 以 UTF-8 读取 `tail` 输出时失败，误报 `last_status: "error"`。

方案：管道输出通过 `iconv -f gbk -t utf-8//replace` 归一化，并用 `PIPESTATUS[0]` 替代 `$?` 捕获真实退出码。详见 [`references/cron-wrapper-encoding-fix.md`](skill://self/references/cron-wrapper-encoding-fix.md)（含 Tushare 同花顺会员修复案例）。

#### Cron-heal-watcher 操作模式

`references/cron-heal-watcher-patterns.md` 记录了自愈探针的完整闭环模式：

- **证据采集链**：一行命令输出所有异常 job（`last_status="error"` / `last_delivery_error`）
- **失败模式分类**：Broken pipe（瞬态 1-2 次不派工）、GBK 编码解码（known fix 模式）、投递限流（瞬态跳过）
- **白虎修复验证**：`git log --grep="fix(self-heal)"` 确认修复已落地
- **Broken pipe 处置规则**：连续 2 次以内标记瞬态，3+ 次派白虎

## 体系验收清单

- [ ] 6 个 profile 均已创建（`hermes profile list` 验证）
- [ ] 每个 profile 有 SOUL.md（职责/边界）
- [ ] `~/.hermes/AGENTS.md` 索引存在
- [ ] `~/.hermes/rules/` 包含 routing.md / gates.md / roles.md / memory.md
- [ ] 各 profile config.yaml 模型/provider 已配置
- [ ] `scripts/review_gate.sh` 可执行（有低/中/高三档）
- [ ] Kanban 已初始化（`hermes kanban init`）
- [ ] 慢性规则已写入 memory：cron 投递渠道、大象派工行为、角色串位检测

## Cron 会话诊断：我是在哪个 job 里醒来的？

当 cron 会话醒来但 prompt 中没有明确 job ID 时，按以下顺序定位：

1. **环境变量**：`HERMES_CRON_SESSION=1` 确认是 cron 会话；`HERMES_CRON_AUTO_DELIVER_PLATFORM` / `HERMES_CRON_AUTO_DELIVER_CHAT_ID` 指示投递目标；但目前**没有** `HERMES_CRON_JOB_ID` 环境变量。
2. **output 目录时间戳**：`ls -lt ~/.hermes/cron/output/` 按修改时间排序，最近创建的子目录即当前或刚完成的 job。
3. **jobs.json 调度匹配**：解析 `~/.hermes/cron/jobs.json` 的 cron expr，与当前时间比对，找出匹配的 job。
4. **空 env vars + 时间匹配非 default job = agentTurn 路由失败信号**：如果 `HERMES_CRON_JOB` 为空（所有 CRON env 变量均未设置），但当前时间匹配某 `agentTurn` 类型 cron job 的 schedule，且该 job 的 `agentId != "main"`（如 qingshe/baihu/xuanwu/qinglong），**即命中 agentTurn 路由失败模式**——scheduler 始终在 default profile 执行，未传递 job context。

   诊断指纹（全部命中才算确认）：
   - `HERMES_CRON_JOB` 为空（所有 cron 环境变量未设置）
   - 当前时间 ≈ 某 `agentTurn` job 的 cron expr（±5 min）
   - 该 job 的 `agentId != "main"`
   - 该 job 的 output 目录**无当日新文件**（`ls ~/.hermes/cron/output/<id>/` 无今天的 `.md`）
   - jobs.json 中其 `next_run_at` 可能错误跳过当天（如周四排班但 next_run_at 跳到周五）

   确认命中后的处理：
   - **不**返回 `[SILENT]`（不是"无任务"，是有任务但路由失败）
   - **输出诊断报告**：哪个 job 被跳过 + 计划的执行角色 + output 目录年龄 + 上次运行时间
   - **建议**：转 no_agent（纯脚本 job）或用 `hermes --profile <目标>` 手动补跑

5. **无匹配任务时返回 `[SILENT]`**：如果步骤 1-4 都定位不到具体 job，说明无任务需处理，直接返回 `[SILENT]`。

```python
# 诊断速查命令
# env vars
import os; [print(f"{k}={v}") for k, v in os.environ.items() if "CRON" in k.upper()]
# 最近 output
# ls -lt ~/.hermes/cron/output/ | head -5
# 当前时间匹配的 job（含 non-main agentId）
# python3 -c "import json, croniter, datetime; ..."
```

#### 实战案例：2026-06-18 21:30 评分效果验证-闭环 路由失败

- 当前时间：2026-06-18 21:30 CST（周四），全部 CRON env 为空
- jobs.json 匹配：`a8fc70e87d0d`（评分效果验证-闭环），schedule `30 21 * * 1-5`，`agentId: qingshe`，`kind: agentTurn`
- output 目录：`cron/output/a8fc70e87d0d/` — 最新文件为 `2026-06-17_21-30-47.md`（周三），**无周四文件**
- jobs.json 中 `next_run_at` 显示 `2026-06-19T21:30`（周五）—— 跳过周四
- 结论：agentTurn dispatch 失败，job 未在 qingshe profile 上线

## 陷阱

0. **Review gate auto-commit 在有 untracked 文件时拒绝**。`scripts/review_gate.sh` 的 auto-commit 在检测到 `??` 文件存在时会输出 `REFUSED — untracked files present`。这不是审查失败——verdict 仍然是 `PASS`——但需要手动 `git add && git commit`。可选的简化流程：

   ```bash
   # 确认 untracked 文件可以提交后
   git add -A && git commit -m "..."
   ```

   如果 untracked 文件是知识库临时产物、日志、或不应 commit 的内容，先加 `.gitignore` 再跑审查门禁。

1. Profile 不存在时派工静默失败。Kanban 对未知 assignee 不报错，任务卡在 ready。派工前 `hermes profile list` 确认。
2. 大象不能自称在执行。大象说「正在检查/修复」就是串位——应直接派工到目标 profile。**例外**：自身的变更（rules/AGENTS/SOUL/skills 等非业务文件）允许走 review gate + auto commit，这不串位。
3. `delegate_task` 不是持久任务。父会话被中断时子任务也取消。长任务用 Kanban 或 `hermes --profile` 进程。
4. `hermes --profile` 配合管道（`| tail`）可能误导退出码。`exit code 0` 来自 `tail` 而非 hermes，真实输出可能被截断或丢失。替代方案：
   - 短任务（P0 级别）：用 `delegate_task`，走当前 profile 模型更可靠
   - 长任务：`hermes --profile` + `background=true` + `notify_on_complete=true`，不要加 `| tail`
   - 目标 profile provider 不可用时（如 qingshe 的 `smallcode-local`），`delegate_task` 是最优降级方案
5. `review_gate.sh` 不能跳过。修改后必须先 fresh verification 再跑门禁——不能复用缓存结果。
6. cron 投递默认回对话渠道。如果对话渠道和期望投递渠道不同，必须显式设置 deliver 参数。
7. 各 profile 的 memory 完全隔离。跨 session 长期知识应走 gbrain/Rainevo，而非 profile 的 memory。
8. 派审查前必须确认目标仓库是活跃的。不能扫到哪个 `.git` 就审哪个——先确认用户当前实际使用的仓库（如 `~/.hermes`），废弃项目（如已迁移的 `.openclaw`）的未提交改动不应审查更不应 commit。派工 Brief 中必须写明目标仓库绝对路径。
9. **Profile config 的 `provider:` 字段只能填 Hermes 内置 provider 名**（`zai`、`deepseek`、`openai-codex`、`custom` 等）。即使主 config 的 `custom_providers:` 段定义了 `smallcode-local` 等，profile config 写 `provider: smallcode-local` 会报 `Unknown provider`。**本地模型的正确写法**：
   ```yaml
   model:
     default: qwen27b
     provider: custom
     base_url: http://127.0.0.1:18085/v1
     api_key: placeholder
   ```
   这里的 `custom` 是 Hermes 内置 provider，`base_url` 指向本地 llama-server。
10. **当目标 profile 的 provider 不可用时**，`delegate_task` 走当前 profile 模型是更可靠的降级方案。`hermes --profile <broken> chat -q ...` 会直接报错退出，而 `delegate_task` 使用当前会话的模型继续执行，只是没有目标 profile 的 SOUL.md 约束。
11. **白虎可自行修复，只有朱雀不执行（主公 2026-06-13 明确）。** 白虎排查后默认走"自行修复 → review_gate → commit"单段路径，不必回派青龙/青蛇。白虎有 `terminal` + `write_file` + `patch`（inherit from default），启用 `code_execution` 供 SmallCode CLI 使用，`web` 保持禁用；tools 齐全——足够执行修复 + 本地 27B 编码。**唯一不执行修复的角色是朱雀**（研究/方案/根因，不写代码）。派工 Brief 中要明确写"白虎自行修复 + review gate"，避免白虎按旧习惯只输出"建议派谁修"。Codex CLI 不可用时（`CODEX_API_KEY` 过期）派白虎 = 走 hermes 内置 `openai-codex` OAuth，不消耗 OpenAI API key。**主公 2026-06-14 进一步明确**：白虎"review 通过可 auto commit"（无需再转角色），在 `profiles/baihu/SOUL.md` 已固化。

11a. **白虎可做 commit 收口（主公 2026-06-18 I-003 实战授权）**——当 SIGKILL 家族阻断 commit 写入（青龙/青蛇/朱雀全部 SIGKILL），且 diff 已 100% 验证正确时，主公可**明确授权**白虎执行 commit 收口（"派白虎收口"或"让白虎补 commit"）：
   - **白虎可执行**（满足全部）：① 主公明确授权 ② diff 已 100% 验证正确 ③ brief 极小（<30s） ④ 仅做 `git add` + `git commit` + `git log` 验证
   - **白虎不可执行**：① 改源码（青龙/青蛇边界） ② amend 改前 commit message ③ 改 27B/SDK/launchd plist（高后果项）
   - **白虎优势**：用 deepseek-v4-pro/opencode-go 远程 API，**不依赖 27B**；当 27B 不可达导致青蛇/青龙 SIGKILL 时，白虎不受影响
   - **边界澄清**：白虎 SOUL "可自行修复"（find bug + fix it）仍是本职；"可做 commit 收口"（commit 已有 diff）是 SOUL 的**扩展边界**，由主公明确授权激活
   - **实战案例**：`skills/devops/hermes-cron-ops/references/sigkill-blocked-commit-recovery-recipe-2026-06-18.md`（含 I-003 4 派工完整链路 + 7 步决策树）

12. **`.gitignore` 目录不需要 review/commit（主公 2026-06-14 明确）。** 白虎/青龙 review brief 标准段：
    - `.hermes/` 仓库 = 主仓库，可 review + commit
    - `hermes-agent/` 只审查不 commit
    - `macwiki / profiles/` 不在 git 范围 → 跳过
    - review_gate 的 `git add -f` 视为违规（主公规则"gitignore 的不 commit"）。

12a. **`hermes --profile <name> chat -q "$(cat <<'BRIEF' ... BRIEF)"` 会触发 bash EOF 解析错误**——heredoc 嵌在 `$(...)` 里、且 BRIEF 内容含双引号/反引号/反斜杠时，bash 提前 EOF，hermes 进程 exit code 2 + 报错 `bash: unexpected EOF while looking for matching`)'` / `syntax error: unexpected end of file`。

**修法（标准做法）**：把 Brief 写到临时文件，再用 `cat` 读：

```bash
# 1. write_file 先写 Brief
# 2. 派工
hermes --profile <name> chat -q "$(cat /tmp/<brief>.md)" --yolo 2>&1 | tail -N
```

或者把 Brief 嵌到 `.hermes/profile/<name>/SOUL.md` 的脚手架里、用 `hermes --profile <name> cron` / Kanban 派——但临时文件 `cat` 是最低成本、最稳的。

**案例（2026-06-19 止损 sweep 实战）**：朱雀方案派工时用 `$(cat <<'BRIEF' ... BRIEF)`，因 Brief 含 markdown 表格/反引号，bash 解析挂；改 write_file 到 `/tmp/stop_loss_brief.md` + `hermes --profile zhuque chat -q "$(cat /tmp/stop_loss_brief.md)"` 成功。Brief > 2KB 几乎一定会踩。

**派工 checklist**（自检派工命令前）：
- [ ] Brief > 1KB → 走文件，不要嵌在 `$(cat <<...)` 里
- [ ] Brief 含反引号/反斜杠/双引号 → 走文件
- [ ] 短 Brief（<500 字节）且无特殊字符 → 可直接 `-q "..."` 嵌

12b. **`hermes chat` 子命令 flag 易混淆**。`-z` 是全局 flag（`hermes -z "prompt"` 直接走默认 profile），**不是** `chat` 子命令的 flag。`hermes --profile <name> chat -z "..."` 会报 `unrecognized arguments: -z`。正确做法：用 `-q`：

```bash
# ✅ 正确
hermes --profile zhuque chat -q "$(cat /tmp/brief.md)"
hermes --profile zhuque chat -q "单行简短 prompt"

# ❌ 错误（-z 是全局 flag，chat 子命令不认）
hermes --profile zhuque chat -z "prompt"
```

同理，`--timeout` 不是 `hermes chat` 的有效 flag。超时控制用 `terminal(background=true)` 的 `timeout` 参数或环境变量 `HERMES_TIMEOUT`，不要加 `--timeout` 到 chat 命令。

**速记**：`hermes chat` 只认 `-q`（单行 query）、`-m`（模型）、`-t`（toolsets）、`-s`（skills）、`-Q`（quiet）、`--resume`/`-r`、`--continue`/`-c`、`--yolo`、`--worktree`/`-w`、`--max-turns`。其余 flag 先查 `hermes chat --help`，不要凭记忆猜。

13. **`mcp_servers` 配置在模型/provider 迁移时被意外删除。** 这是最隐蔽的故障模式——gateway 日志报 401 token 过期或 `Error parsing JSON response`，实际根因是 `~/.hermes/config.yaml` 的 `mcp_servers` 段在 profile 切换或 `hermes config set` 批量操作时被覆盖了。诊断方法：

    ```bash
    # 1. 检查当前是否有 mcp_servers
    grep -A3 "mcp_servers:" ~/.hermes/config.yaml

    # 2. 找备份对比（模型迁移会生成 .bak 文件）
    ls -la ~/.hermes/config.yaml.*.bak 2>/dev/null
    diff ~/.hermes/config.yaml.bak ~/.hermes/config.yaml 2>/dev/null | head -20

    # 3. 检查 gbrain MCP server 是否还在运行
    curl -s http://localhost:3133/health
    ```

    恢复步骤（高后果，须青龙执行）：
    1. 重建 gbrain MCP token：`gbrain auth create hermes-gateway`
    2. 将 `RAINEVO_MCP_TOKEN` 写入 `~/.hermes/.env`
    3. 在 `~/.hermes/config.yaml` 的 `mcp_servers` 段恢复三条条目：
       - `zhipu-web-search` → `https://open.bigmodel.cn/api/mcp/web_search_prime/mcp`
       - `zhipu-web-reader` → `https://open.bigmodel.cn/api/mcp/web_reader/mcp`
       - `rainevo` → `http://localhost:3133/mcp`（`Authorization: Bearer ${RAIN...TOKEN}`）
    4. 启动 gbrain MCP server：`gbrain serve --http --port 3133`（或 `launchctl load ~/Library/LaunchAgents/com.gbrain.mcp.plist`）
    5. 重启 gateway：`hermes gateway run --replace`
    6. 验证：`curl -s http://localhost:3133/health` 应返回 `status: ok`；gateway 日志应出现 `mcp.*register` 字样

    注意：patch 工具会拒绝修改 `config.yaml`（保护文件策略），需用 `sed -i` 在 terminal 中操作。`.env` 同理。
