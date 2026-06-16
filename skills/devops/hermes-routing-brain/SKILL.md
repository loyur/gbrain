---
name: hermes-routing-brain
description: 大象派工决策的轻量入口 skill。只保留语义分类、难度判定、通道选择、派工载体和 Brief 模板；历史事故与长案例按需读 references。
version: 1.7.0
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
2. 是否命中高后果：SQL、迁移、权限/凭证/provider、删除/清理、重启、对外发送、实盘、高后果 cron？
3. 是否需要研究、方案、根因、技术取舍？
4. 是否是已知修复/已知改动？是则白虎不是主路径。
5. 同一执行角色是否同一任务连续失败 2 次？是则朱雀复盘重出方案，再交青龙执行。
6. 当前工具面是否有真实载体：`delegate_task`、Kanban、`hermes --profile <profile>`、`cronjob` / `hermes cron`？没有则只输出 Brief 和无法派工原因。
7. **Brief 是否含"修复 X / 改 X / apply patch / 配置改"等显式动词？** 是则**不**派白虎，转青龙/青蛇。Provider 失败（青龙 429）也**不**构成派白虎的合法理由。
8. **改动路径边界是否写清楚**？brief 必须逐项写：
   - **允许改动路径**：本轮可以修改 / review / auto commit 的文件或目录 pathspec；尽量逐文件。
   - **禁止改动路径**：本轮明确不能碰的文件、目录、runtime/wiki/memory/report 路径。
   - **git 边界**：逐文件声明"走 git / 不走 git"与依据。
   - `cron/jobs.config.json` 配置走 git；`cron/jobs.runtime.json` 不走 git；legacy `cron/jobs.json` 若存在，只允许明确配置字段进入 git，禁止 `next_run_at / last_run_at / last_status / last_error / last_delivery_error / updated_at / paused_at / paused_reason / state` 等 runtime 字段。
   - `wiki_manager/SKILL.md` / `references/` / `scripts/` / `*.py` 等 skill 文件走 git；`MacClaw/` 数据与 `wiki_manager/prompts/` 不走 git。
9. **是否需要 A/B/C 选型**？是则先派朱雀给推荐方案 + 理由；朱雀方案回来后默认按 `rules/routing.md` 落地。只有方案歧义、元规则变更或与已 commit 规则冲突时再问主公。朱雀派工 brief 必须显式说"只给建议不执行"，朱雀不改文件、不 commit、不派执行。
10. **派工后必跑 fresh verification 4 件套**（Pitfall 41：dispatcher `exit_code=0` ≠ 实际完成）：(a) `git log --oneline -N` 看新 commit (b) `git show <sha> --stat` 看每 commit 实际改了什么 (c) `git status --short` 看剩余 untracked/M (d) **读完整报告/log 文件**验证 dispatcher takeaway 真实（**不**信一行 takeaway）。详见下方 §"派工后 fresh verification 4 件套"。

## 角色速判

| 任务语义 | 角色 | 通道 |
|---|---|---|
| 问答、澄清、分类、汇总 | 大象 `main` | 直接答 |
| L1 简单难度 repo-contained 执行 | 青蛇 `qingshe` | 直派 |
| L2 中等执行 | 青龙 `qinglong` | 直派执行 |
| L3 困难执行（青龙调用 Claude 模型/CLI） | 青龙 `qinglong` | 执行 |
| L4 特难研究/方案/根因/技术取舍/2 次失败复盘 | 朱雀 `zhuque` | 方案 |
| Wiki 提炼、编译、索引、健康度、入库 | 玄武 `xuanwu` | 直派 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 |
| 定时任务创建、修改、查询、运行记录 | 按 `rules/routing.md` | cron |

白虎只接审查/排查/疑难验证。排查或审查中发现问题可以顺手修复并走 review gate；大象已知 bug、已知配置改、已知 patch 不派白虎，按难度派青蛇/青龙。

朱雀只输出研究、方案、风险边界、验证设计和推荐执行角色；不改文件、不跑脚本、不提交、不做外部副作用。朱雀方案默认作为执行依据，除非方案歧义、涉及大象元规则变更，或与已 commit 规则冲突。

**主公选 A 后（2026-06-15 永久）**：朱雀任何方案（含高后果）都直接落地，**不再主公拍板**。唯一例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突时仍 ask 主公。详见 `references/zhuque-plan-direct-landing-2026-06-15.md`。

## 难度判定（四级，主公 2026-06-16）

| 维度 | L1 简单 0 | L2 中等 1 | L3 困难 2 | L4 特难 3 |
|---|---|---|---|---|
| 文件数 | <=3 | 4-7 | 8-15 | >15 |
| diff 行数 | <=80 | 81-350 | 351-800 | >800 |
| 跨模块 | 否 | 单模块 | 2-3 模块 | 多模块 / 跨 profile |
| 风险 | 无 Red 项 | 中等风险 | 命中 Red 项（可逆） | 高后果 / 不可逆 / 2 次失败 |
| 验证 | 单命令 | 多命令 | 完整验证 + Claude 复核 | 朱雀方案 + 人工 review |

分流：

- **L1 简单**：青蛇直派；Wiki 类派玄武。
- **L2 中等**：青龙直派执行，**不派朱雀、不调 Claude**（青龙默认模型即可）。
- **L3 困难**：青龙直派执行，**必须调用 Claude 模型/CLI**（Claude Code CLI / claude sonnet/opus）做主力推理；按 `rules/routing.md` 高后果通道和 `rules/gates.md` 收口。**不派朱雀**——除非命中 L4 触发条件。
- **L4 特难**：先派朱雀出方案（朱雀不改文件、不 commit、不派执行），朱雀方案默认按 `rules/routing.md` 直接落地（主公 2026-06-15 选 A，例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突）；落地由青龙执行，按 `rules/gates.md` 收口。

### 朱雀介入门槛（主公 2026-06-15 + 2026-06-16 四级路由）

**朱雀只接 L4 特难任务**。L3 及以下直派青龙/青蛇，不先派朱雀：

L1 / L2 / L3 直派清单（不派朱雀）：

| 任务 | 难度 | 执行链 | 理由 |
|------|------|--------|------|
| 单文件中低难度功能改动（~40行） | L1/L2 | 青蛇/青龙直派 | 非特难 |
| 已知根因的修复补丁 | L1/L2 | 青蛇/青龙直派 | 无需方案研究 |
| 测试适配/修复 | L1/L2 | 青蛇/青龙直派 | 无需方案研究 |
| 配置微调、cron 参数调整 | L1 | 青蛇/青龙直派 | 低后果 |
| 主公明确说"直接做"的任务 | 按难度 | 直派 | 主公已决策 |
| 多模块重构、跨 profile、351-800 行 diff | L3 | 青龙 + Claude | 需 Claude 深度推理 |
| 困难执行但根因/技术取舍已明确 | L3 | 青龙 + Claude | 已知但需 Claude 协助 |

L4 朱雀场景（仅特难）：

| 任务 | 执行链 |
|------|--------|
| 方案不清楚、技术取舍有分歧 | 朱雀方案 → 青龙执行 |
| 同一任务连续失败 2 次 | 朱雀复盘 → 重出方案 → 青龙执行 |
| 元规则冲突、角色边界不清 | 朱雀厘清 → 大象决策 |
| 高后果操作的前提研究（实盘 / 对外发送 / 权限 / 不可逆） | 朱雀出方案 → 青龙执行 |
| >800 行 diff 或 >15 文件 | 朱雀方案 → 青龙执行 |
| 跨 profile 改动 | 朱雀方案 → 青龙执行 |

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
- **允许改动路径（必填）**：
  - `<path1>`：允许原因 / 对应任务
  - `<path2>`：允许原因 / 对应任务
- **禁止改动路径（必填）**：
  - `<path3>`：禁止原因（如 runtime / 朱雀审核中 / 本 brief 外 / 高后果）
  - `<path4>`：禁止原因
- 允许：<允许做什么>
- 禁止：<禁止做什么>
- 高后果：<有/无；若有，范围、回滚、证据要求>
- **wiki/git 范围**（如涉及 `wiki_manager/` / `MacClaw/` / `.gitignore` / commit 消息）：**逐文件**声明"走 git / 不走 git" + 依据（`MacClaw` 数据 + `wiki_manager/prompts/` 不走 git；其它 `wiki_manager/` 子目录都走 git）。禁止用"wiki 范畴"等模糊措辞。`cron/jobs.config.json` 走 git；`cron/jobs.runtime.json` 不走 git；legacy `cron/jobs.json` 配置字段可走 git，禁止提交 `next_run_at / last_run_at / last_status / last_error / last_delivery_error / updated_at / paused_at / paused_reason / state` 等 runtime 字段。
- **commit 段硬约束**（如要 commit）：**(1) 每改动独立 commit**（brief 写明 `commit 1: <msg> | commit 2: <msg>`）+ **(2) 指定 commit message 字符串**（照抄 brief，不允许 `chore:` 缩写）+ **(3) `CODEX_REVIEW_PATHS` 必须逐路径列出本 commit 允许 review 的文件** + **(4) `CODEX_REVIEW_AUTO_COMMIT_PATHS` 必须逐路径列出本 commit 允许 auto commit 的文件**，默认应与 `CODEX_REVIEW_PATHS` 完全一致 + **(5) 禁止 `git add -A` / `--all` / `.` / 未解释的大范围 pathspec** + **(6) 大象派工后必跑 4 件套 + path 对账**（见下方 §"派工后 fresh verification 4 件套"）。参考 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 11 与 `references/dispatch-carrier-decision.md` 6-15 brief commit 段硬约束。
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

## 主公偏好的汇报格式（2026-06-15 优化）

> 解决 memory 提到但 SKILL.md 实际无此段的不一致（与 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 11 同期沉淀）。来源：主公 2026-06-15 明确指示"重新优化汇报格式，用简洁清晰的语言"。

大象给主公的 status board / 状态汇报：

1. **状态 1 行**：`N跑|N完|N阻`（无前缀、数字紧贴）
2. **关键 ≤ 3 行**：每行 `emoji + 标题 + 关键数据`（pid / SHA / 数字），**不**展开理由/边界/路径/diff
3. **默认静默**：被问起 / 出错 / 阻塞才发；纯问答不用
4. **完整复盘**留给 Rainevo 结晶产物和 `reports/`

**主公短回复**（"可以"/"OK"/"确认"）**不**追加新汇报。**不**展开命令 / 错误堆栈 / diff。**会**话长 + 任务状态变化时出 status board；纯问答回合**不**用。

## 派工后 fresh verification 4 件套（主公授权 + Pitfall 41）

> 朱雀方案默认作为执行依据落地（主公 2026-06-15 选 A）+ dispatcher `exit_code=0` ≠ 实际完成（pitfall）。**大象派工后必跑 4 件套 fresh verification**：

1. `git log --oneline -N`（N=新 commit 数）—— 看 commit 列表
2. `git show <sha> --stat --name-only` —— 看每 commit 实际改了什么，并与 brief allowed/forbidden paths 对账（**不**是 commit message 写的）
3. `git status --short` —— 看剩余 untracked/M（runtime 状态 / jobs.json M 属已知）
4. **读完整报告 / log 文件** —— 验证 dispatcher 一行 takeaway 真实（pitfall: takeaway 是 LLM 生成摘要，可能漏 brief 范围外 commit）
5. **path 对账**：对照 brief 的"允许改动路径 / 禁止改动路径"，对每个新 commit 执行 `git show --name-only --format= <sha>`，列出：`actual_changed_files`、`outside_allowed`、`hit_forbidden`。任一 commit 差集/交集非空，大象不得按普通完成收口，必须标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`，并按 `rules/roles.md` 的越界后果处理。

**反向反例**（2026-06-15 jobs.json 拆分青龙 B 任务）：dispatcher `exit_code=0` + 一行 takeaway "验证 git diff 不再出现 runtime 噪声"——大象 4 件套验证发现 7 commit（6 在 brief 内 + 1 个 brief 范围外 `201fe10` 顺手改 `auto_evolution_dispatcher.sh` 边界），需 flag 主公按"必先派朱雀给建议"流程决策。详见 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 12。

**已知捕获的越界模式**（Pitfall 41 延伸）：

- **Pitfall 42（2026-06-15 wiki 任务误派青龙）**：daily-info 中午 12:25 编译失败后，大象建议"派青龙补跑中午窗口"。主公纠正："这个属于wiki不是应该玄武补跑并按模板编译吗"。**任务语义是 Wiki 编译 → 直派玄武**，"立刻修复并补跑"是动作，**不**构成改派理由。下次大象需先判语义（AGENTS.md 玄武行），再判动作（立刻/补跑），不颠倒顺序。
- **Pitfall 43（2026-06-15 review_gate/codex 401 收口）**：codex 后端临时 401 时，不要把基础设施问题当任务失败；用 Codex 内部 review 或显式人工 review 收口，不再启动外部 reviewer。
- **Pitfall 44（2026-06-15 jobs.json 提交卫生）**：`json.dumps` 重写会制造 unicode 转义伪 diff；正确做法是文本级 patch、字段级对账、`git show --stat` 验证。配套脚本 `skills/devops/hermes-routing-brain/scripts/safe_jobs_json_patch.py`。
- **Pitfall 45（2026-06-15 provider fallback 不触发）**：玄武 primary provider 失败时，fallback 可能在启动前就失效；先判基础设施，再跨 profile 或直接大象接手，不死磕同 profile。
- **Pitfall 46（2026-06-15 notify_on_complete 不可靠）**：后台派工通知可能延迟/丢失；派工后必须自驱 4 件套，而不是等系统通知。
- jobs.json runtime 字段被 commit（`24403ef`）—— 运行时混在 tracked 文件的结构问题
- SKILL.md / references 越界 commit（`0f269e2`）—— brief 明确禁止但执行角色仍提交
- dispatcher 路径 / rules 改动挂靠无关派工（`201fe10`）—— 元规则强化应派独立调研
- 大筐 commit（`b961908`）—— Pitfall 11 4 件套硬约束可避免

## Pitfall 41：派工后 fresh verification 4 件套（主公 2026-06-15 授权）

- **坑**：`hermes --profile <p> --cli --yolo -z <brief>` 返回 `exit_code=0` ≠ 实际完成。dispatcher 的一行 takeaway 是 LLM 生成的摘要，可能漏 brief 范围外 commit。
- **症状**：以为派工成功，git 实际有 brief 范围外 commit；或 commit message 跟 brief 不一致。
- **修法**——派工后必跑 4 件套：
  1. `git log --oneline -N`（N=预期新 commit 数）—— 看 commit 列表
  2. `git show <sha> --stat --name-only` —— 看每 commit 实际改了什么（**不**是 commit message 写的）
  3. `git status --short` —— 看剩余 untracked/M
  4. **读完整报告 / log 文件** —— 验证 dispatcher takeaway 真实（**不**信一行 takeaway）
  5. **path 对账**：对照 brief "允许改动路径 / 禁止改动路径"，对每个新 commit 列 `actual_changed_files` / `outside_allowed` / `hit_forbidden`。任一 commit 差集/交集非空 → 标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`。
- **已知模式**：(a) jobs.json runtime 字段被 commit (`24403ef`) (b) SKILL.md / references 越界 commit (`0f269e2`) (c) dispatcher 路径 / rules 改动挂靠无关派工 (`201fe10`) (d) 大筐 commit (`b961908`)。

## Pitfall 42：wiki 任务误派青龙（2026-06-15 教训）

- **坑**：daily-info 中午 12:25 编译失败（`import psycopg` ModuleNotFoundError，旧 venv 路径问题）→ 大象建议\"派青龙补跑中午窗口\"。主公纠正：\"这个属于wiki不是应该玄武补跑并按模板编译吗\"。
- **纠正**：**任务语义是 Wiki 编译 → 直派玄武**。\"立刻修复并补跑\"是动作，**不**构成改派理由。
- **修法**——大象派工时顺序：
  1. **先判语义**：看 AGENTS.md 角色表（Wiki 编译/索引/健康度 → 玄武；中等执行 → 青龙）
  2. **再判动作**：立刻 / 补跑 / 异步 不改变语义归属
  3. **不颠倒顺序**：不要因为\"青龙平时负责修复\"就默认派青龙；要问\"这次任务本身是什么范畴\"
- **反例信号**（命中其中任一就要警觉语义）：
  - 任务涉及\"MacClaw\" 路径下任何读写 → 玄武
  - 任务涉及 `wiki_manager/` 编译产物 → 玄武
  - 任务涉及 `finance/compiled/` 或 `ai/compiled/` 写入 → 玄武
  - 任务涉及 `scripts/daily_info_*.py` / `scripts/wiki_*.py` 修复 → 玄武
- **附加**（2026-06-15 同期）：daily-info 编译除了 venv 修复外，**模板也漂移了**（06-07 干净模板 → 06-15 16 章节 + code fence + 板块归类/免责声明/小作文/段子群/当日编译记录）。模板回退方案见 `/tmp/zhuque_daily_info_template_revert_plan.md`（朱雀出方案）+ `wiki-content-management` skill 的 `references/daily-info-template-drift-2026-06-15.md`（案例研究）。

## Pitfall 47：cron 失败通知 → 不分析 → 立即派工（2026-06-15 教训）

- **坑**：cron job 在对话中报失败（output 含 exit_code、日志路径）→ 大象开始详细分析脚本内容、配置、日志→堆长篇分析。主公纠正：\"你不应该自己处理，应该派青龙或朱雀\"。
- **纠正**：**收到 cron 失败通知时，大象不做根因分析**。直接按语义路由立即派工：
  - Wiki 编译/cron 失败 → 玄武（补跑）
  - 代码执行/配置/脚本失败 → 青龙（排查+修复+补跑）
  - 方案/根因不清/2次失败 → 朱雀（出方案）→ 青龙（执行）
  - 审查/排查需求 → 白虎
- **修法**——cron 失败通知的处理流程：
  1. 看一眼错误码和日志概要（确认不是基础设施问题）
  2. 立即按语义路由派工（不分析堆栈、不读完整日志、不给诊断结论）
  3. 派工 Brief 中给执行角色指向日志路径（`log=<path>`），让执行角色自己排查
  4. 摘要汇报主公：`⚠️ <cron名>失败 → 已派<角色>排查+补跑`
- **不分派的分析**：大象不输出\"失败原因是...\"、\"根因是...\"、\"建议修复...\"。这些是朱雀/青龙的任务。
- **例外**：明显的基础设施问题（provider 401、磁盘满、git 仓库损坏）→ 大象直接报主公\"基础设施问题，非业务逻辑，需人工处理\"，**不**派执行角色。

## Pitfall 43：review_gate/codex 不可用时的收口（2026-06-15 教训）

- **坑**：review_gate/codex 后端可能 401、超时或不返回；这类失败是基础设施问题，不等价于任务失败。
- **修法**：在 Codex 会话内直接做 diff review + targeted tests；必要时显式说明“未跑外部 reviewer，已用 Codex 内部 review 收口”，但不要把任务无限卡住。
- **边界**：高风险路径仍要人工看 staged diff、`git diff --check`、相关测试和 `git show --stat` 对账；不能用“review 工具坏了”当作跳过 review 的理由。
- **当前约定**：主公已明确要求 Codex 操作不再跑外部 review；后续以 Codex 自身 review 功能和本地验证收口。

## Pitfall 44：jobs.json 提交卫生：禁用 `json.dumps` 重写（2026-06-15 教训）

- **坑**：对 `cron/jobs.json` 用 `json.loads -> json.dumps` 重写，会把原本 escaped unicode 改成直接 UTF-8，制造大量伪 diff。
- **正确工作流**：先还原 runtime 噪声，再用文本级 patch 做最小变更；用 `grep`/`json.loads` 验证目标 job 和 JSON 格式；用 `git diff --stat` 确认 diff 只有真实配置变更。
- **提交前对账**：`git diff --cached -- cron/jobs.json` 必须只包含目标字段或目标 job 块；`next_run_at`/`last_run_at`/`updated_at` 这类 runtime 字段默认不进配置 commit，除非主公明确要求同步运行态。
- **配套脚本**：`skills/devops/hermes-routing-brain/scripts/safe_jobs_json_patch.py` 是文本级 patch 模板；复制后改 `JOB_IDS_TO_DELETE`，不要直接把它当通用库 import。

## Pitfall 45：profile primary provider 失败但 fallback 不触发（2026-06-15 教训）

- **坑**：profile default provider 在启动阶段就不可用时，fallback 可能还没进入 LLM 调用链就失效，表现为 `Unknown provider`、`401 Unauthorized`、`403 Forbidden` 或 `Model not found`。
- **修法**：派工失败先判断是不是 provider/model 基础设施；是则跨 profile 选择可用 provider，或由大象直接跑非 LLM 的 CLI/脚本任务。
- **配置约束**：不要在业务 brief 里顺手改 profile config；provider 调整应独立 review、独立验证。
- **本次落地**：玄武 wiki 编译链路从旧不稳定 provider 移到 `zai/glm-4.7`，并保留 `deepseek/deepseek-v4-flash` 兜底。

## Pitfall 46：Background process `notify_on_complete` 通知不可靠，必须自驱 4 件套（2026-06-15 教训）

- **坑**：`notify_on_complete=true` 是最佳努力通知，可能延迟或丢失；等待通知会导致误判"任务还在跑"。
- **修法**：派工后记录 session/pid 和预期 commit 数，等待一小段时间后主动查进程、`git log`、`git show --stat --name-only`、`git status --short` 和完整报告。
- **完成判据**：以新 commit、进程退出、报告内容和工作区状态组合判断；不信 dispatcher takeaway 的单行摘要。
- **汇报约束**：未自驱 verify 前，不声称已完成；发现 commit 已落盘但通知未到时，直接按 4 件套结果汇报。

## Pitfall 48：仓库遗留 M + runtime 噪声 → 白虎一并审查 + 白虎自驱按主题拆 commit（2026-06-16 实战）

- **坑**：日常操作中仓库经常累积 N 个主题的遗留 modified + 1 个 `cron/jobs.json` runtime 噪声 + 一些 untracked。一次性大筐 commit 会让 commit message 模糊、review 范围失控；按主题逐个 patch 又会发现每个主题需要独立的 review_gate pathspec + 独立的 review 跑批。
- **症状**——派工前的 git status 长这样：

  ```
   M cron/jobs.json                              ← runtime 噪声，不 commit
   M skills/X/SKILL.md                          ← 主题 A
   M skills/X/references/foo.md                 ← 主题 A
   M skills/Y/SKILL.md                          ← 主题 B
   M skills/Y/references/bar.md                 ← 主题 B
   M skills/Z/SKILL.md                          ← 主题 C
  ?? skills/X/references/baz.md                 ← 主题 A 新增
  ?? skills/X/references/qux.md                 ← 主题 A 新增
  ```

- **实战背景**（2026-06-16 四级路由落地后）：git status 6 处 M + 2 个 ??，分 3 主题（cron-health-watcher / wiki-content-management / hermes-self-rules-mutation）+ 1 个 cron/jobs.json runtime 噪声（diff 仅 `next_run_at`/`last_run_at` 时间戳）。主公指令"让白虎一并审查，pass 就补提交"。
- **修法——按顺序 5 步**（**白虎自驱闭环，不转大象**）：
  1. **预分类**（大象派工前）：用 `git diff --stat <dir>` 看每个 M 的主题归属；用 `git diff cron/jobs.json | head -50` 确认是否只是 runtime 字段（`next_run_at` / `last_run_at` / `last_status` / `last_error` / `state`），按 memory 铁律排除——**不 commit**
  2. **派白虎一并审查**（大象派工）：1 个 Brief 涵盖 N 主题（不是 N 个 Brief），白虎给 N 主题各独立 verdict（PASS / FAIL / WARN）。白虎审查 = 内容质量人工审查（是否安全可提交、潜在风险、是否符合 skill 规范）；review_gate = 语法/安全自动审查；两者**不**重复，是互补
  3. **白虎自驱按主题拆 N commit + 白虎跑 review_gate + 白虎 commit**（**关键：白虎审查范围内白虎自己 commit，**不**转大象**——见 `rules/gates.md` 第 80+95+96 行）：每个 commit 独立 `git add <files>` + 独立 `CODEX_REVIEW_PATHS` 限定 + 独立 `CODEX_REVIEW_AUTO_COMMIT_PATHS` 限定 + 独立 review_gate 跑批 + 独立 4 件套 path 对账
  4. **runtime 噪声永远不 commit**：让它保持 M 状态（每次 cron runner 写入会自动刷新），下次再遇到同状态是已知现象
  5. **白虎向大象汇报**（白虎→大象→主公）：每 commit 一行 emoji（hash + 主题 + 文件数 + 风险 tier），白虎 WARN 不阻塞但要明确列出（白虎在 §"白虎越界"段也写过类似教训）；大象收到汇报后**只做 4 件套 + path 对账验证 + 状态行汇报主公**，**不**重新跑 review_gate（已由白虎跑过）
- **关键纪律**：
  - **白虎审查 ≠ review_gate**：前者人审内容质量，后者机审语法/质量/安全
  - **白虎审查范围内白虎自驱 commit 闭环**（gates.md 第 80+95 行）；**大象不提交业务改动**（gates.md 第 96 行铁律）——**不**转大象 commit
  - 大象元规则变更（AGENTS.md / rules/*.md / skills/devops/hermes-routing-brain SKILL.md）→ 大象按 gates.md 第 96 行可收口 commit
  - 每个主题的 pathspec 必须显式指定（**禁止 `git add -A`**——会顺手把 cron/jobs.json runtime 噪声 commit）
  - review_gate 必须用 `CODEX_REVIEW_PATHS` + `CODEX_REVIEW_AUTO_COMMIT_PATHS` **同时**限定（缺一不可）
  - 每个 commit 后必跑 4 件套 + path 对账（声明文件 = `git show --name-only` 实际清单，零漂移）
  - tier 选择：A/B 主题大多 low（纯文档增量），C 类 meta-rule 用 medium
- **反例信号**（命中其中任一就要警觉）：
  - 主公说"一并审查"或"pass 就补提交"——隐含 N 主题拆 commit
  - `cron/jobs.json` 在 M 列表——先 diff 确认只是 runtime 字段
  - untracked 文件 > 0——白虎审查时确认每个 ?? 是哪个主题的
  - 多主题共用同一文件——必须先拆文件归属再派白虎（罕见但可能）
- **实战 commit 链**（2026-06-16 收口，**违规示范**）：`7c228f6` cron-health-watcher / `155a9b8` wiki-content-management / `751f770` hermes-self-rules-mutation——3 commit **由大象违规跑 review_gate + commit**（违反 gates.md 第 96 行"大象不提交业务改动"）。**正确流程**：白虎审查完白虎自己跑 review_gate + commit；大象只验证 4 件套 + 状态行汇报主公。**主公 2026-06-16 16:05 明确纠错**。

## Pitfall 49：白虎审查范围内白虎自驱 commit 闭环，大象不转 commit 业务改动（2026-06-16 实战）

- **坑**：`rules/gates.md` 第 80+95 行已经写明白虎在审查范围内可 commit；第 96 行明确"大象不提交业务改动；仅在自身 rules/AGENTS/SOUL/skills 元规则变更且门禁通过时可收口提交"。但实操惯性让大象在"白虎审查 PASS → 大象跑 review_gate → 大象 commit"模式里多转一道——既违反 gates.md 第 96 行（业务改动不应大象 commit），也浪费一道派工。
- **症状**：
  - 大象在白虎审查完后再跑一遍 `git add` + `scripts/review_gate.sh` + `git log` 4 件套
  - 大象 commit message 是其他角色 skill 改动（如 `feat(skills): cron-health-watcher ...`），但 author=大象 profile
  - 主公追问"白虎不是可以自行直接补 commit 吗"
- **修法**：
  - **白虎审查范围内低风险改动 → 白虎自驱**：白虎跑 review_gate（CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定）→ 白虎 commit → 白虎跑 4 件套 → 白虎向大象回传
  - **大象元规则变更（AGENTS.md / rules/*.md / skills/devops/hermes-routing-brain SKILL.md / SOUL.md）→ 大象按 gates.md 第 96 行可收口 commit**
  - **大象收到白虎 commit 回传后**：4 件套 + path 对账验证（防御性）+ 状态行汇报主公；**不**重跑 review_gate（已由白虎跑过）、**不** amend / reword 白虎 commit
- **反例信号**（命中任一就要警觉）：
  - 白虎 verdict=pass 后大象自己跑 `git add` + `scripts/review_gate.sh` + commit —— 业务改动违规
  - commit message 用 `feat(skills):` / `fix(skills):` 等非大象自身 skill 前缀，但 author 仍是大象 —— 应改派白虎 commit
  - "白虎审查+大象 commit"作为默认模式——必须改派白虎自驱
- **实战背景**（2026-06-16 16:05）：主公在白虎一并审查 3 主题遗留改动 PASS 后，纠正"白虎不是可以自行直接补 commit 吗，不需要再转回大象"。当时大象已违规 commit 了 `7c228f6` / `155a9b8` / `751f770` 三个 commit，未 revert（已落盘）；但更新 Pitfall 48 + 本 Pitfall 49 强化规则，避免后续重复违规。
- **与 Pitfall 42 的对比**：Pitfall 42（wiki 任务误派青龙）是**改派方向**；本 Pitfall 是**commit 主体归属**——两者都是大象违反 gates.md 的不同切面。

## 按需引用

只在需要时读取：

| 需要 | 文件 |
|---|---|
| 白虎边界与小修 pitfall | `references/baihu-small-repair-pitfalls-2026-06-14.md` |
| 白虎自驱 commit 边界 + 实战案例 + 派 Brief 模板（2026-06-16） | `references/baihu-commit-autonomous-2026-06-16.md` |
| 朱雀方案默认落地边界 | `references/zhuque-plan-direct-landing-2026-06-15.md` |
| 派工失败历史坑（含 4 件套、wiki 误派、provider fallback、jobs.json 卫生、后台通知延迟） | `references/dispatch-pitfalls-2026-06-14.md` |
| 派工载体选择细节 | `references/dispatch-carrier-decision.md` |
| dispatcher 用法 | `references/dispatcher-usage-2026-06-14.md` |
| 跨 profile 写文件 | `references/cross-profile-write-2026-06-14.md` |
| Cron 静默失败与一致性巡检 | `references/cron-silent-failure-2026-06-15.md`, `references/cron-consistency-checker.md` |
| no_agent runtime 治理（独立 venv + 11 wrapper + preflight + checker F） | `references/no_agent_runtime_governance-2026-06-15.md` |
| provider fallback | `references/google-gemini-provider.md` |
| profile config schema | `references/profile-config-schema-2026-06-14.md` |
| 历史完整展开归档 | `references/routing-brain-expanded-archive-2026-06-15.md` |
| jobs.json 提交卫生工具（文本级 patch 模板） | `scripts/safe_jobs_json_patch.py` |
