# 路由规则

> 派工通道、载体、升级规则和 Recall Gate 的唯一规则源。角色边界读 `rules/roles.md`；门禁闭环读 `rules/gates.md`；记忆边界读 `rules/memory.md`；派工 Brief 可用 `skills/devops/hermes-routing-brain/SKILL.md`。

## Recall Gate

- L1 常驻：`AGENTS.md` / `SOUL.md` / `rules/memory.md` / `rules/routing.md`。
- L2 命中领域后只读最相关的 `rules/*.md`、profile `SOUL.md` 或 `SKILL.md`。
- L3 仅在跨会话踩坑、实盘、权限、配置、跨系统、规则冲突或 L1/L2 不足时用 Rainevo/gbrain recall。
- L5 真相核实必须回源：规则文件、profile `config.yaml`、Wiki compiled 或原始文档优先；gbrain 只是索引。

## Hermes 执行载体

只使用 Hermes 真实载体，不再使用旧式会话派工接口。

| 载体 | 适用 |
|---|---|
| `delegate_task` | 短同步子任务、快速并行验证 |
| Kanban dispatcher | 多 profile、长链、多 worker 协作 |
| `hermes --profile <profile> chat -q ...` / tmux / background terminal | 指定 profile 的一次性或长任务 |
| `cronjob` / `hermes cron` | 定时、可重试、需要 delivery 的任务 |

当前工具面没有对应载体时，只输出 Brief、目标 profile、边界和无法派工原因；不得声称已经切到目标 profile。

## 三通道路由（v3 中低直派版）

### 直派通道

满足全部条件才直派：任务类型已知、有成熟工具/脚本、范围清楚、无 Red 项、不需要研究/方案/根因、不需要跨模块理解或完整验证设计。

本地 SmallCode 路由事实：

- 白虎 simple/simple-code `smallcode-local/qwen27b`：低风险、低复杂度、repo-contained 小修（2026-06-16 起 12B 已下线，统一 27B；2026-06-24 起后端统一切到 Ollama）。
- 白虎 medium `smallcode-local/qwen27b`：中等 repo-contained 候选执行；失败、越界或结果不清时升级青龙/朱雀。
- localmodel 输出只作候选，正式角色必须自行验证。

- 简单 repo-contained 代码/文件/脚本小修 → 白虎。
- Wiki 编译/索引/健康度 → 玄武。
- 白虎第一次失败、越界或结果不清 → 升级青龙；若问题本质变成研究/方案/根因 → 先派朱雀。

### 方案通道

以下情况先派朱雀出方案：复杂/困难、新模块、新类型、跨模块、多文件交叉理解、完整验证设计、技术取舍、根因分析、直派失败后原因不清。

朱雀方案必须给出：难度、执行角色、改动范围、风险边界、回滚路径、验证方式、可并行子任务和建议载体。L4 任务朱雀直接执行；低风险小修可按方案派白虎，中等/困难或高后果默认派青龙。

### 高后果通道

Red 项：SQL/迁移/回填、权限/密钥/provider、删除/清理/重启、对外发送、实盘/交易参数、高后果 cron、跨模块重构。

流程：大象 → 朱雀出方案和风险边界 → 朱雀直接执行（L4）或大象派青龙执行（L2/L3） → 复验、review gate、commit。默认不再要求用户二次拍板；只有方案歧义、涉及大象自身元规则变更、或方案与已提交规则冲突时才先澄清。

## 语义路由

| 任务语义 | 角色 | 通道 |
|---|---|---|
| 问答、澄清、状态、结果汇总 | 大象 `main` | 直接答 |
| 简单 repo-contained 执行 | 白虎 `baihu` | 直派 |
| 中等执行 | 青龙 `qinglong` | 执行 |
| 困难执行 | 青龙 `qinglong` 调用 zcode | 执行 |
| L4 特难研究/方案/根因/技术取舍 | 朱雀 `zhuque` | 方案+执行 |
| 问题审查、风险排查、疑难验证 | **朱雀** `zhuque` | 审查 |
| Wiki 提炼、编译、索引、健康度 | 玄武 `xuanwu` | 直派 |
| 简单 repo-contained 执行 | 白虎 `baihu` | 直派 |
| 高后果/Red 项落地 | 朱雀方案+执行 | 高后果 |

难度分四级（口径以 `AGENTS.md` 为准，2026-06-16 主公明确）：L1 简单 → 白虎直派；L2 中等 → 青龙直派；L3 困难 → 青龙调用 zcode 并负责最终闭环；L4 特难 → 朱雀出方案 + 朱雀执行。L4 触发条件和分流细则见 `skills/devops/hermes-routing-brain/SKILL.md`。白虎不是默认二次门禁。

## 并行派工

朱雀方案中明确独立的子任务，可以用 `delegate_task` batch、Kanban 多任务或多个独立 profile 进程并行。

并行条件：操作不同文件/资源、无数据依赖、无执行顺序依赖。每个子任务必须独立 fresh verification；全部完成后大象只汇总证据，不做二次 review/commit。

## localmodel / SmallCode

- localmodel 只读预处理走 `scripts/localmodel_assist.py`。
- 白虎受限执行走 `scripts/smallcode_local_exec.py <simple|simple-code|medium>`；其 `medium` 只是工具内部档位，不改变 Hermes 难度路由。
- localmodel/SmallCode 输出只是候选，正式执行角色必须自行验证。

## 微信文档附件

`media/inbound/` 只作为入站附件缓冲。Wiki 入库、编译、索引和健康度由玄武处理；需要方案或分类边界时先派朱雀。

## 派工硬约束

- 大象不执行业务、不 review、不 commit；自身元规则变更按 `rules/gates.md` 收口。
- 派朱雀研究/复盘/方案/L4 执行；L1-L3 仍派白虎/青龙。
- 白虎只在显式要求、review 异常、结论不清或高后果排查时介入审查；独立修 bug 派青龙/白虎。
- 任务涉及删除/覆盖、对外发送、权限、凭据、实盘或高后果配置时，走高后果通道。
- 同类工具错误连续 >=3 次停止重试，升级朱雀复盘或回报无法继续原因。

## 连续失败规则

详见 `rules/roles.md` §失败升级。本文件只保留路由升级通道指针，不重复定义失败处理流程。

## 收口

执行角色按 `rules/gates.md` 跑 fresh verification、review gate、Rainevo crystallize 和 commit。并行任务各自验证；大象只汇总结论、证据和未解决风险。
