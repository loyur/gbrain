# 路由规则

> 常驻 L1 只放派工判定、红线和 Hermes 工具硬约束；角色细则读 `rules/roles.md`，门禁读 `rules/gates.md`。

## Recall Gate

- L1 常驻：`AGENTS.md` / `SOUL.md` / `rules/memory.md` / `rules/routing.md`
- L2 命中领域后只读最相关 `SKILL.md` 或 `rules/*.md`
- L3 仅跨会话踩坑、实盘、权限、配置、跨系统、规则冲突或 L1/L2 不足时用 Rainevo recall

## Hermes 执行载体

不再使用 OpenClaw 风格的 `sessions_spawn` / `sessions_send` / `sessions_yield`。按 Hermes 真实能力选择：

| 载体 | 适用 | 关键约束 |
|---|---|---|
| `delegate_task` | 短同步子任务、快速并行验证 | 父会话等待摘要；不保证跨 turn 存活；按 `delegation.*` 配置控制 |
| Kanban dispatcher | 多 profile、长链、多 worker 协作 | 任务需明确 assignee/profile、验收标准、阻塞回报 |
| `hermes --profile <profile> chat -q ...` / tmux / background terminal | 需要指定 profile 的一次性或长任务 | 仅在 CLI 可用时使用；长任务需记录日志、pid、验收方式 |
| `cronjob` / `hermes cron` | 定时、可重试、需要 delivery 的任务 | 不用子任务模拟 cron；高后果 cron 先确认 |

当前工具面没有对应载体时，只输出 Brief 和边界，明确说明无法派工，不得声称已经切到目标 profile。

## 三通道路由（Hermes 版）

大象收到任务后先快速分类，选通道。中低难度 repo-contained 执行由大象直派；只有高难度、复杂、高后果或确需研究方案的任务才走朱雀。

### 直派通道 — 大象直派青蛇/玄武

全部满足以下条件 → 大象直派，跳过朱雀：

1. 任务类型已知，有成熟工具/脚本可复用
2. 预估为低/中低难度，改动范围清楚，或纯只读查询/日志写入
3. 不涉及 SQL / 权限 / 密钥 / provider / 对外发送 / 实盘 / 重启 / 删除清理
4. 不需要跨模块理解或完整验证设计
5. 不需要研究或方案设计

直派对象：

- 代码/文件/脚本执行 → 青蛇 `qingshe`
- Wiki 编译/索引/健康度 → 玄武 `xuanwu`

约束：执行角色闭环后必须 fresh verification + `scripts/review_gate.sh`。失败、越界或发现实际复杂度升高时升级到朱雀方案通道。

### 方案通道 — 朱雀方案 → 执行

以下场景走方案通道：

- 高难度或复杂 repo-contained 执行
- 涉及新模块或新类型任务
- 需要研究方案或边界分析
- 跨模块实现、多文件交叉理解或完整验证设计
- 中低难度直派失败、越界或结果不清，需要重新定界

流程：大象 → 朱雀研究出方案（标注难度、执行角色、可并行子任务、建议 Hermes 载体）→ 朱雀回包 → 大象按方案派执行角色。

朱雀方案缓存：朱雀收到任务后先查 `.planning/solutions/index.json`；同类方案命中且 freshness < 7 天时可复用，不重复研究。

### 高后果通道 — 朱雀 + 青龙云端 + 确认

命中以下任一 Red 项 → 高后果通道：

- SQL / 迁移 / 回填
- 权限 / 密钥 / provider 配置
- 删除 / 清理 / 重启
- 对外发送 / 实盘 / 交易参数
- 高后果 cron
- 跨模块重构 + 多文件交叉理解

流程：大象 → 朱雀方案 → 青龙 `qinglong` MiniMax-M3 云端执行 → 高风险动作人工确认。

## 语义路由

| 语义 | 默认角色 | 通道 | 说明 |
|---|---|---|---|
| 问答、澄清、状态、进度、结果汇总 | 大象 `main` | — | 直接答；不执行业务、不 review、不 commit |
| 中低难度 repo-contained 执行 | 青蛇 `qingshe` | 直派 | 大象直派，失败/越界升级朱雀 |
| Wiki 提炼、编译、索引、健康度 | 玄武 `xuanwu` | 直派 | 文档附件入库、raw→compiled、索引与健康度 |
| 研究、调研、方案、根因、取舍 | 朱雀 `zhuque` | 方案 | 输出方案、难度、推荐执行角色、可并行子任务和载体 |
| 高难度/复杂 repo-contained 执行 | 朱雀→青龙 `qinglong` | 方案/高后果 | 复杂实现、跨模块验证设计、疑难闭环 |
| 复杂/高风险执行 | 青龙 `qinglong` | 高后果 | 命中 Red 项、完整验证设计、迁移/重启/权限/SQL/高后果动作 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 | 用户显式要求，或 review 发现 bug/风险/回归/脏改动/测试缺口，或高后果排查 |

复合任务先拆分；拆分后每个子任务独立路由。

## 并行派工规则

朱雀方案中识别出的独立子任务，由大象用 `delegate_task` batch、Kanban 多任务或多个独立 profile 进程并行派工。

并行条件：

1. 操作不同文件或资源，无文件冲突
2. 无数据依赖，任务 B 不需要任务 A 的输出
3. 无执行顺序依赖

约束：

- 朱雀方案必须显式标注“可并行”并说明互不依赖的证据
- 每个并行子任务独立做 fresh verification
- 所有并行子任务完成后由大象汇总；执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh`

## 难度铁律

- 低/中低难度 repo-contained 执行 → 大象直派青蛇 `qingshe`
- Wiki 编译/索引/健康度 → 大象直派玄武 `xuanwu`
- 高难度/复杂执行、需方案/边界/完整验证设计 → 大象派朱雀 `zhuque` 先出方案
- 高难度/复杂 repo-contained 落地 → 朱雀方案后默认青龙 `qinglong` MiniMax-M3 云端
- 高后果或外部副作用命中任一 Red 项 → 青龙云端/人工确认
- 中低直派失败、越界、review finding 闭环或复杂度升高 → 升级朱雀方案，不沿用旧执行角色

Red 项：跨模块实现、SQL、迁移、权限/密钥/provider、删除/清理、重启、对外发送、实盘、高后果 cron、爬虫运行态验证、多文件交叉理解、测试/CI 闭环。

## 青蛇边界摘要

允许：明确轻量命令、host/cron 轻巡检、日志证据、27B SmallCode simple/simple-code/medium 受限 diff。

禁止：高难度/复杂闭环、研究方案、问题审查、跨模块理解+完整验证设计、爬虫运行态巡检、SQL、迁移、权限/密钥/provider、重启、删除/清理、对外发送、实盘、高后果 cron。细则读 `rules/roles.md`。

## localmodel / SmallCode

- 只读预处理：`scripts/localmodel_assist.py --task <log|review|commit|plan|simple|wiki-news|wiki-health|crawler-news> ...`
- 低成本 12B sidecar 候选：`scripts/localmodel_assist.py --task <sidecar-log|sidecar-simple|sidecar-classify|sidecar-generic|sidecar-smoke> ...`；默认按需启动、用完停止，只作候选。
- 受限执行：`scripts/smallcode_local_exec.py --tier <simple|simple-code|medium> --prompt ...`
- 青蛇 `smallcode-local/hermes-smallcode-qwen36-27b-mtp` 主模型：`simple` / `simple-code` / `medium`
- 青蛇 `smallcode-ollama/hermes-gemma4-12b-sidecar:latest` fallback/canary：低成本 simple/simple-code 候选，不作为最终 review 或 commit authority
- 青龙 `minimax/MiniMax-M3` 云端主模型：高难度与复杂 repo-contained 执行
- localmodel 输出只作候选；正式角色必须自行验证，不得直接落地

## 微信文档附件

Hermes 微信通道收到 docx/pdf/xlsx/txt 文档附件时，大象直接派玄武编译入库；入库后清理 `media/inbound/` 源文件。图片不走此规则。

## 派工硬约束

- 派工前必须写清目标 profile、任务边界、允许/禁止动作、验收方式和回包格式。
- `delegate_task` 用于短同步子任务；长任务、跨 turn 任务、定时任务不用 `delegate_task`。
- 指定 profile 的长任务优先 Kanban；CLI 可用时可用 `hermes --profile <profile> chat -q ...`。
- 计时和超时以 Hermes 真实配置为准：`delegation.child_timeout_seconds`、`terminal.timeout`、cron 自身限制或命令 timeout。不得使用 `runTimeoutSeconds` / `timeoutSeconds` 这类 OpenClaw 参数。
- 子任务回包必须标注 `status`：`DONE` / `DONE_WITH_CONCERNS` / `NEEDS_CONTEXT` / `BLOCKED`。

## 收口

执行角色最后一次文件改动后必须 fresh verification，再跑 `scripts/review_gate.sh`；无阻断 findings 直接 commit。

并行执行时：各子任务独立做 fresh verification；执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh` 并在满足条件时 commit；大象只汇总结论和证据，不做二道 review/commit。
