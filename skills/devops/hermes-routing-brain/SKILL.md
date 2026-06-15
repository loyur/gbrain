---
name: hermes-routing-brain
description: 大象派工决策的轻量入口 skill。只保留语义分类、难度判定、通道选择、派工载体和 Brief 模板；历史事故与长案例按需读 references。
version: 1.3.0
author: 大象
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, routing, dispatch, multi-agent, profiles, decision]
    related_skills: [hermes-multi-role-system, kanban-orchestrator]
---

# Hermes Routing Brain

> 轻量入口。收到需要派工的任务时加载；默认不加载历史 pitfall 归档。

## 权威顺序

规则冲突时按以下顺序裁决：

1. `rules/routing.md`：派工通道、载体、升级规则、Recall Gate。
2. `rules/roles.md`：角色职责、边界、禁止项。
3. `rules/gates.md`：fresh verification、review gate、结晶、commit。
4. `rules/memory.md`：memory / Rainevo / gbrain 写入边界。
5. 本 skill：只做决策流程和 Brief 模板。
6. `references/*.md`：历史事故、案例、长解释；只在规则不足或踩坑复盘时按需读取。

## 30 秒自检

派工前先回答：

1. 这是问答/澄清，还是需要执行/研究/审查/Wiki/cron？
2. 是否命中高后果：SQL、迁移、权限/密钥/provider、删除/清理、重启、对外发送、实盘、高后果 cron？
3. 是否需要研究、方案、根因、技术取舍？
4. 是否是已知修复/已知改动？是则白虎不是主路径。
5. 同一执行角色是否同一任务连续失败 2 次？是则朱雀复盘重出方案，再交青龙执行。
6. 当前工具面是否有真实载体：`delegate_task`、Kanban、`hermes --profile <profile>`、`cronjob` / `hermes cron`？没有则只输出 Brief 和无法派工原因。
7. **Brief 是否含"修复 X / 改 X / apply patch / 配置改"等显式动词？** 是则**不**派白虎，转青龙/青蛇。Provider 失败（青龙 429）也**不**构成派白虎的合法理由。
8. **改动是否触及 wiki/git 范围边界**？如改 `wiki_manager/`、`MacClaw/`、`.gitignore`、commit 消息——brief 必须**逐文件**声明"走 git / 不走 git"判定依据：
   - **不走 git** = `MacClaw/` 数据 + `wiki_manager/prompts/`
   - **走 git** = `wiki_manager/SKILL.md` / `references/` / `scripts/` / `*.py` 等所有 skill 文件
   - 模糊措辞"wiki 范畴"会被执行者扩大化（参考 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 11 与 `references/dispatch-carrier-decision.md` 6-15 brief commit 段硬约束）。

## 角色速判

| 任务语义 | 角色 | 通道 |
|---|---|---|
| 问答、澄清、分类、汇总 | 大象 `main` | 直接答 |
| 简单难度 repo-contained 执行 | 青蛇 `qingshe` | 直派 |
| 中等执行；困难任务由青龙调用 Claude CLI | 青龙 `qinglong` | 执行 |
| 研究、方案、根因、技术取舍、2 次失败复盘 | 朱雀 `zhuque` | 方案 |
| Wiki 提炼、编译、索引、健康度、入库 | 玄武 `xuanwu` | 直派 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 |
| 定时任务创建、修改、查询、运行记录 | 按 `rules/routing.md` | cron |

白虎只接审查/排查/疑难验证。排查或审查中发现问题可以顺手修复并走 review gate；大象已知 bug、已知配置改、已知 patch 不派白虎，按难度派青蛇/青龙。

朱雀只输出研究、方案、风险边界、验证设计和推荐执行角色；不改文件、不跑脚本、不提交、不做外部副作用。朱雀方案默认作为执行依据，除非方案歧义、涉及大象元规则变更，或与已 commit 规则冲突。

**主公选 A 后（2026-06-15 永久）**：朱雀任何方案（含高后果）都直接落地，**不再主公拍板**。唯一例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突时仍 ask 主公。详见 `references/zhuque-plan-direct-landing-2026-06-15.md`。

## 难度判定

| 维度 | 低 0 | 中 1 | 高 2 |
|---|---|---|---|
| 文件数 | <=3 | 4-7 | >=8 |
| diff 行数 | <=80 | 81-350 | >350 |
| 跨模块 | 否 | 少量 | 多模块 |
| 风险 | 无 Red 项 | 中等风险 | 命中 Red 项 |
| 验证 | 单命令/局部 | 多命令 | 完整验证设计 |

分流：

- 简单且无 Red 项：青蛇直派；Wiki 类派玄武。
- 中等：青龙执行；若核心不清楚，先朱雀方案。
- 困难或命中 Red 项：朱雀方案后交青龙；青龙调用 Claude CLI 处理困难执行结果，并按 `rules/routing.md` 高后果通道和 `rules/gates.md` 收口。

## 载体选择

| 场景 | 载体 |
|---|---|
| 短同步子任务、快速验证 | `delegate_task` |
| 多 profile、长链、多 worker | Kanban 或多个 `hermes --profile <profile>` 进程 |
| 明确单 profile 长任务 | `hermes --profile <profile> chat -q ...` |
| 定时、可重试、需要 delivery | `cronjob` / `hermes cron` |
| 当前工具面缺失 | 只输出 Brief、目标 profile、边界、无法派工原因 |

并行只在操作不同文件/资源、无数据依赖、无执行顺序依赖时使用。每个子任务独立 fresh verification；执行角色按 `rules/gates.md` 收口。

## Brief 模板

```markdown
## 派工 — <profile>

### 任务
<一句话说明用户目标和当前阶段>

### 角色与通道
- 角色：<青蛇/青龙/朱雀/玄武/白虎>
- 通道：<直派/方案/执行/审查/cron>
- 载体：<delegate_task/Kanban/hermes --profile/cronjob/无法派工>

### 边界
- 允许：<允许做什么>
- 禁止：<禁止做什么>
- 高后果：<有/无；若有，范围、回滚、证据要求>
- **wiki/git 范围**（如涉及 `wiki_manager/` / `MacClaw/` / `.gitignore` / commit 消息）：**逐文件**声明"走 git / 不走 git" + 依据（`MacClaw` 数据 + `wiki_manager/prompts/` 不走 git；其它 `wiki_manager/` 子目录都走 git）。禁止用"wiki 范畴"等模糊措辞。
- **commit 段硬约束**（如要 commit）：**(1) 每改动独立 commit**（brief 写明 `commit 1: <msg> | commit 2: <msg>`）+ **(2) 指定 commit message 字符串**（照抄 brief，不允许 `chore:` 缩写）+ **(3) `git add` 明确文件**（绝不 `-A` / `--all`，每个文件列出）+ **(4) 大象派工后必跑 4 件套 verify**（`git log --oneline -N` + `git show <sha> --stat` + `git status --short` + `git check-ignore`）。参考 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 11 与 `references/dispatch-carrier-decision.md` 6-15 brief commit 段硬约束。

### 验收
- Fresh verification：<命令或证据>
- Review gate：执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh`
- 结晶/commit：按 `rules/gates.md` 收口

### 回传
- changed files / diff 摘要
- verification 结果
- review gate 结果
- commit hash 或未提交原因
- 阻塞项和下一步
```

## 按需引用

只在需要时读取：

| 需要 | 文件 |
|---|---|
| 白虎边界与小修 pitfall | `references/baihu-small-repair-pitfalls-2026-06-14.md` |
| 朱雀方案默认落地边界 | `references/zhuque-plan-direct-landing-2026-06-15.md` |
| 派工失败历史坑 | `references/dispatch-pitfalls-2026-06-14.md` |
| 派工载体选择细节 | `references/dispatch-carrier-decision.md` |
| dispatcher 用法 | `references/dispatcher-usage-2026-06-14.md` |
| 跨 profile 写文件 | `references/cross-profile-write-2026-06-14.md` |
| Cron 静默失败与一致性巡检 | `references/cron-silent-failure-2026-06-15.md`, `references/cron-consistency-checker.md` |
| no_agent runtime 治理（独立 venv + 11 wrapper + preflight + checker F） | `references/no_agent_runtime_governance-2026-06-15.md` |
| provider fallback | `references/google-gemini-provider.md` |
| profile config schema | `references/profile-config-schema-2026-06-14.md` |
| 历史完整展开归档 | `references/routing-brain-expanded-archive-2026-06-15.md` |
