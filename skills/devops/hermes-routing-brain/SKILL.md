---
name: hermes-routing-brain
description: 大象派工决策的核心 skill——接收用户任务输入，输出精确的 dispatch brief（通道、角色、profile、载体、注意事项）。按 Hermes 多角色路由体系标准，涵盖语义分类、难度判定、通道选择、并行拆分、门禁闭环。
version: 1.0.0
author: 大象
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, routing, dispatch, multi-agent, profiles, decision]
    related_skills: [hermes-multi-role-system, kanban-orchestrator]
---

# Hermes Routing Brain — 大象派工决策 skill

> 轻量、快加载。大象收到任何需要派工的任务时，加载本 skill 做路由决策。

## 路由决策框架（四步判定）

### 第一步：语义分类（8 原类 + 8 扩展类）

| 语义大类 | 子类型 | 默认角色 | 通道 |
|---------|--------|---------|------|
| 问答/澄清 | 状态、进度、结果汇总、知识查询 | 大象 | — |
| 中低难度执行 | 单文件 <80 行 diff、≤3 文件、≤5 命令、简单配置值修改 | 青蛇 | 直派 |
| 高难度执行 | ≥4 文件、≥80 行 diff、跨模块、新模块首次实现 | 朱雀→青龙 | 方案 |
| Wiki 编译 | raw→compiled、索引、健康度、入库 | 玄武 | 直派 |
| 研究/方案 | 根因分析、技术调研、取舍分析、边界研究 | 朱雀 | 方案 |
| 审查/排查 | bug 排查、风险分析、回归检查 | 白虎 | 审查 |
| 高后果执行 | SQL/迁移/权限/删除/重启/对外发送/实盘 | 朱雀→青龙 | 高后果 |
| 代码审查 | review gate findings 后的修复或审查 | 白虎（审查）/ 相应角色（修复） | 审查/直派 |

**灰色地带映射：**
| 灰色任务类型 | 分类依据 | 默认角色 | 通道 |
|-------------|---------|---------|------|
| Code Review | 代码审查 | 白虎 | 审查 |
| 测试编写（中低难度，≤3 文件） | 中低难度执行 | 青蛇 | 直派 |
| 测试编写（跨模块/复杂） | 高难度执行 | 朱雀→青龙 | 方案 |
| 文档撰写（代码相关文档/README） | 中低难度执行 | 青蛇 | 直派 |
| 文档撰写（Wiki 入库/提炼） | Wiki 编译 | 玄武 | 直派 |
| 配置变更（单值/单文件） | 中低难度执行 | 青蛇 | 直派 |
| 配置变更（跨模块/多文件） | 高难度执行 | 朱雀→青龙 | 方案 |
| 简单脚本编写 | 中低难度执行 | 青蛇 | 直派 |

### 第二步：难度判定（量化评分）

| 维度 | 低（0 分） | 中（1 分） | 高（2 分） |
|------|-----------|-----------|-----------|
| 文件数 | ≤3 | 4-7 | ≥8 |
| diff 行数 | ≤80 | 81-350 | >350 |
| 跨模块 | 否 | 少量 | 多模块 |
| 风险等级 | 无 Red 项 | 非 Red 中等风险 | 命中 Red 项 |
| 交叉理解 | 单文件 | ≤3 文件 | ≥4 文件 |

**难度分级：**
- 总分 0-2 → **低/中低**（青蛇直派）
- 总分 3-5 → **高**（朱雀方案→青龙/青蛇/玄武）
- 总分 6-10 → **极高/高后果**（朱雀方案→青龙云端+确认）

### 第三步：通道选择

```
总分 0-2 且 无 Red 项     → 直派通道
总分 3-5 或 新模块/新类型  → 方案通道
总分 ≥6 或 命中 Red 项    → 高后果通道
```

### 第四步：派工载体选择

| 场景 | 载体 |
|------|------|
| 短同步（≤30s，无需跨 turn） | `delegate_task` |
| 多子任务并行（无数据依赖） | `delegate_task` batch |
| 长任务（>30s，跨 turn） | Kanban 或 `hermes --profile <p> chat -q ...` |
| 定时/可重试 | `cronjob` / `hermes cron` |
| 当前工具面无对应载体 | 输出 Brief + 无法派工原因 |

## 派工 Brief 模板（含自动收口）

派工 Brief 必须包含以下结构，并把 review gate 作为执行角色的**最后一步而非单独转派**：

```markdown
## 派工
- **执行角色**：[青蛇/青龙/玄武/白虎]
- **任务边界**：[允许做什么/禁止做什么]
- **验收方式**：[命令 + 期望结果]
- **完成后自动收口**：
  1. Fresh verification（最后一次改动后 `py_compile`/`pytest`/smoke）
  2. `scripts/review_gate.sh`（无需汇报，通过后自动 commit）
  3. 回传：diff 摘要 + commit hash（**精简单列，不展开**）

> ⚠️ review gate 是任务执行的**最后一步**，不是单独派工。派工 Brief 中必须包含收口指令，执行角色做完任务后直接走完 review gate + commit，无需等大象再派「现在去跑 review」。

> 📌 **汇报偏好（主公 2026-06-13 明确）**：执行角色完成 commit 后，**默认静默**，只在出错/阻塞/需决策时回报。**brief 中不要写"完成后请详细汇报 diff/log/commit hash 等"**——执行角色在 final response 里只需要给：commit SHA + 一句话完成状态。**不**展开 diff 摘要、log 尾巴、命令输出等。详细回传由大象按需 ask。

> 📌 **派工 brief 收口的 crystallize 触发**（主公 2026-06-13 关注，已收紧为强制规则）：
> - **默认强制**——每个派工/执行任务无论成功、失败、阻塞、取消，都必须 crystallize。
> - **commit 任务**：review pass 后、auto commit 前必须 crystallize；review_gate 集成后由脚本兜底。
> - **无 commit 任务**：final/blocked 前由执行角色执行 crystallize。
> - **聚合豁免**：高频 no-op cron 成功心跳可按日/周聚合；异常/失败/修复必须逐次 crystallize。
> - brief 收口段**追加第 4 步**：
>   ```
>   4. crystallize（如适用）：
>      - 命令：`python3 -m skills.rainevo.cli crystallize --task <task> --verdict <pass|fail> --conclusions "<a;b>" --domain <infra|finance|ai>`
>      - 或：`mcp_rainevo_put_page`（MCP 工具更顺手时）
>      - 触发：所有派工/执行任务收口；失败使用 verdict=fail
>      - 默认静默完成，不展开结晶内容（除非主公 ask）
>   ```

## 复合任务拆分规则

1. 大象收到复合任务 → 先拆成独立子任务（按文件/资源/职责维度拆分）
2. 每个子任务独立走路由决策框架
3. 互不依赖子任务标注可并行
4. 全部完成后由大象汇总

## 角色边界备忘录

| 角色 | 允许 | 禁止 |
|------|------|------|
| 青蛇 | ≤3 文件、≤80 行 diff、simple/simple-code/medium | SQL/迁移/权限/删除/对外发送/实盘/跨模块完整验证 |
| 青龙 | 高难度/跨模块/高后果执行、fresh verification、review gate、commit | 研究方案、问题审查 |
| 朱雀 | 方案设计、根因分析、技术取舍 | 写代码、审核、执行、cron、commit |
| 玄武 | Wiki 编译/索引/健康度/入库 | 复杂代码、实盘、研究、审查 |
| 白虎 | 审查 bug/风险/回归/脏改动/测试缺口；排查后**自行修复**走 review gate | 研究方案、默认二次门禁 |
| 大象 | 问答、分类、路由、汇总、结晶 | 执行业务、审查；但自己的变更（rules/AGENTS/SOUL/skills）允许走 review gate 后 auto commit |

## 红线速查表

- 【红】SQL/迁移/权限/删除/重启/对外发送/实盘 → **高后果通道**
- 【红】跨模块重构 + 多文件交叉理解 → **方案通道**（朱雀先出方案）
- 【红】大象自称"正在检查/执行/修复"（指向业务任务） → **串位违规**。例外：自身变更（rules/AGENTS/SOUL/skills）走 review gate + commit 不串位。
- 【黄】中低难度直派失败/越界 → **升级方案通道**
- 【黄】`delegate_task` 用于 >30s 任务 → **用 Kanban 替代**
- 【黄】青蛇任务含 SQL/迁移/权限 → **禁止，升级青龙**

### Dispatch 授权规则

**朱雀出方案后 → 直接派工，不再询问主公。**
主公在 2026-06-13 明确："朱雀出方案后直接派工落地，不再询问主公"——朱雀按难度 spawn 青蛇/青龙/玄武。
- 朱雀方案已明确执行角色 → 直接 dispatch Brief 给该角色
- 方案提到了多个角色 → 拆子任务并行派工
- 唯一需要确认的情况：方案本身有歧义、或涉及高后果未覆盖的边界

**研究任务（如"检查是否有替代方案"）→ 直接派朱雀，不先问主公。**
主公在 2026-06-13 指令：涉及技术调研/可行性分析/替代方案验证的任务，直接 dispatch 给朱雀（profile=zhuque），带上完整研究背景和约束条件，不问"要不要我查一下"。

## 常见陷阱

1. **高后果误判为直派** — 看到 SQL/迁移/权限不要因为"只改一行"就走直派通道；凡命中 Red 项一律走高后果通道
2. **复合任务不拆分** — 复合任务（如"改 bug 顺便重构"）必须拆为独立子任务再分别路由
3. **青龙做研究方案** — 高难度执行 ≠ 方案设计；需要研究/边界分析的任务先走朱雀方案
4. **朱雀写代码** — 朱雀只输出方案和边界，不修改代码文件
5. **delegate_task 用于长任务** — >30s 的任务用 delegate_task 会阻塞大象；改用 Kanban 或独立 profile 进程。**主公说"重派"= 上一轮载体选错了**，立刻换 `terminal(background=true) + notify_on_complete=true` 跑 `hermes --profile <p> chat -Q -q "<brief>"`，**不要再发一次 delegate_task**。主公的"重派"不是要"再发一次同载体"，是"换载体"。
6. **角色越界** — 遵循以上角色边界备忘录，特别是青蛇的禁止清单和白虎的非默认二次门禁
7. **交叉理解低估** — 涉及多文件逻辑关联的任务即使文件数≤3 也可能需要方案通道
8. **首次 dispatch 超时 = brief 太开放** — `delegate_task` 硬超时 600s，命中即未完成、零 diff 落盘（参考案例：cron-heal-watcher 派 2 任务首次双超时 0 改动，第二次聚焦 brief 后 6/30 次调用完成）。**重试时必须收紧 brief**：
   - (a) 预定位文件路径（不留给子 agent 自己 `find`）
   - (b) 给具体代码片段/期望改动（不留给子 agent 自己设计）
   - (c) 分阶段 + 工具调用上限（"Phase 1 ≤ 20 次调用"）
   - (d) 显式 non-goals（"不再调研，直接做"）
9. **DONE_BLOCKED 含预存脏改动 ≠ 本任务失败** — 子 agent 若回报"门禁 FAIL 来自预先脏改动，与本任务无关"并附本任务 diff 摘要，**不自动 commit**、不重跑门禁；按 `git add <本任务文件>` 单文件路径单独 commit，或主公决策"先清理脏改动 / 暂不 commit"。**判断标准**：子 agent 是否明确分离"本任务 diff"与"预存 diff"，是否给出本任务独立 commit msg 建议。
10. **生成产物在 .gitignore 中 → 修复不需 commit** — Wiki memory（`skills/rainevo/memory/MacClaw/`）、编译产物等按设计是 generated artifacts，已在 `.gitignore`。子 agent 修这类文件后报告"未 commit，nothing to commit 为预期"是正常 DONE，不算 BLOCKED。**派工 brief 收口指令须区分**：(i) 源码/cron 脚本修复 → 必须走 review gate + commit；(ii) generated artifact 修复 → 只跑编译/质量验证 + 门禁，不强求 commit。
11. **cron-heal-watcher 默认派白虎** — `cron-heal-watcher`（玄武 profile）发现 bug 时按其内置模板默认建议白虎介入。大象路由时应**按难度二次分流**：(a) 简单脚本/单点 bug（编码、配置值）→ 青蛇直派更高效；(b) 需根因分析/多文件交叉理解 → 白虎；(c) 不要全盘照搬 watcher 的"合并派工"建议。
12. **cron 修复派工默认 background terminal** — 修 cron job 错误（GBK decode、wiki compile 失败等）的派工，**默认载体就是 `terminal(background=true) + hermes --profile chat -Q`**，**不要**走 `delegate_task`。原因：(a) cron 修复必跑 manual verification（可能 1-10 分钟）；(b) brief 通常包含完整路径/根因/验证步骤，已经够长不适合单 turn；(c) 600s 父超时后子任务没有 child 输出回流到主会话，浪费 token。**Brief 文件模式**：把完整 brief 写到 `~/.hermes/cron/fix_briefs/<name>.md`，启动命令用 `HERMES_PROFILE=<p> hermes chat -Q -q "$(cat ~/.hermes/cron/fix_briefs/<name>.md)"`。完成后 `notify_on_complete=true` 自动回报。

13. **白虎 cron-heal-watcher 自愈：派白虎而非 Codex CLI**（主公 2026-06-13 明确）— `cron-heal-watcher`（玄武 profile）发现需修复 job 时，**派工目标必须是白虎 baihu 走 hermes `openai-codex` OAuth**，**不是** `codex exec` (Codex CLI)。原因：(a) 主公无 OpenAI key，`CODEX_API_KEY` 过期；(b) Codex CLI 走的 `codex` provider 是 API key 模式，跟朱雀/白虎用的 `openai-codex` OAuth 是两套机制——CLI 失败 ≠ OAuth 失败，混用会误判根因；(c) 派白虎 = 走 hermes 内置鉴权，不消耗用户付费 API。**派工命令**：`hermes --profile baihu --cli --yolo -z "<Brief>"`（后台 + notify_on_complete）。Codex CLI 可作降级路径（如果白虎 OAuth 也挂了），但默认是白虎。完整背景参见 `hermes-config-mgmt` 的 "Pitfall: `codex` ≠ `openai-codex`" 段。

14. **汇报偏好硬规则（主公 2026-06-13 反复明确）**：
   - **默认静默**：执行角色完成 commit / 大象完成非询问类动作后，**不主动汇报**。成功是默认值，不是事件。
   - **什么时候汇报**：①出错（修复失败、命令报错、commit 被拒）；②阻塞（缺信息、需决策、需人工确认）；③主公主动问起。
   - **汇报格式（当需要时）**：带序号的简表，每条一行 + ✅/⚠️/❌ 状态标识，**不展开解释**。"修一下"时停止解释直接行动。
   - **嵌到派工 Brief**：brief 的"完成后自动收口"段要明确"无回报 = 默认完成"，不要让执行角色以为"必须写一段 final response"。执行角色 commit 成功就结束。
   - **不汇报 ≠ 不留痕**：commit hash / diff / log 全部落地，**主公 ask 时立即可调**，不靠大象记忆。
   - **大象自己的变更**（改 config.yaml / rules/roles.md / jobs.json）也按此规则：默认静默完成。

15. **派工 Brief 用 base64 编码传递防 shell 转义**（2026-06-13 实测踩坑）— Brief 通常含反引号、`$`、heredoc 边界符、`"`、中文标点、Python 字符串边界，bash 解析经常炸（`syntax error near unexpected token` / unterminated string literal）。即便用 `<<'BRIEF_EOF' ... BRIEF_EOF` heredoc，仍可能因 brief 内的特殊字符（`!</cmd>`、JSON 大括号、嵌套引号）炸。**最稳的写法**：
   ```bash
   # 1. 写 brief 到 /tmp（用 write_file 工具，不走 bash）
   #    /tmp/brief_<profile>_<task>.md

   # 2. base64 编码后通过 Python 解码传给 hermes -z
   BRIEF_B64=$(base64 -i /tmp/brief_baihu.md)
   terminal(command="cd /Users/loyuruan && hermes --profile baihu --cli --yolo -z \"$(python3 -c \"import base64,sys; print(base64.b64decode('$BRIEF_B64').decode())\")\"",
            background=true, notify_on_complete=true, timeout=900)
   ```
   **三要点**：
   - Brief 用 `write_file` 写 `/tmp/*.md`，**不要**用 `cat <<'EOF'` 在 bash 里拼
   - 用 `base64 -i` 编码后通过 Python `base64.b64decode().decode()` 还原
   - 长任务（>30s）配 `background=true, notify_on_complete=true`，**不**用 `delegate_task`（600s 父超时 + 不回流）
   **和 hermes-config-mgmt 的 "Bash heredoc / inline Python patch 改 JSON/YAML 时的反引号陷阱" 同源**——核心是让 Python 解释器（不是 bash）解析敏感字符串。两种场景共用此模式：(a) 改 jobs.json / config.yaml → `/tmp/patch_xxx.py` + `python3 /tmp/patch_xxx.py`；(b) 派工 Brief → `/tmp/brief_xxx.md` + base64 解码。

## 验证清单

- [ ] 任务已按语义分类正确归类
- [ ] 难度判定已量化评分
- [ ] 通道选择符合评分结果
- [ ] 载体选择符合任务长度和场景
- [ ] 复合任务已拆分
- [ ] 无角色越界（白虎可自行修复 / 朱雀不执行）
- [ ] 无红线命中误判
- [ ] dispatch brief 包含：目标 profile、任务边界、允许/禁止动作、验收方式、回包格式
- [ ] 大象自身的变更（rules/AGENTS/SOUL/skills）：走 review gate → auto commit，不派工给执行角色
- [ ] **汇报偏好**：brief 中无"完成后详细汇报 diff/log"指令；白虎默认静默成功结果

## 引用资料

- `references/google-gemini-provider.md` — 诊断 google-gemini-cli 429/配额问题、Code Assist vs AI Studio 端点差异、tier 升级方法
- `references/dispatch-carrier-decision.md` — 派工载体决策树 + 时长预估 + cron 调查手册
- `references/hermes-agent-test-env-cleanup.md` — hermes-agent 测试 env 污染的 pytest fixture 模式（home 平台 env 必须先 delenv 后 setenv）
- `templates/fix_brief.md` — 修复任务 Brief 标准模板（错误原文 + 路径 + 根因 + 验证 + 单独 commit 约束）
