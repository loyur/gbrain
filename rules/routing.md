# 路由规则

> 常驻 L1 只放派工判定、红线和工具硬约束；角色细则读 `rules/roles.md`，门禁读 `rules/gates.md`，命令细节读 `TOOLS.md`。

## Recall Gate

- L1 常驻：`AGENTS.md` / `SOUL.md` / `IDENTITY.md` / `USER.md` / `rules/memory.md` / `rules/routing.md`
- L2 命中领域后只读最相关 `SKILL.md`、`rules/*.md` 或 `TOOLS.md`
- L3 仅跨会话踩坑、实盘、权限、配置、跨系统、规则冲突或 L1/L2 不足时用 Rainevo recall

## 三通道路由（v3 中低直派版）

大象收到任务后，先做快速分类，选通道。中低难度 repo-contained 执行由大象直派；只有高难度、复杂、高后果或确需研究方案的任务才走朱雀。

### 🟢 直派通道 — 大象直派青蛇/玄武

全部满足以下条件 → 大象直派，跳过朱雀：

1. 任务类型已知、有成熟工具/脚本可复用
2. 预估为低/中低难度，改动范围清楚（或纯只读查询/日志写入）
3. 不涉及 SQL / 权限 / 密钥 / provider / 对外发送 / 实盘 / 重启 / 删除清理
4. 不需要跨模块理解或完整验证设计
5. 不需要研究或方案设计

**直派对象**：
- 代码/文件/脚本执行 → 青蛇 `qingshe`（27B + SmallCode + CodeGraph + Understand-Anything）
- Wiki 编译/索引/健康度 → 玄武 `xuanwu`

**约束**：青蛇闭环后必须 fresh verification + `scripts/review_gate.sh`，无阻断 findings 后 commit。失败、越界或发现实际复杂度升高时自动升级到朱雀方案通道。

### 🟡 方案通道 — 朱雀方案 → 执行

以下场景走方案通道：

- 高难度或复杂 repo-contained 执行
- 涉及新模块或新类型任务
- 需要研究方案或边界分析
- 跨模块实现、多文件交叉理解或完整验证设计
- 中低难度直派失败、越界或结果不清，需要重新定界

**流程**：大象 → 朱雀研究出方案（标注难度 + 执行角色 + 可并行子任务）→ 朱雀回包 → 大象按方案 `sessions_spawn` 执行角色

**朱雀方案缓存**：朱雀收到任务后先查 `.planning/solutions/index.json`，若已有同类方案（task_hash 命中 + freshness < 7 天）则直接复用，不重复研究。

### 🔴 高后果通道 — 朱雀 + 青龙云端 + 确认

命中以下任一 Red 项 → 高后果通道：

- SQL / 迁移 / 回填
- 权限 / 密钥 / provider 配置
- 删除 / 清理 / 重启
- 对外发送 / 实盘 / 交易参数
- 高后果 cron
- 跨模块重构 + 多文件交叉理解

**流程**：大象 → 朱雀方案 → 青龙 `qinglong` MiniMax-M3 云端执行 → 高风险动作人工确认

### 通道速查表

| 语义 | 默认角色 | 通道 | 说明 |
|---|---|---|---|
| 问答、澄清、状态、进度、结果汇总 | 大象 `main` | — | 直接答；不执行业务、不 review、不 commit |
| 中低难度 repo-contained 执行 | 青蛇 `qingshe` | 🟢 直派 | 大象直派，跳过朱雀 |
| Wiki 提炼、编译、索引、健康度 | 玄武 `xuanwu` | 🟢 直派 | 大象直派 |
| 研究、调研、方案、根因、取舍 | 朱雀 `zhuque` | 🟡 方案 | 输出方案、难度、推荐执行角色、并行子任务标注；不默认写代码 |
| 高难度/复杂执行（多文件/跨模块/需研究） | 朱雀→大象→青蛇/青龙 | 🟡 方案 | 朱雀先出方案、标注独立子任务；大象按方案并行 spawn |
| 高后果/外部副作用 | 朱雀→青龙云 | 🔴 高后果 | 方案 + MiniMax-M3 云端 + 人工确认 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | — | 用户显式要求，或 review 发现 bug/风险/回归/脏改动/测试缺口，或高后果排查 |

复合任务先拆分；拆分后每个子任务独立路由。

## 并行派工规则（v2 新增）

朱雀方案中识别出的独立子任务，由大象一次性并行 spawn，不串行等待：

**并行条件**（全部满足即可并行）：
1. 操作不同文件（无文件冲突）
2. 无数据依赖（任务 B 不需要任务 A 的输出）
3. 无执行顺序依赖

**并行示例**：
```
❌ 串行（旧）：
朱雀出方案 → 大象 spawn 青蛇(m1) → 等待完成 → 大象 spawn 青龙(m2) → 等待完成

✅ 并行（新）：
朱雀出方案（标注 3 个独立任务）→ 大象同时 spawn:
  - 青蛇(task_A)  ─┐
  - 青蛇(task_B)  ─┼─ 并行执行
  - 玄武(task_C)  ─┘
→ 大象等待 completion event/auto-announce 后汇总结果
```

**约束**：
- 朱雀方案必须显式标注"可并行"并说明互不依赖的证据
- 并行 spawn 的每个子任务独立做 fresh verification
- 所有并行子任务完成后，由大象汇总；执行角色按 `rules/gates.md` 完成 `scripts/review_gate.sh`

## 朱雀方案缓存（v2 新增）

朱雀每次研究结果写入 `.planning/solutions/`：

```
.planning/solutions/
├── index.json              # {task_hash: {solution_id, reuse_count, created_at, last_used}}
└── sNNN_<slug>.md         # 方案文件
```

朱雀流程：
1. 收到任务 → 计算 task_hash（基于任务描述 + 涉及文件路径）
2. 查 `index.json` → 命中且 freshness < 7 天 → 直接复用方案，跳过研究
3. 未命中 → 研究出方案 → 写入 `.planning/solutions/` → 回包给大象；由大象派工

## 难度铁律

- **低/中低难度 repo-contained 执行 → 大象直派青蛇 27B**（SmallCode + CodeGraph + Understand-Anything）
- **Wiki 编译/索引/健康度 → 大象直派玄武**
- **高难度/复杂执行、需方案/边界/完整验证设计 → 大象派朱雀先出方案**
- 朱雀出方案后由大象按方案 `sessions_spawn` 青蛇/青龙/玄武/白虎落地；独立子任务由大象并行 spawn；大象不二次拍板执行角色，只负责按方案调度和汇总。
- **高难度/复杂 repo-contained 落地 → 朱雀方案后默认青龙 MiniMax-M3 云端**
- **高后果或外部副作用命中任一 Red 项 → 青龙云端/人工确认**
- 中低直派失败、越界、review finding 闭环或复杂度升高 → 升级朱雀方案，不沿用旧执行角色。

Red 项：跨模块实现、SQL、迁移、权限/密钥/provider、删除/清理、重启、对外发送、实盘、高后果 cron、爬虫运行态验证、多文件交叉理解、测试/CI 闭环。
- 陌生模块、跨模块、多文件交叉理解命中时，朱雀方案可先用 Understand-Anything 做预检；已有图谱显示跨模块影响可作为 Red 项佐证，但不能单独作为最终判定。

## 语义路由

| 语义 | 默认角色 | 通道 | 说明 |
|---|---|---|---|
| 问答、澄清、状态、进度、结果汇总 | 大象 `main` | — | 直接答；不执行业务、不 review、不 commit |
| 研究、调研、方案、根因、取舍 | 朱雀 `zhuque` | 🟡 | 输出方案、难度、推荐执行角色、可并行子任务标注；不默认写代码 |
| 中低难度 repo-contained 执行 | 青蛇 `qingshe` | 🟢 | 27B + SmallCode + CodeGraph + Understand-Anything；大象直派 |
| 高难度/复杂 repo-contained 执行 | 朱雀→青龙 `qinglong` | 🟡/🔴 | MiniMax-M3 云端模型；复杂实现、跨模块验证设计、疑难闭环 |
| 复杂/高风险执行 | 青龙 `qinglong` | 🔴 | 命中 Red 项、跨模块实现、完整验证设计、迁移/重启/权限/SQL/高后果动作；外部副作用走云端/人工确认 |
| Wiki 提炼、编译、索引、健康度 | 玄武 `xuanwu` | 🟢 | 文档附件入库、raw→compiled、索引与健康度；大象直派 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | — | 用户显式要求，或 review 发现 bug/风险/回归/脏改动/测试缺口，或高后果排查 |

复合任务先拆分；拆分后每个子任务独立路由。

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
- 只读预处理/简单草稿 `localmodel-local/hermes-smallcode-qwen36-27b-mtp`；玄武正式编译和 fallback 均走云端模型链；`image-vlm`/`hermes-gemma4-e4b` 仅用于本地图片/OCR 理解
- localmodel 输出只作候选；正式角色必须自行验证，不得直接落地。
- 青蛇 SmallCode 不得重启、删除、迁移、改权限/密钥/provider、对外发送；青龙高难度云端执行仍需遵守高后果确认。

## 微信文档附件

Hermes 微信通道收到 docx/pdf/xlsx/txt 文档附件时，大象直接派玄武编译入库；入库后清理 `media/inbound/` 源文件。图片不走此规则。

## 派工硬约束

- 新任务、首次派角色、白虎审查/风险排查：必须 `sessions_spawn`，传准确 `agentId`
- 并行派工时，大象一次 spawn 所有独立子任务，各自独立执行
- 大象 spawn 子会话后按官方推荐调用 `sessions_yield` 结束当前 turn，等待子会话 completion event/auto-announce 回包；禁止用 `sessions_list`/`subagents` 轮询等待，状态查询只在用户显式询问或调试时按需使用
- `sessions_send` 只用于已有 `sessionId` 补充上下文；会话不存在就改 spawn
- 超时字段只用 `runTimeoutSeconds`：历史/规范字段名只认 `runTimeoutSeconds`，但 Hermes 2026.6.5 起 `sessions_spawn` 不支持 per-call `runTimeoutSeconds`；工具调用参数不得传 `runTimeoutSeconds` 或 `timeoutSeconds`。子会话默认超时只从 `config.yaml` 的 `agents.defaults.subagents.runTimeoutSeconds` 读取；需要上浮时先调整配置或说明无法 per-call 上浮
- session/trajectory 保留策略：主会话及各角色 transcript 保留近 3 天，trajectory/reset/deleted/backup/checkpoint 保留近 2 天；角色目录 >=100MB、旧候选 >=30MB、文件数 >=800、或单文件 >=12MB 时触发提取入库、gzip 归档、删除源文件。
- 子会话回包必须标注 `status`：`DONE` / `DONE_WITH_CONCERNS` / `NEEDS_CONTEXT` / `BLOCKED`

### 超时基线

| agentId | 默认 | 上浮 |
|---|---:|---|
| `qingshe` | 600s | 长链 -> 900s |
| `baihu` | 900s | 交叉审查 -> 1200s |
| `qinglong` | 1200s | 迁移/回填 -> 1800s |
| `xuanwu` | 1200s | 全量索引 -> 1800s |
| `zhuque` | 1800s | 跨系统研究 -> 2400s |

## 收口

执行角色最后一次文件改动后必须 fresh verification，再跑 `scripts/review_gate.sh`；无阻断 findings 直接 commit。

并行执行时：各子任务独立做 fresh verification；执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh` 并在满足条件时 commit；大象只汇总结论和证据。

大象只汇总结论和证据，不做二道 review/commit。
