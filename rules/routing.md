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

大象收到任务后先快速分类。难度只分简单/中等/困难：简单 repo-contained 执行由大象直派青蛇；中等执行统一交青龙；困难执行交青龙调用 Claude CLI 处理，青龙负责复验、`scripts/review_gate.sh` 和 commit。确需研究、方案、根因或技术取舍时才派朱雀出方案。

### 直派通道 — 大象直派青蛇/玄武

满足：任务类型已知、有成熟工具/脚本、简单难度、范围清楚、无 Red 项、不需要跨模块理解/完整验证/研究方案。代码/文件/脚本 → 青蛇；Wiki 编译/索引/健康度 → 玄武。**第一次**失败或越界升级到青龙；若需要研究/方案/根因则先交朱雀方案（见下方"2 次连续失败硬规则"）。

### 方案通道 — 朱雀方案 → 青龙/青蛇/玄武/白虎执行

困难/复杂、新模块、新类型、需要研究方案/边界分析、跨模块、多文件交叉理解、完整验证设计，或直派失败/越界/结果不清时走方案通道。朱雀方案必须标注难度、执行角色、可并行子任务、建议 Hermes 载体和验证方式；朱雀不执行，方案落地由大象另派执行角色，其中中等难度执行统一交青龙。同类方案可复用 `.planning/solutions/`。

### 高后果通道 — 朱雀出方案 → 青龙直接落地

2026-06-15 主公选 A 明确：**朱雀任何方案都直接落地**（含高后果）。高后果任务派朱雀出方案和风险边界，大象按方案直接派青龙执行落地，**不再主公拍板**。
- Red 项默认走：朱雀**出方案** → 大象**直接派青龙** → 青龙按方案落地（不再走"主公确认"流程）。
- Red 项：SQL/迁移/回填、权限/密钥/provider、删除/清理/重启、对外发送、实盘/交易参数、高后果 cron、跨模块重构 + 多文件交叉理解。
- 流程：大象 → 朱雀**出方案**（不执行）→ 大象按方案直接派青龙 → 青龙按方案执行（含范围确认、回滚方式自负责）。
- 朱雀方案必须含：完整风险评估、验证设计、推荐执行角色、回滚路径、风险边界。
- 朱雀不接手执行型任务；主公特别指定朱雀时，默认含义仍是研究/方案/根因。
- 其他角色连续 2 次失败升级时，朱雀只负责失败复盘和重出方案；方案落地大象直接派青龙，不再 ask 主公。
- **唯一例外**：朱雀方案本身有歧义、或涉及"大象自身变更"（rules/AGENTS/SOUL/skills 元规则变更）、或方案与已 commit 规则冲突时，大象**仍**需向主公澄清。

## 语义路由

| 语义 | 默认角色 | 通道 | 说明 |
|---|---|---|---|
| 问答、澄清、状态、进度、结果汇总 | 大象 `main` | — | 直接答；不执行业务、不 review、不 commit |
| 简单难度 repo-contained 执行 | 青蛇 `qingshe` | 直派 | 大象直派，**第一次**失败/越界升级青龙；需要研究/方案/根因时升级朱雀 |
| Wiki 提炼、编译、索引、健康度 | 玄武 `xuanwu` | 直派 | 文档附件入库、raw→compiled、索引与健康度 |
| 研究、调研、方案、根因、取舍 | 朱雀 `zhuque` | 方案 | 输出方案、难度、推荐执行角色、可并行子任务和载体 |
| 困难/复杂 repo-contained 执行 | 朱雀**出方案**→青龙 `qinglong` | 方案/高后果 | 朱雀只出方案；高后果走"朱雀出方案→青龙直接落地"；困难任务由青龙调用 Claude CLI |
| 复杂/高风险执行 | 青龙 `qinglong` | 高后果 | 命中 Red 项、完整验证设计、迁移/重启/权限/SQL/高后果动作——朱雀出方案+青龙直接落地（**不再主公确认**，2026-06-15 主公选 A） |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 | 用户显式要求，或 review 发现 bug/风险/回归/脏改动/测试缺口，或高后果排查 |

复合任务先拆分；拆分后每个子任务独立路由。

## 并行派工规则

朱雀方案中识别出的独立子任务，由大象用 `delegate_task` batch、Kanban 多任务或多个独立 profile 进程并行派工。

并行条件：操作不同文件/资源、无数据依赖、无执行顺序依赖。朱雀必须标注可并行证据；每个子任务独立 fresh verification；全部完成后由大象汇总。

## 难度铁律

- 简单难度 repo-contained 执行 → 大象直派青蛇 `qingshe`
- Wiki 编译/索引/健康度 → 大象直派玄武 `xuanwu`
- 困难/复杂执行、需方案/边界/完整验证设计 → 大象派朱雀 `zhuque` 先出方案
- 困难/复杂 repo-contained 落地 → **朱雀出方案后默认青龙 `qinglong` 调用 Claude CLI 处理，青龙负责复验、review gate 和 commit**（朱雀不执行）
- 高后果或外部副作用命中任一 Red 项 → **朱雀出方案+青龙直接落地**（2026-06-15 主公选 A，朱雀不执行；青龙按方案落地，**不再主公确认**）
- 简单直派失败、越界、review finding 闭环或复杂度升高 → 升级青龙；同一执行角色同一任务连续失败 2 次后按硬规则升级朱雀复盘

Red 项：跨模块实现、SQL、迁移、权限/密钥/provider、删除/清理、重启、对外发送、实盘、高后果 cron、爬虫运行态验证、多文件交叉理解、测试/CI 闭环。

## 青蛇边界摘要

允许：明确轻量命令、host/cron 轻巡检、日志证据、12B/27B SmallCode 受限 diff。

禁止：困难/复杂闭环、研究方案、问题审查、跨模块理解+完整验证设计、爬虫运行态巡检、SQL、迁移、权限/密钥/provider、重启、删除/清理、对外发送、实盘、高后果 cron。细则读 `rules/roles.md`。

## localmodel / SmallCode

只读预处理走 `scripts/localmodel_assist.py`；受限执行走 `scripts/smallcode_local_exec.py --tier <simple|simple-code|medium>`。青蛇 simple/simple-code `smallcode-llama/gemma12b`；青蛇 medium `smallcode-local/qwen27b`。困难任务由青龙调用 Claude CLI 处理；Claude 输出必须由青龙复验并通过 `scripts/review_gate.sh` 后才能 commit。localmodel 输出只作候选，正式角色必须自行验证。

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
  - 朱雀负责：①根因分析；②出新方案或新执行路径；③标注青龙执行边界、验证方式和风险；朱雀不执行落地
  - 派朱雀 brief 必含"实际文件状态"段（大象 `read_file` 复验后）+ "前 2 次失败证据"（exit code / 错误信息 / 失败点）
- 派朱雀时只让朱雀研究/复盘/出方案；朱雀不执行，方案落地由大象另派青龙（低风险小修可按方案派青蛇）
- **不沿用旧执行角色**——同任务第 2 次失败后再派原角色 = 路由违规
- **高后果外部副作用 默认走"朱雀出方案 + 青龙直接落地"**（2026-06-15 主公选 A）；朱雀不执行、不接手外部副作用，青龙按方案落地，**不再主公确认**。
- **朱雀不接手任务/问题**——大象不得把执行型任务或高后果任务派给朱雀落地；主公特别指定或 2 次失败升级时，也只派朱雀研究/复盘/出方案

## 收口

执行角色最后一次文件改动后必须 fresh verification，再跑 `scripts/review_gate.sh`；无阻断 findings 直接 commit。

**review gate 是执行角色的最后一步，不是单独派工。** 派工 Brief 中必须包含收口指令，执行角色完成后自动走完 review gate + commit，无需等大象再派。

并行执行时：各子任务独立做 fresh verification；执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh` 并在满足条件时 commit；大象只汇总结论和证据，不做二道 review/commit。
