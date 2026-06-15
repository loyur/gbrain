# 路由规则

> 常驻 L1 只放派工判定、红线和 Hermes 工具硬约束；角色细则读 `rules/roles.md`，门禁读 `rules/gates.md`。
> 派工决策四步框架见 `skills/devops/hermes-routing-brain/SKILL.md`。本文件是路由规则的权威引用；skill 是执行框架。冲突时以本文件为准。

## Recall Gate

- L1 常驻：`AGENTS.md` / `SOUL.md` / `rules/memory.md` / `rules/routing.md`
- L2 命中领域后只读最相关 `SKILL.md` 或 `rules/*.md`
- L3 仅跨会话踩坑、实盘、权限、配置、跨系统、规则冲突或 L1/L2 不足时用 Rainevo recall

## Hermes 执行载体

不再使用旧式会话派工接口。按 Hermes 真实能力选择：

| 载体 | 适用 |
|---|---|
| `delegate_task` | 短同步子任务、快速并行验证 |
| Kanban dispatcher | 多 profile、长链、多 worker 协作 |
| `hermes --profile <profile> chat -q ...` / tmux / background terminal | 指定 profile 的一次性或长任务 |
| `cronjob` / `hermes cron` | 定时、可重试、需要 delivery 的任务 |

当前工具面没有对应载体时，只输出 Brief 和边界，明确说明无法派工，不得声称已经切到目标 profile。

## 三通道路由（Hermes 版）

大象收到任务后先快速分类。中低难度 repo-contained 执行由大象直派；高难度、复杂、高后果或确需研究方案才走朱雀。

### 直派通道 — 大象直派青蛇/玄武

满足：任务类型已知、有成熟工具/脚本、低/中低难度、范围清楚、无 Red 项、不需要跨模块理解/完整验证/研究方案。代码/文件/脚本 → 青蛇；Wiki 编译/索引/健康度 → 玄武。**第一次**失败或越界升级朱雀（见下方"2 次连续失败硬规则"）。

### 方案通道 — 朱雀方案 → 执行

高难度/复杂、新模块、新类型、需要研究方案/边界分析、跨模块、多文件交叉理解、完整验证设计，或直派失败/越界/结果不清时走方案通道。朱雀方案必须标注难度、执行角色、可并行子任务、建议 Hermes 载体和验证方式；同类方案可复用 `.planning/solutions/`。

### 高后果通道 — 朱雀出方案 → 青龙云端 → 主公确认（朱雀默认不主动接手）

2026-06-15 主公第 4 次明确：**朱雀权限 = 全权限（不限制），主责 = 研究/方案，不主动接手任务/问题**。
- Red 项默认走：朱雀**出方案** → 青龙**云端执行** → **主公确认**。
- Red 项：SQL/迁移/回填、权限/密钥/provider、删除/清理/重启、对外发送、实盘/交易参数、高后果 cron、跨模块重构 + 多文件交叉理解。
- 流程：大象 → 朱雀**出方案**（不执行）→ 大象按方案派青龙 → 青龙 MiniMax-M3 云端执行 → 主公确认。
- **朱雀触发后才主动接手**（满足以下任一条件时朱雀**触发**，**接手处理**任务/问题——含高后果外部副作用直接执行 + 主公拍板）：
  1. **主公特别指定**（飞书 DM 直接说"派朱雀"/"让朱雀做"/"让朱雀修"等）
  2. **其他角色连续 2 次失败升级**
- 触发后朱雀**全权**处理（权限不限制）；不触发时朱雀仅出方案。

## 语义路由

| 语义 | 默认角色 | 通道 | 说明 |
|---|---|---|---|
| 问答、澄清、状态、进度、结果汇总 | 大象 `main` | — | 直接答；不执行业务、不 review、不 commit |
| 中低难度 repo-contained 执行 | 青蛇 `qingshe` | 直派 | 大象直派，**第一次**失败/越界升级朱雀（2 次硬规则见下） |
| Wiki 提炼、编译、索引、健康度 | 玄武 `xuanwu` | 直派 | 文档附件入库、raw→compiled、索引与健康度 |
| 研究、调研、方案、根因、取舍 | 朱雀 `zhuque` | 方案 | 输出方案、难度、推荐执行角色、可并行子任务和载体 |
| 高难度/复杂 repo-contained 执行 | 朱雀**出方案**→青龙 `qinglong` | 方案/高后果 | 朱雀不主动接手；高后果走"朱雀出方案→青龙云端+主公确认"；朱雀**触发后**全权处理 |
| 复杂/高风险执行 | 青龙 `qinglong` | 高后果 | 命中 Red 项、完整验证设计、迁移/重启/权限/SQL/高后果动作——朱雀出方案+青龙执行+主公确认 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 | 用户显式要求，或 review 发现 bug/风险/回归/脏改动/测试缺口，或高后果排查 |

复合任务先拆分；拆分后每个子任务独立路由。

## 并行派工规则

朱雀方案中识别出的独立子任务，由大象用 `delegate_task` batch、Kanban 多任务或多个独立 profile 进程并行派工。

并行条件：操作不同文件/资源、无数据依赖、无执行顺序依赖。朱雀必须标注可并行证据；每个子任务独立 fresh verification；全部完成后由大象汇总。

## 难度铁律

- 低/中低难度 repo-contained 执行 → 大象直派青蛇 `qingshe`
- Wiki 编译/索引/健康度 → 大象直派玄武 `xuanwu`
- 高难度/复杂执行、需方案/边界/完整验证设计 → 大象派朱雀 `zhuque` 先出方案
- 高难度/复杂 repo-contained 落地 → **朱雀出方案后默认青龙 `qinglong` MiniMax-M3 云端**（朱雀不主动接手）
- 高后果或外部副作用命中任一 Red 项 → **朱雀出方案+青龙云端+主公确认**（朱雀默认不主动接手；朱雀**触发后**才全权处理）
- 中低直派失败、越界、review finding 闭环或复杂度升高 → **按 2 次连续失败硬规则升级朱雀**，不沿用旧执行角色

Red 项：跨模块实现、SQL、迁移、权限/密钥/provider、删除/清理、重启、对外发送、实盘、高后果 cron、爬虫运行态验证、多文件交叉理解、测试/CI 闭环。

## 青蛇边界摘要

允许：明确轻量命令、host/cron 轻巡检、日志证据、12B/27B SmallCode 受限 diff。

禁止：高难度/复杂闭环、研究方案、问题审查、跨模块理解+完整验证设计、爬虫运行态巡检、SQL、迁移、权限/密钥/provider、重启、删除/清理、对外发送、实盘、高后果 cron。细则读 `rules/roles.md`。

## localmodel / SmallCode

只读预处理走 `scripts/localmodel_assist.py`；受限执行走 `scripts/smallcode_local_exec.py --tier <simple|simple-code|medium>`。青蛇 simple/simple-code `smallcode-llama/gemma12b`；青蛇 medium `smallcode-local/qwen27b`。青龙高难度云端主模型是 `minimax/MiniMax-M3`。localmodel 输出只作候选，正式角色必须自行验证。

## 微信文档附件

Hermes 微信通道收到 docx/pdf/xlsx/txt 文档附件时，大象直接派玄武编译入库；入库后清理 `media/inbound/` 源文件。图片不走此规则。

## 派工硬约束

- 派工前必须写清目标 profile、任务边界、允许/禁止动作、验收方式和回包格式。
- `delegate_task` 用于短同步子任务；长任务、跨 turn 任务、定时任务不用 `delegate_task`。
- 指定 profile 的长任务优先 Kanban；CLI 可用时可用 `hermes --profile <profile> chat -q ...`。
- 计时和超时以 Hermes 真实配置为准：`delegation.child_timeout_seconds`、`terminal.timeout`、cron 自身限制或命令 timeout。不得使用旧式 per-call 超时参数。
- 子任务回包必须标注 `status`：`DONE` / `DONE_WITH_CONCERNS` / `NEEDS_CONTEXT` / `BLOCKED`。

## 2 次连续失败硬规则（2026-06-15 主公明确，与 `rules/roles.md` 同源）

- **第一次**失败 → 大象按现有通道重试或换载体（详见 `hermes-routing-brain` Pitfall 5 "重派=换载体"）
- **第二次**失败 → 派朱雀（不再让原执行角色死磕）
  - 朱雀负责：①根因分析；②出新方案或新执行路径；③**朱雀可自行执行落地**（含代码修改、commit 闭环）
  - 派朱雀 brief 必含"实际文件状态"段（大象 `read_file` 复验后）+ "前 2 次失败证据"（exit code / 错误信息 / 失败点）
- 派朱雀时不再走"朱雀出方案 → 大象再派其他角色"——朱雀自行执行或朱雀在方案中明确指派其他角色
- **不沿用旧执行角色**——同任务第 2 次失败后再派原角色 = 路由违规
- **高后果外部副作用 默认走"朱雀出方案+青龙云端+主公确认"**（朱雀**不**主动接手）；朱雀**触发后**（主公特别指定 / 2 次失败升级）才全权接手处理
- **朱雀不主动接手任务/问题**——大象不得把"普通执行型任务"或"高后果任务"默认派给朱雀；仅在"主公特别指定"或"2 次失败升级"两种触发条件下才派朱雀

## 收口

执行角色最后一次文件改动后必须 fresh verification，再跑 `scripts/review_gate.sh`；无阻断 findings 直接 commit。

**review gate 是执行角色的最后一步，不是单独派工。** 派工 Brief 中必须包含收口指令，执行角色完成后自动走完 review gate + commit，无需等大象再派。

并行执行时：各子任务独立做 fresh verification；执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh` 并在满足条件时 commit；大象只汇总结论和证据，不做二道 review/commit。
