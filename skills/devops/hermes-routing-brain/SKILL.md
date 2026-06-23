---
name: hermes-routing-brain
description: 大象派工决策的轻量入口 skill。只保留语义分类、难度判定、通道选择、派工载体和 Brief 模板；历史事故与长案例按需读 references。
version: 1.18.0
author: 大象
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, routing, dispatch, multi-agent, profiles, decision]
    related_skills: [hermes-multi-role-system, kanban-orchestrator]
---
# Hermes Routing Brain

> 轻量入口。收到需要派工的任务时加载；默认不加载历史 pitfall 归档。

> **2026-06-21 角色合并（物理合并）**：原「青蛇 `qingshe`」已物理合并进「白虎 `baihu`」，`profiles/qingshe/` 目录已删除。白虎单一 `baihu` profile：主模型 Kimi K2.7 Code（云端 opencode-go），fallback 本地 qwen27b（本地兜底）。白虎同时承担审查与原青蛇的 L1 执行职责，不再切换 profile。`agentId` 统一为 `baihu`。本文中历史案例/Pitfall 仍保留「青蛇」字样作为档案，但**派工角色**一律理解为白虎；下文「派 青蛇」均指「派白虎做 L1 简单执行」。

## 派工 Brief 模板（2026-06-20 落地）

派工前必选对模板，按目标 profile 加载：

- **修复 brief**（派 青蛇/青龙/玄武 做 bug 修复 / cron 错误修复）→ `templates/fix_brief.md`
- **研究 brief**（派 朱雀 做根因研究 / 跨模块方案设计 / 技术取舍）→ `templates/zhuque_research_brief.md`（**2026-06-20 新增**）
- **9 字段结构化 brief**（执行类任务，scope 清晰、路径可枚举）→ `templates/brief.md` + `scripts/render_brief.py`（**2026-06-20 新增**）

派工命令固定模式（避免 auto-evolution skill Pitfall 6-19 反复踩）：

```bash
hermes --profile <profile> chat -q "$(cat /tmp/<brief_filename>.md)" --yolo
```

要点（违反任何一条都会复盘踩坑）：

- brief 写到 `/tmp/<brief>.md`，**不**用 heredoc 嵌 `$(...)`（auto-evolution skill 已记录：nested double-quote + `<<'EOF'` 触发 bash parse error）
- brief 内**不**含 `***` placeholder（markdown 渲染会把 `***` 当粗斜体开始，截断嵌入的 shell 命令）
- 用 `terminal(background=true) + notify_on_complete=true` 跑（auto-evolution skill 派工载体）
- trace_dir 已有 trace 时 brief 内**显式说明** trace 编号起点（避免覆盖 daily_cron trace_01/02）

---

## §Brief Guard：27B context compaction 防护（2026-06-20 落地）

> 2026-06-19 实战事故：manual_multi_round 7 项在 F2 被 "13 compacted messages" 中断（auto-evolution skill Pitfall AE + §Dispatch strategy 已记）。大象靠记忆判断"N≥5 不合并派工"不可靠——需要**派工前 doc-level 主动 check**。

**触发时机**：大象写好 / 读到 brief（自己的或朱雀方案转化的），**派工前**主动 grep brief 内容检测 N≥5。

**检测逻辑**（5 行伪代码）：

```bash
BRIEF_FILE=/tmp/<brief>.md
n_items=$(grep -cE '^[0-9]+\.\s' "$BRIEF_FILE")                         # numbered list 计数
n_kw=$(grep -ioE '([5-9]|[1-9][0-9]+)\s*(项|轮|round)' "$BRIEF_FILE" | grep -oE '[0-9]+' | head -1)
if [[ "$n_items" -ge 5 || "$n_kw" -ge 5 ]]; then echo "BLOCK: N>=5 → 拆成 N 个 manual_single 串行"; fi
```

**命中后大象动作**：

1. **拒绝直接派工**（不分流到任何角色）
2. **输出建议文案**：
   "Brief 检测到 N≥5 项/轮，27B 单 session context 会在 mid-run 被 compaction 中断（2026-06-19 实证：7 项在 F2 中断）。建议拆成 N 个 manual_single 串行：逐项写 brief → 逐项派工 → 逐项 review_gate+commit。"
3. **拆分模板**：每个 manual_single brief 引用前一项 commit 为基线，brief 写 `/tmp/qingshe_F{i}_brief.md`（i=1..N）
4. **串行派工序列**：write brief F1 → dispatch → notify_on_complete → review_gate+commit → write brief F2 → ...

**不命中的情况**（正常派工）：

- brief 只含 1-4 项 → 正常分流派工
- brief 明确写 "N≤3 rounds, each brief" → 正常 manual_multi_round 派工
- brief 是单一任务 → 正常派工

**Cross-ref**：auto-evolution SKILL.md §Run Modes → "Dispatch strategy" 有完整 N≥5 context compaction 实证 + dispatch hygiene 规则；`references/manual-single-preflight.md` + `references/dispatch-strategy.md` 含 brief guard + idempotency + 27B scope check 三件套。本段是大象侧的**前置 guard**（派工前主动 check），auto-evolution 段是执行侧的**经验规则**。

---

## §Brief Template：9 字段结构化 brief（2026-06-20 落地）

> 背景：大象每次派工手工拼 9 字段 brief（scope/risk_tier/allowed_files/forbidden_files/implementation/verification/source_gate/no_commit_reason/final_output），每次重复 ~500 字符浪费 context。O2 决策树跑通后，字段可由决策树步骤直接填充 → `render_brief.py` 渲染 → 派工。

**模板文件**：`templates/brief.md`（9 字段定义 + YAML 输入格式 + 字段填写要点 + 渲染/派工流程）
**渲染脚本**：`scripts/render_brief.py`（YAML → markdown brief）

**何时用 9 字段 brief vs 自由 brief**：

| 场景 | 模板 | 适用 |
|------|------|------|
| 执行类任务，scope 清晰、路径可枚举 | `templates/brief.md` + `render_brief.py` | 本次及未来同类派工 |
| cron/脚本 bug 修复 | `templates/fix_brief.md` | 侧重报错原文 + 根因 + 日志路径 |
| 朱雀根因研究/方案设计 | `templates/zhuque_research_brief.md` | 侧重证据 + 5 段必填输出 |

**渲染 + 派工流程**：

```bash
# 1. 大象填 9 字段 YAML
# 2. 渲染
python3 ~/.hermes/skills/devops/hermes-routing-brain/scripts/render_brief.py \
    --yaml /tmp/brief_input.yaml --output /tmp/<profile>_<target>_brief.md
# 3. 派工
hermes --profile <profile> chat -q "$(cat /tmp/<profile>_<target>_brief.md)" --yolo
```

**Pitfall**：brief 写到 `/tmp/`，不用 heredoc 嵌 `$(...)`（同 §Brief Guard 上方要点）。

---

## 规则分层原则（主公 2026-06-17 固化）

为避免规则在多处重复导致漂移，规则按以下分层落地：

- **详细规则只在 `hermes-routing-brain` skill 写**（含 §难度判定 / §朱雀介入门槛 / §载体选择 / §Brief 模板 / Pitfall 等）。
- **`AGENTS.md` 只写最关键红线 + 指针**：每条红线先写"该禁什么 / 为什么"，再写"细节见 skill §X"——**不**展开完整规则。
- **`memory` 只写指针**：写"详见 `hermes-routing-brain` skill §X" + 必要触发条件；**不**重复 skill 已有规则。
- **禁止 memory / AGENTS 重复 skill 已有规则**——重复会导致漂移（如本次：原 memory 写 4 行派工分级 → 与 skill 不一致 → 主公纠正"应以 skill 为准"）。
- **读路径（派工时）**：大象先 `skill_view` 读本 skill 真相源 → 按 §权威顺序裁决；AGENTS / memory 只作为"加载哪个 skill"的索引提示。
- **写路径（改 skill 时）**：改完本 skill 必**反向同步校验** AGENTS.md / memory 指针是否仍准确——漂移是隐患。改 AGENTS.md / memory 时同理反向校验本 skill。**禁止**只改一处不管其它两处。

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
3. 是否需要研究、方案、根因、技术取舍？→ 是则立即派朱雀（大象不做分析，即使是"快速评估"语气）
4. 是否是已知修复/已知改动？是则白虎不是主路径。
5. 同一执行角色是否同一任务连续失败 2 次？是则朱雀复盘重出方案，再交青龙执行。
6. 当前工具面是否有真实载体：`delegate_task`、Kanban、`hermes --profile <profile>`、`cronjob` / `hermes cron`？没有则只输出 Brief 和无法派工原因。
7. **Brief 是否含"修复 X / 改 X / apply patch / 配置改"等显式动词？** 是则**不**派白虎做审查，转青龙或白虎做 L1 执行。Provider 失败（青龙 429）也**不**构成派白虎审查的合法理由。
8. **改动路径边界是否写清楚**？brief 必须逐项写：
   - **允许改动路径**：本轮可以修改 / review / auto commit 的文件或目录 pathspec；尽量逐文件。
   - **禁止改动路径**：本轮明确不能碰的文件、目录、runtime/wiki/memory/report 路径。
   - **git 边界**：逐文件声明"走 git / 不走 git"与依据。
   - `cron/jobs.config.json` 配置走 git；`cron/jobs.runtime.json` 不走 git；legacy `cron/jobs.json` 若存在，只允许明确配置字段进入 git，禁止 `next_run_at / last_run_at / last_status / last_error / last_delivery_error / updated_at / paused_at / paused_reason / state` 等 runtime 字段。
   - `wiki_manager/SKILL.md` / `references/` / `scripts/` / `*.py` 等 skill 文件走 git；`MacClaw/` 数据与 `wiki_manager/prompts/` 不走 git。
9. **是否需要 A/B/C 选型**？是则先派朱雀给推荐方案 + 理由；朱雀方案回来后默认按 `rules/routing.md` 落地。只有方案歧义、元规则变更或与已 commit 规则冲突时再问主公。朱雀派工 brief 必须显式说"只给建议不执行"，朱雀不改文件、不 commit、不派执行。
10. **派工后必跑 fresh verification 2 件套**（Pitfall 41 主公 2026-06-16 精简：dispatcher `exit_code=0` ≠ 实际完成）：**(1) 角色汇报**（执行角色回传 commit hash + 主题 + 文件数 + tier + verdict，覆盖原 git log/show/status/读报告 4 项）+ **(2) path 抽查**（大象跑 `git show <sha> --name-only --format=` × N commits + 对账 brief 允许/禁止路径——**唯一不能砍的越界 commit 防御**）。详见下方 §"派工后 fresh verification 2 件套"。
11. **收口是否必跑 Rainevo crystallize**？按 `rules/gates.md` 第 102 行，**以下条件满足任一即必跑**（**不是"异步后处理无需 commit"**——是 commit 前的硬步骤，详见 Pitfall 53）：
    - 跨会话可复用经验 / 稳定修复模式 / 运行踩坑
    - 调度规则 / 权限/路径/provider 决策
    - 失败复盘 / 重要技术取舍 / 高后果操作边界
    - 规则/AGENTS/SOUL/skills 元规则变更
    - 本次任务包含新发现（pitfall / 模式 / 教训）
    - 命令：`python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict <pass|pass-with-note> --conclusions "<最多 5 条>" --domain <supremeformless|process|infra>`
    - domain 选择：交易/选股/回测 → `supremeformless`；流程/pitfall/方案 → `process`；基础设施/路径/cron → `infra`
    - verdict `pass-with-note` 用于失败/阻塞/未完全闭环任务（conclusions 写清失败阶段 + 证据 + 下一步）
    - **完整 fusion 管道**（Pitfall 54）：crystallize → `fusion_write.py auto_confirm`（claim→confirmed，**无 LLM 成本**）→ `fusion_write.py retry_pending`（confirmed→processed，可能调 LLM）。三步缺一不可，否则 pending 队列堆积 → recall 搜不到近期结论。
12. **派工前是否校验过目标 profile 的实际 config？memory 可能漂移**（Pitfall 56）：在派工 brief 写"派 <profile>"之前，**必 `cat ~/.hermes/profiles/<p>/config.yaml`** 校验 `model.default / model.provider / model.fallback_provider / agent.disabled_toolsets`。memory 可能在 model 迁移后过期（实战：6-11 玄武已切 `zai/glm-4.7`+`deepseek-v4-flash` 兜底，旧 memory 仍写"unicom-cloud 不可用→wiki 改派 qinglong" → 大象按过期 memory 错派 qinglong 跑 wiki 编译）。校验不通过 → 大象自己收口（如果非 LLM）或派朱雀出方案（如果需要决策）或改派其它 profile（如果有可用 profile）。**禁止凭过期 memory 派工**。
13. **派工前查收（"按建议落地"必跑 3 件套，2026-06-17 23:09 huben-forward-final 实战新增）** —— 主公回复"按 X 落地"/"按建议落地"/"按 A 执行"等回执指令时，**大象**先**审计"X 是否已落地"**（不假定未落地立即派工）。**"X 落地"是主公意图**（"X 是我想要的最终状态"），**X 是否已落地是事实**（"派工只是手段，X 落地才是目标"）—— 两者可能错位（X 已落地 / 部分落地 / 未落地）。不查就派 → 重复派工 + 浪费 subagent。
    - **必跑 3 件套（顺序固定）**：
      1. **jobs.json live state**（事实层）：`cronjob(action='list', job_id='<id>')` 或 `python3 -c "import json; d=json.load(open('cron/jobs.json')); print(d.get('<id>', {}))"` 看 `last_status / last_run_at / last_error`——确认 cron job 是否最近跑过、状态如何
      2. **git log + diff**（变更层）：`git -C ~/.hermes log --oneline -10 -- <target_file>` + `git -C ~/.hermes show <sha> -- <target_file>`——确认哪个 commit 改了什么、和主公的"X"差多少
      3. **核对具体点 vs diff**（意图层）：把主公"X"（如"派青龙改 cron wrapper 3 处加固"）逐条列出来 → 对照最新 commit diff 看每个点是否含 → 标记**已覆盖 / 部分覆盖 / 未覆盖**
    - **决策矩阵**（按核对结果分流）：
      | 核对结果 | 决策 | 大象动作 |
      |---|---|---|
      | **全部已覆盖** | 0 派工 | 状态行汇报主公：X 已在 commit <sha> 落地 + grep 验证 + 今晚 cron 自动验证 |
      | **部分覆盖** | **增量 delta**（推荐） | 派新 brief 写**delta 段**（不重写整个 brief），引用已有 commit 为基线，brief 模板按"基线 + 增量 N 项"组织 |
      | **全部未覆盖** | 全量派工 | 派新 brief 完整描述所有点 |
      | **意图不清** | 0 派工 + 报主公 | 给主公列"当前已落地 X / 主公要的 X / 差异"3 段，请主公澄清意图 |
    - **实战案例**（2026-06-17 23:09 huben-forward-final）：
      - **主公指令**："按建议落地"（上轮建议 = 3 个具体加固点：①mem_pressure level≥4 skip ②SIGKILL 捕获 forward.log tail + mem_pressure ③line 19 `>` 改 `tee -a`）
      - **大象 3 件套执行**：
        1. `cronjob list` 查 `huben-forward-final` live state：last_status=error / last_run_at=2026-06-17T23:09:24 / next_run_at=2026-06-18T23:00
        2. `git log --oneline -5 -- scripts/cron/no_agent/huben-forward-final.sh` → 最新 `79c7a78f` (00:20:47) fix(self-heal)
        3. `git show 79c7a78f` 看 diff = 51+ / 23- → 看具体段（mem_pressure level≥3 cap LIMIT=80 / A1 SIGKILL retry / gtimeout 124→0）
        4. **核对 3 个点 vs 79c7a78f**：
           - ① mem_pressure level≥4 skip → 79c7a78f 用 level≥3 + cap LIMIT=80（**阈值不对 + 不 skip**）→ **未覆盖**
           - ② SIGKILL 捕获 forward.log tail + mem_pressure → 79c7a78f 只 sleep+重跑（**无诊断捕获**）→ **未覆盖**
           - ③ line 19 `>` 改 `tee -a` → 79c7a78f 未动 line 19（**完全没动**）→ **未覆盖**
      - **决策**：3/3 未覆盖 → **派增量 delta**（不重写整个 brief 模板）
      - **Brief 组织**（"基线 + 增量 N 项"模式）：
        ```markdown
        # Brief — huben-forward-final wrapper 3-point hardening (79c7a78f delta)
        ## 任务对象
        - 文件：`/Users/loyuran/.hermes/scripts/cron/no_agent/huben-forward-final.sh`（仅此 1 个）
        - **基线**：commit `79c7a78f` (00:20:47 已落)
        ## 3 个 delta（按上轮 🅐 朱雀建议）
        ### ① mem_pressure level≥4 → 直接 skip + exit 0 静默
        - 现状（79c7a78f line 28-34）：`if [ "$_mem_lvl" -ge 3 ]` → `export FORWARD_ZSXQ_LIMIT=80`
        - 目标：把"软降级"换成"硬跳过"——`if [ "$_mem_lvl" -ge 4 ]` → exit 0
        - 预期 diff（伪代码）
        ### ② SIGKILL 时把 forward.log tail 5 行 + mem_pressure 写进 run_log
        - 现状（79c7a78f line 75-80）：SIGKILL 时只 echo "exit $rc (SIGKILL), retrying once in 30s"
        - 目标：在重试前先落诊断信息
        - 预期 diff（伪代码）
        ### ③ line 19 `>` 改 `tee -a` 保留 starting 行
        - 现状（line 19）：`echo "..." > "$run_log"`
        - **目标**：starting 行不能丢
        - **修法 A/B 由 fresh verification 决定**（不预设）—— 青龙先模拟 gtimeout + 看 run_log 实际行为
        - **如果根因不是 `>`**：改 A 即可（保持 `>` 不动，因为 `>>` 救不了 SIGKILL）
        ```
      - **派工载体**：`hermes --profile qinglong chat -q "$(cat /tmp/brief.md)" --yolo --cli -Q`（按 memory 模板）
    - **关键纪律**：
      - **"按 X 落地"≠"立即派工"**——X 是否已落地是事实问题；先查再派
      - **3 件套查证时间 ≤ 30 秒**（cronjob list + git log + git show + sed/grep 核对）—— 比派工后再补修节省 5-10 分钟
      - **增量 delta brief 不重写基线 brief**——只列 delta，引用已有 commit 为基线（避免 subagent 看到冗长基线描述后误以为要重做）
      - **核对结果**必须是**事实**（grep / git show 实证），**不是大象主观判断**（"我看 commit 好像覆盖了"）
      - **意图层核对**用"主公的 X"逐条列 + 对照 diff——避免大象凭印象"应该覆盖了"
    - **反例信号**（命中其一就要警觉 + 立即跑 3 件套）：
      - 主公"按 X 落地"回执后大象**立即派工**（不查证）→ 重复派工 + 浪费 subagent
      - 派工 brief 重写完整任务（不引用基线）→ subagent 误以为要从 0 开始
      - 大象在收口汇报写"已派工"但实际已有 commit 覆盖 → 主公困惑"为什么重复派"
      - 主公"按建议落地"但建议已经在上轮 commit 落地 → 大象**应**先告知"已落地"再问"是否需进一步加固"
    - **与已有 Pitfall 的对比**：
      - Pitfall 41 = "派工后 2 件套 fresh verification"（**派工后**必跑）
      - Pitfall 56 = "派工前必校验 profile config"（**派工前** profile 校验）
      - **本 Pitfall 13 = "派工前查收：3 件套确认 X 是否已落地"**（**派工前** 任务状态校验）—— 三个 Pitfall 覆盖派工前/后的不同切面（任务状态 / profile config / 派工后验证）
    - **大象 pitfall 编号修正说明**：原 SKILL.md pitfall 编号 1-66 已用；本 Pitfall 13 复用编号（与原 §13 memory drift 合并到 12，本编号 13 顺序追加到末尾）。如未来有冲突重排，统一挪到末尾追加。

## Session restart recovery（主公"刚才重启打断的任务重新派"实战流程，2026-06-18）

当主公触发 session restart / "刚才 X 重新派" / "重启后继续 X" 时，大象**不直接派工**——先按 5 步恢复 in-flight 状态，再给主公选项 + 推荐，最后才派：

1. **看 in-flight 信号**（确认是否真断）：
   - `todo` —— 重启后通常清空（可作为"已断"信号）
   - `process list` —— 重启后后台进程清空
   - `ls /tmp/*brief* /tmp/*q* 2>/dev/null` —— brief 文件可能残留
   - `git log --oneline -5` —— 看最近 commit 时间戳（已落地任务 vs 未派工）
2. **session_search 找 in-flight 上下文**：搜最近 session 的"等主公点头"/"3 选 1"/"未决派工"/"选 A/B/C"等关键词，定位未决任务
3. **给主公状态行 + 关键 + 朱雀建议**（不直接派）：
   - 状态行：`重启打断未决 N 派工 · <任务名 1> + <任务名 2> · git 状态干净可派`
   - 关键：每任务 1 行（commit hash / 进展 / 当前状态 / 是否已落地）
   - 朱雀建议：默认按 memory 派工规则给一个推荐（**X 建议 = X 执行**——贴执行角色，不是朱雀；按 Pitfall 66）
   - 选项：A / B / C ≤3 个
4. **主公点头后**才派工（不直接派）
5. **派工后大象 2 件套验收**（按 Pitfall 41）—— 不重跑 review_gate

**反例信号**（命中其一就是踩坑）：

- 重启后立即派工（不查 in-flight）→ 可能重复派工 / 浪费 subagent
- session_search 搜不到 in-flight → 用 git log + /tmp 文件查（兜底）
- 朱雀建议"贴错角色"——大象本能用"朱雀建议"标签（主公 2026-06-17 两次纠正过），**必须贴执行角色**
- 主公"重新派"指令 → 大象直接派，不先报告状态——失去"主公选项 + 推荐"的关键 gate

**实战**（2026-06-18 本会话）：重启打断 I-002 22:20 wrapper 补修 + I-003 派青龙 dispatcher 改造 2 派工；session_search 找到 3 个相关 session（20260618_081632 / 20260618_080935 / 20260618_075522），识别 2 未决任务；主公"选 B"后写合并 brief 派青龙后台执行。完整重启后流程见 `references/session-restart-recovery-2026-06-18.md`（待沉淀）。

## 角色速判

| 任务语义 | 角色 | 通道 |
|---|---|---|
| 问答、澄清、分类、汇总 | 大象 `main` | 直接答 |
| L1 简单难度 repo-contained 执行 | 白虎 `baihu` | 直派 |
| L2 中等执行 | 青龙 `qinglong` | 直派执行 |
| L3 困难执行（青龙调用 zcode/高级模型 CLI） | 青龙 `qinglong` | 执行 |
| L4 特难研究/方案/根因/技术取舍/2 次失败复盘 | 朱雀 `zhuque` | 方案 |
| Wiki 提炼、编译、索引、健康度、入库 | 玄武 `xuanwu` | 直派 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 |
| 定时任务创建、修改、查询、运行记录 | 按 `rules/routing.md` | cron |

白虎只接审查/排查/疑难验证与 L1 简单执行。审查中发现问题可以顺手修复并走 review gate；大象已知 bug、已知配置改、已知 patch 不派白虎审查，按难度派白虎（L1 执行）/青龙。

朱雀只输出研究、方案、风险边界、验证设计和推荐执行角色；不改文件、不跑脚本、不提交、不做外部副作用。朱雀方案默认作为执行依据，除非方案歧义、涉及大象元规则变更，或与已 commit 规则冲突。

**主公选 A 后（2026-06-15 永久）**：朱雀任何方案（含高后果）都直接落地，**不再主公拍板**。唯一例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突时仍 ask 主公。详见 `references/zhuque-plan-direct-landing-2026-06-15.md`。

## 数据复用型追问分流（已有数据 → 大象直接答，2026-06-19 止损 sweep 实战）

主公追问已有 sweep / 分析报告（如 "X% vs Y% 对比"、"精细到 0.1%"、"短中长分别"、"严格最优 vs 实用最优"）时，**已有数据 → 大象直接答**，**不派执行角色重跑**（避免 30+ min 浪费）。

### 决策表

| 追问类型 | 数据是否已有 | 动作 | 耗时 |
|---|---|---|---|
| 已有 stop_pct / 维度内对比/分组（如 5%/6%/7%） | ✅ csv/json 全量 | **大象直接读 + filter + groupby** | <1 min |
| 新精细网格（0.1% 步长、5.5-7.5% 11 点等） | ❌ 未跑 | 派青蛇（L2）扩展 grid 重跑，**只跑相关 bucket** 提速 | 5-15 min |
| 替代算法（ATR/trailing 等） | ❌ 需新实现 | 派朱雀出方案 + 青龙执行（L4） | 30+ min |
| 跨报告对比（如 sweep vs MA stop） | 看 csv 是否同口径 | 大象直接读两份 csv 对齐过滤 | <1 min |

### Pitfall — 已有数据不重跑

`backtest/reports/<sweep>_<date>_trades.csv` 等通常含 stop_pct × lot × bucket 全量（如 11 stop_pct × 1914 lot = 21054 行），足以覆盖绝大多数对比/分组问题。

**避免**：派朱雀 + 青龙重新跑 sweep 浪费 30+ min（朱雀方案 + 青龙跑 + review_gate + commit）。
**做**：pandas 读 csv → filter bucket → groupby stop_pct → agg 指标，**大象直接答**。

### 复用脚本骨架

```python
import pandas as pd
df = pd.read_csv("<sweep>_<date>_trades.csv")
m = (df["stop_mode"]=="fixed") & (df["trigger_mode"]=="close_next_open") & (df["slippage_rate"]==0.0005)
df = df[m]
# 按需 filter holding_bucket / vol_bucket / year / ts_code
# groupby stop_pct, agg {total_pnl=net_pnl.sum(), win_rate=(net_pnl>0).mean(),
#                         stop_hit=(exit_reason=='stop_loss').mean(), max_dd, sharpe}
```

### 报告三层结论（避免主公拿单点当真）

sweep 报告"最优点"是单点，但实战应区分：

- **严格最优**：网格内 PnL/夏普/胜率三冠（可能非整数，如 7.4%）
- **实用最优**：整数 stop_pct + 落在高原创内（CV<1% 平坦区，如 7.0%）
- **分水岭**：某指标突变点（中线盈亏分水岭 6.3% / 短线 PnL 峰）

**主公通常要"实用最优 + 分水岭信息"**，**不要机械取严格最优**——报告里要明确三层，避免主公拿非整数当答案。

### 二次追问的派工边界（实测范式）

| 主公问 | 动作 | 耗时 |
|---|---|---|
| "5%/6%/7% 各自效果" | 大象直答（filter+groupby） | <1 min |
| "X% 精细到 0.1%" / "6.2% 怎么样" | 派青蛇跑细网格（只跑相关 bucket） | 5-15 min |
| "X% 是最优吗" | 大象直答 26 点表（已在 sweep 报告） | <1 min |
| "ATR vs fixed" | L4：朱雀方案 + 青龙执行 | 30+ min |
| "扩展到 20+ stop_pct" | 派青蛇扩展 grid（保留已有，只跑新增） | 10-20 min |

### 反例信号（命中其一就要警觉 + 立即复用 csv）

- 大象准备派朱雀/青龙重跑已有 sweep（30+ min 浪费）
- 主公问 "X vs Y" 但 sweep 报告里已有 X 和 Y 数据
- 大象没看 `_trades.csv` / `_report.json` 就开始派工
- 报告给单点最优但没说明高原创/分水岭
- 大象用"朱雀建议"代笔（按 Pitfall 66，**主公问"X 最优吗"答案必须大象直答，不挂朱雀标签**——除非主公明示）

### 实战背景

2026-06-19 止损 sweep：主公连续 3 次追问（"5%/6%/7% 各自效果" → "6.2% 精细度" → "6.3% 最优吗"）。前两次大象直答 trades.csv + 派青蛇跑细网格，第三次大象直接答"严格按 26 点 sweep 7.4% 是 PnL/夏普/胜率三冠，6.3% 是分水岭"。3 次追问 < 5 min 完成，无重跑浪费。

## 难度判定（四级，主公 2026-06-16）

| 维度 | L1 简单 0 | L2 中等 1 | L3 困难 2 | L4 特难 3 |
|---|---|---|---|---|
| 文件数 | <=3 | 4-7 | 8-15 | >15 |
| diff 行数 | <=80 | 81-350 | 351-800 | >800 |
| 跨模块 | 否 | 单模块 | 2-3 模块 | 多模块 / 跨 profile |
| 风险 | 无 Red 项 | 中等风险 | 命中 Red 项（可逆） | 高后果 / 不可逆 / 2 次失败 |
| 验证 | 单命令 | 多命令 | 完整验证 + 高级模型复核 | 朱雀方案 + 人工 review |

分流：

- **L1 简单**：白虎（`qingshe` profile，本地兜底）直派；Wiki 类派玄武。
- **L2 中等**：青龙直派执行，**不派朱雀、不调 zcode**（青龙默认模型即可）。
- **L3 困难**：青龙直派执行，**必须调用高级模型/CLI 做主力推理**（如 zcode/GLM-5.2 等）；按 `rules/routing.md` 高后果通道和 `rules/gates.md` 收口。**不派朱雀**——除非命中 L4 触发条件。
- **L4 特难**：先派朱雀出方案（朱雀不改文件、不 commit、不派执行），朱雀方案默认按 `rules/routing.md` 直接落地（主公 2026-06-15 选 A，例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突）；落地由青龙执行，按 `rules/gates.md` 收口。

### 朱雀介入门槛（主公 2026-06-15 + 2026-06-16 四级路由）

**朱雀只接 L4 特难任务**。L3 及以下直派青龙/白虎（L1 简单执行），不先派朱雀：

L1 / L2 / L3 直派清单（不派朱雀）：

| 任务 | 难度 | 执行链 | 理由 |
|------|------|--------|------|
| 单文件中低难度功能改动（~40行） | L1/L2 | 白虎(L1)/青龙直派 | 非特难 |
| 已知根因的修复补丁 | L1/L2 | 白虎(L1)/青龙直派 | 无需方案研究 |
| 测试适配/修复 | L1/L2 | 白虎(L1)/青龙直派 | 无需方案研究 |
| 配置微调、cron 参数调整 | L1 | 白虎(L1)/青龙直派 | 低后果 |
| 主公明确说"直接做"的任务 | 按难度 | 直派 | 主公已决策 |
| 多模块重构、跨 profile、351-800 行 diff | L3 | 青龙 + zcode/高级 CLI | 需 zcode 深度推理 |
| 困难执行但根因/技术取舍已明确 | L3 | 青龙 + zcode/高级 CLI | 已知但需高级模型协助 |

L4 朱雀场景（仅特难）：

| 任务 | 执行链 |
|------|--------|
| 方案不清楚、技术取舍有分歧 | 朱雀方案 → 青龙执行 |
| 同一任务连续失败 2 次 | 朱雀复盘 → 重出方案 → 青龙执行 |
| 元规则冲突、角色边界不清 | 朱雀厘清 → 大象决策 |
| 高后果操作的前提研究（实盘 / 对外发送 / 权限 / 不可逆） | 朱雀出方案 → 青龙执行 |
| >800 行 diff 或 >15 文件 | 朱雀方案 → 青龙执行 |
| 跨 profile 改动 | 朱雀方案 → 青龙执行 |

### §L4 Decision Tree（朱雀派工决策树，2026-06-20 显式化）

> 背景：L4 触发条件此前散落在本 skill §朱雀介入门槛 / §难度判定、auto-evolution skill、hermes-cron-ops skill 多处；大象每次派工要 grep 多个 skill 判语义（费 context）。本段把 4 个 L4 触发条件收敛为单一决策树——派工时只读本段即可完成 L4 判定。详细边界仍以上方 §难度判定四级表 + §朱雀介入门槛两表为准；本段不重复规则，只做收敛决策流。

**决策流（4 问串行，任一 yes → L4 朱雀；全否 → L1-L3 直派）**：

```
任务进来 → 先按 §难度判定定 L1-L4 级别
            ↓
Q1: 跨 2+ 模块 / 跨 profile？
     ├─ yes → L4 朱雀（方案 → 青龙执行）
     └─ no  ↓
Q2: 根因未明？（已有 pitfall / 报错 / 失败现象，但具体根因未确定）
     ├─ yes → L4 朱雀（根因研究 → 出方案 → 青龙执行）
     └─ no  ↓
Q3: 跨技术取舍？（多个 LLM 选型 / 多方案 A/B/C 对比 / 取舍有分歧）
     ├─ yes → L4 朱雀（方案对比 + 推荐 → 青龙执行）
     └─ no  ↓
Q4: 主公明示"派朱雀研究 / 出方案 / 评估 A/B/C"？
     ├─ yes → L4 朱雀（主公点将，不判难度）
     └─ no  → L1-L3 白虎(L1)/青龙直派（按 §难度判定 + §朱雀介入门槛细化）
```

**4 触发条件明细**（对应上方 §朱雀介入门槛 L4 朱雀场景表）：

| Q | 触发条件 | 判定要点（命中即 L4） | 不触发（→ 下一问 / else） |
|---|---|---|---|
| Q1 | cross-module（跨模块） | 改动跨 profile；或多模块（>3 模块）需跨切面协调方案；或 >15 文件 / >800 行 diff | 单模块 / 2-3 模块同 profile 且 scope 清晰 = L3 青龙+zcode |
| Q2 | root-cause（根因未明） | 已有失败现象 / pitfall 但**具体根因未定位**；或同一任务连续失败 2 次（红线 5） | 已知根因的修复补丁 = L1/L2 白虎(L1)/青龙直派 |
| Q3 | 跨技术取舍 | 多 LLM 选型 / 多方案对比 / 方案不清楚取舍有分歧 | 根因+取舍已明确 = L3 青龙+zcode |
| Q4 | 主公明示 | 主公直接说"派朱雀研究 / 出方案 / 评估" | 主公说"直接做" = 按难度直派 |

> 边界澄清：Q1 "跨 2+ 模块" 指超出 L3 单执行单元的多模块/跨 profile 范围；精确阈值见上方 §难度判定四级表（2-3 模块同 profile = L3，多模块/跨 profile = L4）。Q1-Q3 是**能力触发**（需朱雀研究能力），Q4 是**指令触发**（主公点将）。

**典型 case（5 例，覆盖 4 触发 + 1 反例）**：

| # | 任务 | 命中 | 判定 | 依据 |
|---|---|---|---|---|
| 1 | huben-forward-final SIGKILL 反复失败：现象已知（SIGKILL）但根因未定位（jetsam？CDP？进程？） | Q2 | L4 朱雀（根因研究 → 方案 → 青龙执行） | 2026-06-16 实战 |
| 2 | gbrain embedding 选 local llama-server vs Zhipu cloud，需方案对比 + 主公偏好约束 | Q3 | L4 朱雀（方案对比 + 推荐） | 2026-06-18 实战；brief 漏传"偏好本地"约束 → 主公纠正 |
| 3 | 同时迁 qinglong/zhuque/xuanwu 三 profile 的 provider 配置（跨 profile + 多模块） | Q1 | L4 朱雀（跨 profile 方案 → 分 profile 派青龙执行） | 红线 3-4；§朱雀介入门槛 |
| 4 | 主公："这个 cron 反复失败，派朱雀研究下根因和彻底修法" | Q4 | L4 朱雀（主公明示，不判难度） | 主公点将优先于难度判定 |
| 5 | **本次 E3**：把 L4 派工决策树显式化到本 skill（单文件 docs，risk_tier=low） | 全否 | L2 青龙直派（else 分支） | 单 skill 文件、根因明确、无技术取舍、主公未明示派朱雀 |

**Case 5 走决策树自检**（本次 E3 任务本身）：

- Q1 跨模块？否——只改 1 个 skill 文件
- Q2 根因未明？否——根因已明确（散落文本需收敛为决策树）
- Q3 技术取舍？否——实现方案唯一（加 markdown 段 + case 表）
- Q4 主公明示派朱雀？否——O2 执行任务直派
- → else：L1-L3，按难度 = L2 青龙直派（不派朱雀，省 1 轮研究）

**反例信号**（命中其一 = 决策树误用，回看 §朱雀介入门槛）：

- L3 困难执行（2-3 模块同 profile、根因/取舍已明确）被误派朱雀 → 浪费研究轮；应青龙+zcode 直派
- 已知根因的修复补丁派朱雀"确认根因" → 朱雀只接根因**未明**的
- 主公说"直接做"的任务派朱雀出方案 → 主公已决策，不研究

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
- 角色：<青龙/朱雀/玄武/白虎>（白虎按任务类型选 profile：审查=`baihu`，L1 执行=`qingshe`）
- 通道：<直派/方案/执行/审查/cron>
- 载体：<delegate_task/Kanban/hermes --profile/cronjob/无法派工>

### 用户约束（朱雀派工必填）
> 派朱雀时，**必须**从 memory / user profile / rules 收集主公已知偏好作为硬约束传给方案。
> 朱雀方案以技术最优为默认推荐，但主公偏好约束**优先级高于**技术最优（如"偏好本地 > 零代码修改"）。

- **已知主公偏好**：
  - `<偏好 A>`（如"优先使用本地/已有订阅，不另付费"）
  - `<偏好 B>`（如"不改源码优先于配置变更"）
  - 来源：memory / user profile / 历史指令
- **约束优先级**（如适用）：
  - `<约束 1>` > `<约束 2>` > `<约束 3>`——按主公历史纠正排列
- **本 brief 已包含的约束**：
  - `<列 1-3 条>`：本条约束在本 brief 中如何体现（如"brief 已写 '主公偏好本地' → 本地方案 ≥ 云端方案"）
- **未传递的约束风险**：
  - 如果本段未填 → 朱雀可能按"纯技术最优"推荐，与主公偏好冲突 → 主公纠正 → 重派

**反例**（2026-06-18 gbrain embedding 切回本地实战）：
- 朱雀约束方案推荐 Zhipu cloud（零代码修改）> 本地 llama-server（改源码）
- 主公纠正"要用本地 embedding，怎么改云端了"
- 根因：brief 未列出"主公偏好本地 > 零代码修改"作为硬约束
- 应填：`本地 > 云端（主公历史指令）`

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
- **wiki/git 范围**（如涉及 `wiki_manager/` / `MacClaw/` / `.gitignore` / commit 消息）：**逐文件**声明"走 git / 不走 git" + 依据（`macwiki` 数据 + `wiki_manager/prompts/` 不走 git；其它 `wiki_manager/` 子目录都走 git）。禁止用"wiki 范畴"等模糊措辞。`cron/jobs.config.json` 走 git；`cron/jobs.runtime.json` 不走 git；legacy `cron/jobs.json` 配置字段可走 git，禁止提交 `next_run_at / last_run_at / last_status / last_error / last_delivery_error / updated_at / paused_at / paused_reason / state` 等 runtime 字段。
- **commit 段硬约束**（如要 commit）：**(1) 每改动独立 commit**（brief 写明 `commit 1: <msg> | commit 2: <msg>`）+ **(2) 指定 commit message 字符串**（照抄 brief，不允许 `chore:` 缩写）+ **(3) `CODEX_REVIEW_PATHS` 必须逐路径列出本 commit 允许 review 的文件**（逗号分隔，如 `path1,path2`）+ **(4) `CODEX_REVIEW_AUTO_COMMIT_PATHS` 必须逐路径列出本 commit 允许 auto commit 的文件**，默认应与 `CODEX_REVIEW_PATHS` 完全一致 + **(5) `CODEX_REVIEW_AUTO_COMMIT=1`**（默认已开启）+ **(6) `CODEX_REVIEW_AUTO_COMMIT_MESSAGE`** 设置 commit message（不设则 fallback 到默认可选）+ **(7) 禁止 `git add -A` / `--all` / `.` / 未解释的大范围 pathspec** + **(8) 大象派工后必跑 2 件套**（角色汇报 + path 抽查，见下方 §"派工后 fresh verification 2 件套"）。参考 `references/dispatch-pitfalls-2026-06-14.md`Pitfall 11 与 `references/dispatch-carrier-decision.md` 6-15 brief commit 段硬约束。
### 验收
- Fresh verification：<命令或证据>
- Review gate：执行角色按 `rules/gates.md` 跑 `scripts/review_gate.sh`
- **结晶（满足 gates.md 第 102 行任一条件即必跑，详见 Pitfall 53；本任务满足哪些条件须在 brief 显式列出）**：
  - 命令：`python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict <pass|pass-with-note> --conclusions "<最多 5 条>" --domain <supremeformless|process|infra>`
  - domain：交易/选股/回测 → `supremeformless`；流程/pitfall/方案 → `process`；基础设施/路径/cron → `infra`
  - 后续：crystallize 后执行角色跑 `fusion_write.py auto_confirm` + `retry_pending`（Pitfall 54，否则 pending 堆积 → recall 搜不到）
  - brief 中必须显式写"本任务满足 crystallize 触发条件：<列 1-3 条>"，让执行角色和大象都不会漏
- commit：按 `rules/gates.md` 收口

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

## 主公偏好的数据分析/技术预判汇报格式（2026-06-17 反馈）

> 主公 2026-06-17 反馈："用更清晰的格式"——针对技术预判、个股分析、量化分析等"输出方向判断 + 概率"的任务。区别于上方 2026-06-15 优化的通用 status board 格式（那版是任务状态/派工汇报用）。

**范式**：

1. **状态行（1 行）**：10 字内，例：`状态：v2 升级完成 ✅ | 1d 准确率 +5%`
2. **标的分段**：
   - 标的/对象名（A 股代码 + 名称）
   - 关键周期 1-3 个（明天 / 5 天 / 10 天），各 1 行：`**周期**：涨 X% / 横盘 X% / 跌 X%`
   - **方向判断**（1 句话）：1 行总结（例："短线横盘，中线偏弱"）
3. **升级效果 / 关键对比**（如适用）：1-3 行（例：`002600 1d: 53% → 58% (+5%)`）
4. **质量提示**（1-2 行）：vague 即可（"准确率从 48% 提升到 58%，长线仍弱于动量基线"）
5. **选项（≤3 个）**：A/B/C 简洁选项，不展开理由

**不强调的细节**（减少冗余；除非主公明确要或边界声明必出）：

- 置信区间（[2.6%, 2.9%]）—— 边界声明除外
- 相似度均值（0.587）
- 回测细节（5 基线对比表）
- Top 5 相似案例
- 技术参数（window=20、temperature=0.10 等）—— SKILL.md 里查

**实战对比**（2026-06-17 technical_forecast v1 → v2 汇报）：

- **v1 汇报**（主公批评"不够清晰"）：1 个标的概率分布表 + 1 个回测结果表 + 1 个基线对比表 + 4 个选项 + 大量置信区间
- **v2 汇报**（主公接受）：状态行 + 标的分段（明天/5天/10天 + 方向判断）+ 升级效果 1 行 + 质量提示 1 行 + 选项 3 个

**反例信号**（命中其中任一就要警觉 + 改用新格式）：

- 汇报里有 > 2 个表格
- 表格里包含置信区间 / 标准差 / 分位数 / 相似度均值等次要指标
- 选项 > 3 个
- 标的分段有 "Top 5 相似案例" / "回测对比表" / "技术参数详解" 等细节
- 状态行 > 1 行 / 含技术术语 / 无结论

**适用范围**：

- 技术预判/技术分析报告（technical_forecast 之类）
- 个股分析（stock_report 之类）
- 量化回测报告
- 任何"输出方向判断 + 概率/评分"的数据分析任务

**不适用范围**（继续用通用 status board）：

- 派工状态汇报（"派 qinglong 跑 X"）
- cron 失败通知（"⚠️ X 失败 → 已派 Y 排查"）
- 元规则变更汇报（"patch hermes-routing-brain 完成"）

## 派工后 fresh verification 2 件套（主公 2026-06-16 精简 + Pitfall 41 起源）

> 朱雀方案默认作为执行依据落地（主公 2026-06-15 选 A）+ dispatcher `exit_code=0` ≠ 实际完成（pitfall）。**大象派工后必跑 2 件套 fresh verification**（2026-06-16 精简，主公"看角色汇报就行"——原 4 件套 a/b/c/d 项由执行角色回传覆盖，只保留 path 抽查）：

**件套 1：角色汇报**（执行角色回传，0 秒）
- commit hash + 主题 + 文件数 + tier（low/medium/high）+ verdict（PASS/FAIL/WARN）
- 覆盖原 4 件套的 a/b/c/d 项：commit 列表 + 实际改了什么 + 工作区状态 + 报告内容

**件套 2：path 抽查**（大象跑，~10 秒，**唯一不能砍**）
- 对每个新 commit 跑 `git show <sha> --name-only --format=`
- 对照 brief 的"允许改动路径 / 禁止改动路径"列 `actual_changed_files` / `outside_allowed` / `hit_forbidden`
- 任一 commit 差集/交集非空 → 标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`，按 `rules/roles.md` 越界后果处理
- **防 Pitfall 41 越界 commit**（2026-06-15 真实事故：7 commit 漏 1 个 brief 范围外 `201fe10`，如不抽查就漏）

**反向反例**（2026-06-15 jobs.json 拆分青龙 B 任务）：dispatcher `exit_code=0` + 一行 takeaway "验证 git diff 不再出现 runtime 噪声"——大象 path 抽查发现 7 commit（6 在 brief 内 + 1 个 brief 范围外 `201fe10` 顺手改 `auto_evolution_dispatcher.sh` 边界），需 flag 主公按"必先派朱雀给建议"流程决策。详见 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 12。

**已知捕获的越界模式**（Pitfall 41 延伸）：

- **Pitfall 42（2026-06-15 wiki 任务误派青龙）**：daily-info 中午 12:25 编译失败后，大象建议"派青龙补跑中午窗口"。主公纠正："这个属于wiki不是应该玄武补跑并按模板编译吗"。**任务语义是 Wiki 编译 → 直派玄武**，"立刻修复并补跑"是动作，**不**构成改派理由。下次大象需先判语义（AGENTS.md 玄武行），再判动作（立刻/补跑），不颠倒顺序。
- **Pitfall 43（2026-06-15 review_gate/codex 401 收口）**：codex 后端临时 401 时，不要把基础设施问题当任务失败；用 Codex 内部 review 或显式人工 review 收口，不再启动外部 reviewer。
- **Pitfall 44（2026-06-15 jobs.json 提交卫生）**：`json.dumps` 重写会制造 unicode 转义伪 diff；正确做法是文本级 patch、字段级对账、`git show --stat` 验证。配套脚本 `skills/devops/hermes-routing-brain/scripts/safe_jobs_json_patch.py`。
- **Pitfall 45（2026-06-15 provider fallback 不触发）**：玄武 primary provider 失败时，fallback 可能在启动前就失效；先判基础设施，再跨 profile 或直接大象接手，不死磕同 profile。
- **Pitfall 46（2026-06-15 notify_on_complete 不可靠）**：后台派工通知可能延迟/丢失；派工后必须自驱 2 件套（角色汇报 + path 抽查），而不是等系统通知。
- jobs.json runtime 字段被 commit（`24403ef`）—— 运行时混在 tracked 文件的结构问题
- SKILL.md / references 越界 commit（`0f269e2`）—— brief 明确禁止但执行角色仍提交
- dispatcher 路径 / rules 改动挂靠无关派工（`201fe10`）—— 元规则强化应派独立调研
- 越界 commit 模式：(a) jobs.json runtime 字段被 commit（`24403ef`）—— 运行时混在 tracked 文件的结构问题（已有朱雀方案 B1 立项）(b) dispatcher 路径 / rules 改动挂靠无关派工（`201fe10`）—— 元规则强化应派独立调研 (c) 大筐 commit（`b961908`）—— Pitfall 11 2 件套硬约束可避免

## Pitfall 41：派工后 fresh verification 2 件套（主公 2026-06-15 授权 + 2026-06-16 精简）

- **坑**：`hermes --profile <p> --cli --yolo -z <brief>` 返回 `exit_code=0` ≠ 实际完成。dispatcher 的一行 takeaway 是 LLM 生成的摘要，可能漏 brief 范围外 commit。
- **症状**：以为派工成功，git 实际有 brief 范围外 commit；或 commit message 跟 brief 不一致。
- **修法**——派工后必跑 2 件套（2026-06-16 主公精简）：
  1. **件套 1：角色汇报**（执行角色回传，0 秒）—— commit hash + 主题 + 文件数 + tier + verdict
  2. **件套 2：path 抽查**（大象跑，~10 秒，**唯一不能砍**）—— `git show <sha> --name-only --format=` × N commits + 对账 brief 允许/禁止路径，列 `actual_changed_files` / `outside_allowed` / `hit_forbidden`；任一 commit 差集/交集非空 → 标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`
- **精简背景**（2026-06-16）：原 4 件套的 a/b/c/d 项（git log / show / status / 读报告）由"角色汇报"覆盖——执行角色回传时已包含这些信息；只保留 path 抽查作为越界 commit 防御
- **已知模式**：(a) jobs.json runtime 字段被 commit (`24403ef`) (b) SKILL.md / references 越界 commit (`0f269e2`) (c) dispatcher 路径 / rules 改动挂靠无关派工 (`201fe10`) (d) 大筐 commit (`b961908`)

## Pitfall 42：wiki 任务误派青龙（2026-06-15 教训）

- **坑**：daily-info 中午 12:25 编译失败（`import psycopg` ModuleNotFoundError，旧 venv 路径问题）→ 大象建议\"派青龙补跑中午窗口\"。主公纠正：\"这个属于wiki不是应该玄武补跑并按模板编译吗\"。
- **纠正**：**任务语义是 Wiki 编译 → 直派玄武**。\"立刻修复并补跑\"是动作，**不**构成改派理由。
- **修法**——大象派工时顺序：
  1. **先判语义**：看 AGENTS.md 角色表（Wiki 编译/索引/健康度 → 玄武；中等执行 → 青龙）
  2. **再判动作**：立刻 / 补跑 / 异步 不改变语义归属
  3. **不颠倒顺序**：不要因为\"青龙平时负责修复\"就默认派青龙；要问\"这次任务本身是什么范畴\"
- **反例信号**（命中其中任一就要警觉语义）：
  - 任务涉及\"macwiki\" 路径下任何读写 → 玄武
  - 任务涉及 `wiki_manager/` 编译产物 → 玄武
  - 任务涉及 `finance/compiled/` 或 `ai/compiled/` 写入 → 玄武
  - 任务涉及 `scripts/daily_info_*.py` / `scripts/wiki_*.py` 修复 → 玄武
- **附加**（2026-06-15 同期）：daily-info 编译除了 venv 修复外，**模板也漂移了**（06-07 干净模板 → 06-15 16 章节 + code fence + 板块归类/免责声明/小作文/段子群/当日编译记录）。模板回退方案见 `/tmp/zhuque_daily_info_template_revert_plan.md`（朱雀出方案）+ `wiki-content-management` skill 的 `references/daily-info-template-drift-2026-06-15.md`（案例研究）。

## Pitfall 47：cron 失败通知 → 不分析 → 立即派工 + 修完必须补跑验证（2026-06-15 + 2026-06-16 强化）

- **坑**：cron job 在对话中报失败（output 含 exit_code、日志路径）→ 大象开始详细分析脚本内容、配置、日志→堆长篇分析。主公纠正：\"你不应该自己处理，应该派青龙或朱雀\"。此外，主公 2026-06-16 明确："每日信息汇总和虎贲发帖 2 个任务修复完都要补跑一次"——**只修不验不算完成**。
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
  5. **执行角色修完后必须补跑验证**（青龙 v2 实战：daily_info + huben-forward 修完各补跑 1 次，回传产出路径/帖子统计）。**修法必须包含"修复 + 补跑 + 回传证据"三步缺一不可，只修不验不算完成**
- **不分派的分析**：大象不输出\"失败原因是...\"、\"根因是...\"、\"建议修复...\"。这些是朱雀/青龙的任务。
- **例外**：明显的基础设施问题（provider 401、磁盘满、git 仓库损坏）→ 大象直接报主公\"基础设施问题，非业务逻辑，需人工处理\"，**不**派执行角色。

## Pitfall 43：review_gate/codex 不可用时的收口（2026-06-15 教训）

- **坑**：review_gate/codex 后端可能 401、超时或不返回；这类失败是基础设施问题，不等价于任务失败。
- **修法**：在 Codex 会话内直接做 diff review + targeted tests；必要时显式说明"未跑外部 reviewer，已用 Codex 内部 review 收口"，但不要把任务无限卡住。
- **边界**：高风险路径仍要人工看 staged diff、`git diff --check`、相关测试和 `git show --stat` 对账；不能用"review 工具坏了"当作跳过 review 的理由。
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

## Pitfall 46：Background process `notify_on_complete` 通知不可靠，必须自驱 2 件套（2026-06-15 教训）

- **坑**：`notify_on_complete=true` 是最佳努力通知，可能延迟或丢失；等待通知会导致误判"任务还在跑"。
- **修法**：派工后记录 session/pid 和预期 commit 数，等待一小段时间后主动查进程、`git log`、`git show --stat --name-only`、`git status --short` 和完整报告。
- **完成判据**：以新 commit、进程退出、报告内容和工作区状态组合判断；不信 dispatcher takeaway 的单行摘要。
- **汇报约束**：未自驱 verify 前，不声称已完成；发现 commit 已落盘但通知未到时，直接按 2 件套结果汇报。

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
  3. **白虎自驱按主题拆 N commit + 白虎跑 review_gate + 白虎 commit**（**关键：白虎审查范围内白虎自己 commit，**不**转大象**——见 `rules/gates.md` 第 80+95+96 行）：每个 commit 独立 `git add <files>` + 独立 `CODEX_REVIEW_PATHS` 限定 + 独立 `CODEX_REVIEW_AUTO_COMMIT_PATHS` 限定 + 独立 review_gate 跑批 + 独立 2 件套 path 对账
  4. **runtime 噪声永远不 commit**：让它保持 M 状态（每次 cron runner 写入会自动刷新），下次再遇到同状态是已知现象
  5. **白虎向大象汇报**（白虎→大象→主公）：每 commit 一行 emoji（hash + 主题 + 文件数 + 风险 tier），白虎 WARN 不阻塞但要明确列出（白虎在 §"白虎越界"段也写过类似教训）；大象收到汇报后**只做 2 件套 + path 对账验证 + 状态行汇报主公**，**不**重新跑 review_gate（已由白虎跑过）
- **关键纪律**：
  - **白虎审查 ≠ review_gate**：前者人审内容质量，后者机审语法/质量/安全
  - **白虎审查范围内白虎自驱 commit 闭环**（gates.md 第 80+95 行）；**大象不提交业务改动**（gates.md 第 96 行铁律）——**不**转大象 commit
  - 大象元规则变更（AGENTS.md / rules/*.md / skills/devops/hermes-routing-brain SKILL.md）→ 大象按 gates.md 第 96 行可收口 commit
  - 每个主题的 pathspec 必须显式指定（**禁止 `git add -A`**——会顺手把 cron/jobs.json runtime 噪声 commit）
  - review_gate 必须用 `CODEX_REVIEW_PATHS` + `CODEX_REVIEW_AUTO_COMMIT_PATHS` **同时**限定（缺一不可）
  - **每个 commit 后必跑 2 件套 + path 对账**（声明文件 = `git show --name-only` 实际清单，零漂移）
  - tier 选择：A/B 主题大多 low（纯文档增量），C 类 meta-rule 用 medium

  #### 变体：subagent (delegate_task) 多文件工作区 overshoot（2026-06-16 实战）

  当**派任何角色的 delegate_task** 时，如果 Hermes 工作区有多余的 unstaged/untracked 文件（如 `profiles/*/skills/` runtime 产物、`cron/jobs.json` 时间戳噪声），subagent 可能**擅自 `git add -A` 或 `git add .`**，把所有文件一起 commit。症状：

  - subagent 报告的 commit 显示改了几百个文件（包括 runtime 产物）
  - `git show --name-only` 显示大量 `profiles/baihu/`、`profiles/zhuque/` 等越界路径
  - brief 只要求改 1 个文件，但 commit 包了全部工作区

  **根因**：subagent (青龙/青蛇) 的工具面无显式 `CODEX_REVIEW_PATHS` 或 `CODEX_REVIEW_AUTO_COMMIT_PATHS` 约束 → 按默认行为 `git add -A` → 操作系统级 `git add` 也包含未显式排除的 runtime 文件。

  **修法**——**不在 subagent 侧修**（不能依赖 subagent 自我约束），而是**在派工侧防御**：

  1. **首选：大象直接 patch 目标文件**（当改动 ≤ 3 处、同一文件时）—— 绕过 subagent 的 git 操作。然后用精确 pathspec 跑 review_gate + auto-commit。
  2. **如果必须派 subagent**：brief 必须写 `git add <only-target-file>`（**绝不** `-A` / `.`），以及 `CODEX_REVIEW_PATHS=<target>` + `CODEX_REVIEW_AUTO_COMMIT_PATHS=<target>`，并警告\"工作区有 runtime 文件，commit 时务必只添加 target 文件。\"
  3. **大象接手后必 revert 越界 commit**（`git revert <sha>`），重新只 add target 文件
  4. **防止同一 subagent 第二次 overshoot**：revert 后直接由大象 patch + review_gate，不再派 subagent（低风险的 3 处以下小改）

  **实战**（2026-06-16 daily_info_compile.py 审计 fix）：delegate_task 给青龙的 brief 只要求改 1 文件，subagent commit 6a3721c 包了所有 profiles/ runtime 文件（数百文件）。大象 revert → 直接 patch → review_gate → 5aa063f 干净 commit（1 文件）。

  **反例信号**（命中其中任一就要警觉）：
  - subagent 报告 \"6 files committed\" 但 brief 只要求改 1 文件
  - `git show --name-only` 出现 `profiles/*/` paths
  - subagent 汇报的 `git add` 含 `-A` / `--all` / `.`
- **反例信号**（命中其中任一就要警觉）：
  - 主公说"一并审查"或"pass 就补提交"——隐含 N 主题拆 commit
  - `cron/jobs.json` 在 M 列表——先 diff 确认只是 runtime 字段
  - untracked 文件 > 0——白虎审查时确认每个 ?? 是哪个主题的
  - 多主题共用同一文件——必须先拆文件归属再派白虎（罕见但可能）
- **实战 commit 链**（2026-06-16 收口，**违规示范**）：`7c228f6` cron-health-watcher / `155a9b8` wiki-content-management / `751f770` hermes-self-rules-mutation——3 commit **由大象违规跑 review_gate + commit**（违反 gates.md 第 96 行"大象不提交业务改动"）。**正确流程**：白虎审查完白虎自己跑 review_gate + commit；大象只验证 2 件套 + 状态行汇报主公。**主公 2026-06-16 16:05 明确纠错**。

## Pitfall 49：白虎审查范围内白虎自驱 commit 闭环，大象不转 commit 业务改动（2026-06-16 实战）

- **坑**：`rules/gates.md` 第 80+95 行已经写明白虎在审查范围内可 commit；第 96 行明确"大象不提交业务改动；仅在自身 rules/AGENTS/SOUL/skills 元规则变更且门禁通过时可收口提交"。但实操惯性让大象在"白虎审查 PASS → 大象跑 review_gate → 大象 commit"模式里多转一道——既违反 gates.md 第 96 行（业务改动不应大象 commit），也浪费一道派工。
- **症状**：
  - 大象在白虎审查完后再跑一遍 `git add` + `scripts/review_gate.sh` + `git log` 2 件套
  - 大象 commit message 是其他角色 skill 改动（如 `feat(skills): cron-health-watcher ...`），但 author=大象 profile
  - 主公追问"白虎不是可以自行直接补 commit 吗"
- **修法**：
  - **白虎审查范围内低风险改动 → 白虎自驱**：白虎跑 review_gate（CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定）→ 白虎 commit → 白虎跑 2 件套 → 白虎向大象回传
  - **大象元规则变更（AGENTS.md / rules/*.md / skills/devops/hermes-routing-brain SKILL.md / SOUL.md）→ 大象按 gates.md 第 96 行可收口 commit**
  - **大象收到白虎 commit 回传后**：2 件套 + path 对账验证（防御性）+ 状态行汇报主公；**不**重跑 review_gate（已由白虎跑过）、**不** amend / reword 白虎 commit
- **反例信号**（命中任一就要警觉）：
  - 白虎 verdict=pass 后大象自己跑 `git add` + `scripts/review_gate.sh` + commit —— 业务改动违规
  - commit message 用 `feat(skills):` / `fix(skills):` 等非大象自身 skill 前缀，但 author 仍是大象 —— 应改派白虎 commit
  - "白虎审查+大象 commit"作为默认模式——必须改派白虎自驱
- **实战背景**（2026-06-16 16:05）：主公在白虎一并审查 3 主题遗留改动 PASS 后，纠正"白虎不是可以自行直接补 commit 吗，不需要再转回大象"。当时大象已违规 commit 了 `7c228f6` / `155a9b8` / `751f770` 三个 commit，未 revert（已落盘）；但更新 Pitfall 48 + 本 Pitfall 49 强化规则，避免后续重复违规。
- **与 Pitfall 42 的对比**：Pitfall 42（wiki 任务误派青龙）是**改派方向**；本 Pitfall 是**commit 主体归属**——两者都是大象违反 gates.md 的不同切面。

## Pitfall 50：白虎调研 + 主公拍板 + 白虎全链路自驱实施（2026-06-16 17:00 实战）

- **坑**：主公提功能增强要求（如"auto_evolution 编入 Wiki 时加中文翻译"），走默认流程"白虎调研 → 大象派青龙/青蛇实施"会让白虎成果被"重做"——白虎已经做了 90% 工作（调研 + 推荐路径 + 最小 diff 草案），派新角色实施意味着白虎 diff 草案被弃用、多转一道派工。
- **症状**：
  - 白虎给完整调研报告 + diff 草案 + 推荐路径
  - 大象派青龙按 diff 草案实施（青龙可能再问"按白虎哪条建议改"，即使 brief 已写明）
  - 整条链路多 1-2 道派工
  - 白虎报告里 model 推荐 vs 实际派单时 model 不一致（细节漂移）
- **修法——白虎 = 调研者 + 实施者 + 自驱 commit 主体全链路**：
  1. **大象派白虎调研**（澄清后的精确指令——避免主公澄清前重派）→ 白虎给报告 + 推荐路径 + 最小 diff 草案
  2. **主公拍板**（按白虎建议或改方向）
  3. **白虎自驱实施**：白虎作为实施者，按 diff 草案 patch → 跑 review_gate（CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定 pathspec）→ commit
  - "白虎调研 + 主公拍板 + 白虎全链路自驱实施"（**首次实战**：auto_evolution 中文翻译 2a2115b 主 commit + 4e9932e 自检自修 follow-up）——白虎实施 + 自检发现笔误 + 自驱修复，体现白虎"自检自修"能力
  - **白虎现场决策权**：白虎可在报告推荐范围内现场决策（model / 路径细节），不需再问大象或主公（白虎报告"推荐 deepseek"实际 commit 用 `--profile baihu` → 不算违规，profile 委托比指定 model 更稳）
  - **大象只做**：2 件套 + path 对账（防御性）+ 状态行汇报主公；**不**重跑 review_gate、**不**amend 白虎 commit、**不**commit 业务改动
  - **反例信号**（命中其中任一就要警觉）：
  - 白虎给 diff 草案后大象派青龙/青蛇重做 → 应白虎自驱实施（节省派工 + 保留白虎现场判断）
  - 白虎实施 commit 后大象重跑 review_gate → 浪费（白虎已跑过）
  - 白虎报告"用 model X"实际 commit 用 model Y → 不算违规，白虎现场决策权（profile 委托 / fallback 切换）
  - 大象看到白虎实施后还想"再确认一下" → 多余，直接状态行汇报主公
  - **实战背景**（2026-06-16 17:00）：主公指令"auto_evolution 编入 Wiki 时加中文翻译"。白虎调研 12KB / 248 行报告推荐路径 A（dispatcher 写 Wiki 前加 LLM 翻译步骤，low tier，1 文件 +15-20 行）。主公拍板"可以，按白虎建议落地"。白虎自驱实施 commit 链：
    - `2a2115b` feat(cron): dispatcher 加中文翻译步骤（主 commit +12/-1）
    - `4e9932e` fix(cron): 白虎自检发现 wiki 模板多余管道符（line 160 `|- follow_up_risks` 笔误），自驱修复（-1/-1）——**白虎"自检 + 自修"首次完整实战**
  - **白虎 = 完整闭环执行角色**（边界扩展）：调研者 + 实施者 + 自检自修 + commit 主体（全链路自驱）——vs Pitfall 49 白虎只"审查 + commit"（白虎可能不是改动作者）
  - **与 Pitfall 49 的对比**：
    - Pitfall 49 = "白虎审查 + 自驱 commit"（白虎可能是改动作者也可能不是，主公未直接派白虎）
    - Pitfall 50 = "白虎调研 + 主公拍板 + 白虎全链路自驱实施"（白虎必是改动作者，主公明确派白虎）
    - Pitfall 50 是 Pitfall 49 的扩展（白虎边界从"审查+commit"扩展到"调研+实施+commit+自检自修"）
  - **派工前澄清**：Pitfall 50 触发前，主公指令可能模糊（如"补一遍中文"——是中文审查？中文翻译？中文 prompt？）。**大象派白虎 v1 时应明确"先调研，列出 3 种可能解读 + 推荐 + 待主公拍板决策点"**，让主公澄清后白虎再执行 v2——避免"白虎 v1 调研错方向 → 重派"的成本。
  - **派工前澄清**：Pitfall 50 触发前，主公指令可能模糊（如"补一遍中文"——是中文审查？中文翻译？中文 prompt？）。**大象派白虎 v1 时应明确"先调研，列出 3 种可能解读 + 推荐 + 待主公拍板决策点"**，让主公澄清后白虎再执行 v2——避免"白虎 v1 调研错方向 → 重派"的成本。

## Pitfall 65：delegate_task 600s 超时卡在 commit 步骤 → 文件已改但未 commit 的恢复模式（2026-06-17 20:35 68f17d30 二次重构实战新增）

- **坑**：`delegate_task` 派 subagent 跑大任务（如 47 wrapper 批量改 + review_gate + commit 一气呵成），子任务在最后一步（commit 阶段）600s 超时。**subagent 的修改可能已经全部落到文件**，但 `git status` 仍 M（因为 commit 没跑完），大象在验证时发现"self-report 说完成但 git log 没新 commit"——**区别于 Pitfall 60/61（stdout 缓冲 / review_gate OOM）**：本 Pitfall 是 subagent 端 LLM loop 在 commit 阶段被 600s timeout 截断，不是工具问题。
- **症状**：
  - `delegate_task` 返回 `status=timeout / exit_reason=timeout / api_calls=N < 30 (max_iterations 未达)` —— 600s 到了 subagent 还没 return，**不是** max_iterations 也不是错误
  - 文件已改（`git diff` 可见 brief 要求的修改）
  - `git status` 仍 M（`M scripts/cron/no_agent/<id>.sh`）
  - `git log` 没新 commit
  - subagent 报告（部分）通常在 `summary` 字段缺失（因为 timeout 时未到达 `final_summary` 步骤）
- **真实案例**（2026-06-17 20:35 68f17d30 二次重构）：
  - 大象派 `delegate_task` 改 68f17d30.sh（started_at 变量 + rc 分流公共 echo）
  - 600s 后 timeout：28 API call 完成 + `exit_reason=timeout` + `summary=null`（未达 final_summary 步骤）
  - 实际状态：文件已按 brief 改完（`git diff` 可见 13+ / 13-），但 `git status` 仍 M，git log 无新 commit
  - 大象独立验证：rc==0 (`true`) / rc!=0 (`false`) 都 PASS → 改动**正确**，只是**没 commit**
- **根因**：
  - subagent 跑大任务时**最后阶段 review_gate + crystallize + git commit** 三件套累计耗时可能 > 600s
  - 600s 是 Hermes `delegate_task` 的硬超时（默认 `timeout=600`）
  - subagent 内部 LLM 推理 + 工具调用都很慢；review_gate 跑 OpenCode review + `python3 -m skills.rainevo.cli crystallize` 调 LLM 推理 + `git commit` 自身都是耗时段
- **修法——大象 4 步恢复**：
  1. **看 `git status` 确认 M 状态**（不依赖 subagent self-report）：
     ```bash
     cd ~/.hermes && git status --short
     # 期望看到 M <brief 范围内的文件>
     ```
  2. **独立验证文件改动正确**（按 brief 验证项）：
     - `git diff <file>` 看实际 diff 是否符合 brief
     - 必要时手动跑一次低风险子任务（注入 `true`/`false` 看 rc==0/rc!=0 行为）
     - 抽 1-2 文件做静态检查（`bash -n` / `python3 -m py_compile`）
  3. **大象不 commit**（SOUL 红线 7："不写代码、不改配置、不跑业务脚本、不复核、不 commit"）—— 即使改动已验证正确
  4. **报主公给 3 选项**：
     - **A. 派青龙重做 commit**（最稳 — review_gate + crystallize + commit 走完整闭环；与 subagent 完整路径一致）
     - **B. 接受 M 状态**（**不推荐** — 污染 `git status`、干扰后续 review_gate stale 扫描、按 Pitfall 48 runtime 噪声保持 M 是允许但 stale M 不允许）
     - **C. 主公手动 `git commit`**（最快 — 但绕过 review_gate；高后果 wrapper 改动**不**推荐）
- **派工 brief 防御**（**降低本 Pitfall 发生概率**）：
  - **大任务拆批**（按 Pitfall 58 派工预算 3-4 次原则）：**修改主体** / **review_gate + commit** 拆成 2 派——派 1 只跑 patch（不跑 review_gate / crystallize / commit，节省 ~50% 时间）；派 2 单独跑 review_gate + crystallize + commit
  - brief 显式说"**禁止跑 review_gate / crystallize**"（如果派 1 范围窄），commit 留给派 2
  - brief 给精确 `git add <files>` + `git commit -m "<msg>"` 命令（按 Pitfall 58 scoped commit 模式）
  - **不**让派 1 试图一次跑完所有（避免 600s timeout 在 commit 阶段）
- **大象派工-恢复-兜底 三段时间线**（2026-06-17 实战模板）：
  - 派工 brief：~5 min
  - subagent 跑（含 review_gate/crystallize）：~600s（容易撞 600s 上限）
  - 超时后大象独立验证 + 报主公：~3 min
  - 重派 commit 收口（按主公选 A）：~3 min
  - **总计**：~13 min（含 1 次 600s 浪费）—— 远小于"重做整轮" 的 30+ min 浪费
- **不变量**：
  - **超时 ≠ 失败**：subagent timeout 时文件**可能已经改对**，大象必须独立验证（不要默认"超时 = 需重做"）
  - **大象不 commit**（SOUL 红线 7）—— 即使改动已验证正确
  - **大象不静默接受 M 状态**—— 报主公决策（接受 M 状态 = 默认行为是污染 git status）
  - **派工 brief 显式拆批**（修改 vs 收口）—— 降低 timeout 撞 commit 阶段的概率
- **反例信号**（命中其中任一就要警觉 + 应用 4 步恢复）：
  - `delegate_task` 返回 `status=timeout` + `summary=null` + `api_calls` < 30（未达 max_iterations 限制）
  - `git status` 仍 M + `git log` 无新 commit（subagent 报"完成"但实际没 commit）
  - subagent 报告含"5 项验证全过"但 commit hash 缺失（`summary` 字段被 timeout 截断）
  - 派工 brief 含 50+ 文件批量改 + review_gate + commit（4 件套累计 > 600s 概率高）
- **与其他 Pitfall 的对比**：
  - **Pitfall 41** = "派工后 2 件套 fresh verification"（**派工后**必跑）—— 4 步恢复中的步骤 1/2 是 2 件套的扩展
  - **Pitfall 46** = "background `notify_on_complete` 不可靠"（**通知层**）—— 与本 Pitfall 互补（subagent timeout 模式不依赖通知）
  - **Pitfall 58** = "review_gate 错 commit + 派工预算 3-4 次"（**派工前** brief 防御）—— 本 Pitfall 的"派工 brief 拆批"是 Pitfall 58 的应用
  - **Pitfall 60** = "stdout 缓冲陷阱"（**输出捕获层**）—— 与本 Pitfall 区别：Pitfall 60 是工具输出捕获问题，本 Pitfall 是 subagent 时间预算问题
  - **Pitfall 61** = "review_gate tier high / 长 diff → macOS OOM"（**review 阶段**）—— 本 Pitfall 是 commit 阶段超时，区别：Pitfall 61 发生在 review 阶段（可能 30-60s 即 SIGKILL），本 Pitfall 发生在 commit 阶段（接近 600s 上限）
- **实战背景**（2026-06-17 68f17d30 二次重构）：
  - 派工 brief：明确 started_at 变量 + rc 分流公共 echo + started_at 变量 + 3 项验证 + review_gate + commit
  - subagent 跑：28 API call 完成 + diff 13+ / 13- 落到文件 + review_gate 跑过 + crystallize done + 准备 commit 时 600s 撞上限
  - 大象 4 步恢复：① `git status` 看到 M 68f17d30.sh → ② `git diff` 确认 13+ / 13- 符合 brief + 独立 rc==0 (`true`) / rc!=0 (`false`) 验证 PASS → ③ 大象不 commit（按 SOUL 红线 7）→ ④ 报主公给 3 选项（A 派青龙重做 commit / B 接受 M 状态 / C 主公手动 commit）

## Pitfall 68：执行角色回传"残留风险"必须主动清理后再 DONE（2026-06-18 实战新增）

- **坑**：青龙/白虎/青蛇执行方案后，回传报告带 `residual_risks` 字段（如"翻译条件路径未加超时"/"evidence 窗口可能误匹配"等）。大象收口时只做 2 件套 + 状态行汇报主公 → 主公说"残留风险也处理一下" → 需再派一轮清理。**残留风险不处理 = 收口未完成**。
- **真实案例**（2026-06-18 auto-evolution 方案 A 执行）：
  - 青龙执行 dispatcher 韧性加固，回传 3 条残留风险：
    1. baihu 翻译条件路径保留（QINGSHE_BAIHU_TRANSLATE=1 时启用）但无超时保护
    2. evidence check 10 分钟窗口可能误匹配手动 commit
    3. mock/fake hermes 路径 shadow 验证未做
  - 大象收口汇报时只列了"残留风险" → 主公说"残留风险也处理一下"
  - 大象再派一轮清理：移除翻译条件路径代码 + 收紧 evidence grep 到 auto-evolution 相关 commit → review_gate + commit (`e5b3fd16`)
- **修法**——执行角色回传带 `residual_risks` 时，大象收口前必须：
  1. **分类**（看每条风险的性质）：
     - **代码风险**（条件路径/死代码/超时缺口/边界未保护）→ **同轮清理**：直接 patch 或派简修 → review_gate + commit
     - **验证风险**（mock 未做/edge case 未测）→ **接受 + 记录**：收口时标注"已知验证缺口，不阻断"
     - **环境风险**（27B 断连/provider 限速等基础设施）→ **报主公**：不自己修
  2. **代码风险必须处理**（不留给主公说"处理一下"）：
     - 每一条代码风险直接改（patch / write_file）
     - bash -n / static constraint verify
     - review_gate + commit（独立 commit，不 amend 执行角色的 commit）
     - 验证后合并到收口汇报的"已处理残留风险"段
  3. **验证风险标注**（不在代码中修，但收口汇报显式标注原因）
- **brief 防御**——派工 brief 加段要求执行角色：
  - 代码风险尽量在本轮同 commit 修
  - 验证风险可标注但不应有代码风险遗留
  - 不可离的代码风险写明原因（"需朱雀决策/需主公授权/scope 限制"）
- **不变量**：
  - 代码风险必须同轮清理——不留给主公再纠正
  - 验证风险必须标注——不在代码中修但要明确标注"已知，未修"
  - 大象不提交业务 commit（SOUL 红线 7）——清理只改配置/路径/超时/边界
  - 清理 commit 独立于执行角色 commit——便于 path 抽查区分两组改动
- **反例信号**：执行角色回传含 `residual_risks` 段 → 逐条分类处理后再报主公 DONE

## Pitfall 66：派工后收口汇报"X 建议"标签的 X 必须 = 实际执行角色，禁止代笔"朱雀建议"（2026-06-17 主公两次纠正）

  - **坑**：派白虎/青龙执行任务后，大象在收口汇报末尾贴"朱雀建议：选 A"——大象把不存在的"朱雀"角色借来给建议。**违反角色边界**：白虎/青龙执行任务时，决策建议应由执行角色自给；朱雀只在 L4 任务或主公明示时介入，不应被"代笔"。memory 已写"X 建议 = X 执行"规则（2026-06-17 晚间），本 Pitfall 固化为 SKILL.md 硬约束。
  - **真实案例**（2026-06-17 同日两次纠正）：
    - **第一次**（早间青龙任务）：大象派青龙执行任务 + 在收口汇报贴"朱雀建议" → 主公纠正"青龙执行任务时朱雀不应被代笔给建议"
    - **第二次**（晚间白虎工作区 review）：大象派白虎 review + commit 自驱 → 白虎 5 commits PASS + 大象给主公 A/B/C 选项时贴"朱雀建议：选 A" → 主公纠正"怎么还有朱雀建议？不是哪个角色执行任务哪个角色给建议吗？按白虎建议处理，选A"
  - **症状**：
    - 大象收口汇报末尾出现"朱雀建议："但 brief 没派朱雀
    - 大象自己加"朱雀建议"标签但主公没明示"听听朱雀"
    - 收口汇报同时含"白虎/青龙结论"和"朱雀建议"——两个建议冲突，主公困惑
    - 大象本能把"朱雀"作为权威建议标签（"我建议" → "朱雀建议"）——尤其在执行角色建议不明显或要给 A/B/C 时
  - **铁律——X 建议 = X 执行**：
    - 派白虎执行 → 大象收口汇报**只能**贴"白虎建议"（或"白虎结论"/"白虎的下一步建议"——避免贴错角色）
    - 派青龙执行 → "青龙建议"
    - 派玄武执行 → "玄武建议"
    - 派朱雀执行 → "朱雀建议"（**仅** L4 任务或主公明示）
    - 派青蛇执行 → "青蛇建议"
    - **主公选 A/B/C 时**也按执行角色贴："白虎建议：选 A"，**不**是"朱雀建议：选 A"
    - 大象**不**给建议，只贴执行角色建议——主公已选后大象只确认收口
  - **修法**：
    1. **派工前**：明确记下"本任务执行角色 = X"，整个收口汇报中"建议/选项/推荐"全部贴 X
    2. **收口汇报贴建议时**，自检："X 建议"中的 X = 实际派出去执行的角色？= brief 里的派工对象？
    3. **严禁"X 结论 + 朱雀建议"混用**——大象不二次代笔朱雀
    4. **朱雀只在 L4**（特难研究/根因/技术取舍/跨模块方案）**或主公明示**时单独派；朱雀建议只来自朱雀自己的报告
    5. **大象自给建议时**（非派工场景）→ 用"大象建议"或"建议"标签，**不**借用"朱雀"
  - **反例信号**（命中任一就要警觉 + 改贴"白虎建议"/"青龙建议"等）：
    - 大象汇报末尾出现"朱雀建议："但 brief 派的是白虎/青龙/玄武/青蛇
    - 大象"代写"建议的格式："我建议选 A" → 改"白虎建议：选 A"（白虎自驱提交里本就有建议）
    - 收口汇报同时贴"X 结论"和"朱雀建议"——明显冲突
    - 大象在选 A/B/C 时给"朱雀建议：选 X"但主公没明示"听听朱雀"
    - 大象本能把"朱雀"作为权威建议标签（尤其在执行角色建议不明显时）
  - **修法具体例子**：
    ```markdown
    # ✅ 正确（白虎任务，主公选 A/B/C 时）：
    ## 白虎建议：选 A
    （依据：白虎角色汇报 §3 中 5 commits 全部 PASS + 白虎 §4 下一步建议中已含 "建议保留现状"）
  
    # ❌ 错（白虎任务大象贴"朱雀建议"）：
    ## 朱雀建议：选 A
    （依据：朱雀没被派，应贴白虎；朱雀仅 L4 或主公明示时介入）
    ```
  - **与已有 Pitfall 的对比**：
    - Pitfall 47 = "cron 失败 → 派工不分析"（**派工入口**层）——本 Pitfall 是**收口汇报**层
    - Pitfall 55 = "研究/分析任务派朱雀不直分析"（**研究路由**层）——本 Pitfall 是**建议标签归属**层
    - Pitfall 64 = "立项 → 朱雀方案 → 青龙执行 → 大象验收 派工链完整模板"（**链式治理**层）——本 Pitfall 是**收口建议**子层
    - Pitfall 59 = "朱雀限速 → 跨 profile 兜底派 qinglong"（**跨 profile 派工**层）——本 Pitfall 是**建议角色归属**层
  - 实战背景**：
    - 2026-06-17 早间主公第一次纠正"青龙执行任务时朱雀不应被代笔给建议"——memory 写规则后大象仍不彻底理解
    - 2026-06-17 晚间白虎工作区 review 任务中大象又犯——主公再次纠正"按白虎建议处理，选A"
    - **根因**：大象在"白虎提交里没明确给建议"+ "要给主公选 A/B/C"两个场景下，本能地贴"朱雀建议"作为权威建议标签——但执行角色是白虎，建议应来自白虎
    - **固化**：
      - memory 已 replace"派工后汇报 X 建议时，X 必须 = 实际执行角色"（2026-06-17 晚间）
      - 本 Pitfall 66 落地为 SKILL.md 派工收口汇报格式硬约束
      - 未来派工收口汇报默认"X 建议"中 X = brief 派工对象，禁止代笔

## Pitfall 67：写文件路径 home 拼写错陷阱（2026-06-18 I-005 立项实战新增）

- **坑**：大象用 `write_file` / `patch` 工具写文件时，**用 `~/.hermes/...` 或 `os.path.expanduser('~/.hermes/...')`，不用 hard-code `/Users/loyuran/...`**。HOME=/Users/loyuruan，但 `/Users/loyuran/`（少一个 u）路径**不存在**——拼写漏一个字母 + `write_file` 工具的 `files_modified` / `resolved_path` 字段**也显示少 u 路径**（按原 path 字面回显，不做规范化）→ 大象**信 tool 自报**以为写成功，实际**没**落盘。
- **症状对（典型，I-005 立项实战）**：
  - write_file path=`/Users/loyuran/.hermes/incidents/2026-06-18-I005-huben-forward-regular-sigkill.md`（少 u）
  - tool 返回 "files_modified: /Users/loyuran/.hermes/..." + "resolved_path: /Users/loyuran/.hermes/..."——**自报写成功**
  - `ls ~/.hermes/incidents/2026-06-18-I005*.md` → **空**（实际没落盘）
  - `ls /Users/` → 只有 `loyuruan` 目录（`/Users/loyuran` 不存在）
  - 派朱雀 brief 后朱雀找不到方案输出位置（朱雀自己写时也按 brief 路径）→ 朱雀方案写到错位置或报错
- **根因机理**：
  - 用户名 `loyuruan` = 8 字符（l-o-y-u-r-u-a-n），容易漏写一个 `u`（拼成 `loyuran` 6 字符）
  - macOS HFS+ case-insensitive 但 display 不修正拼写错
  - `write_file` 工具接收 path 后**不**验证父目录是否存在 / **不**报"No such directory"——只报 `files_modified` 自报成功
  - `resolved_path` 字段按原 path 字面回显——**不**做路径规范化（不 expand `~`、不检查拼写）
- **修法——写文件前/后必跑 3 步校验**：
  1. **写文件用 `~` 不用 hard-code**：
     ```bash
     # ✅ 正确
     write_file(path="~/.hermes/incidents/2026-06-18-I005-huben-forward-regular-sigkill.md")
     # ❌ 错（少 u 风险）
     write_file(path="/Users/loyuran/.hermes/incidents/2026-06-18-I005-huben-forward-regular-sigkill.md")
     ```
  2. **写完立即 ls 验证**（**必做**，避免 tool 自报"成功"误导）：
     ```bash
     ls -la ~/.hermes/incidents/2026-06-18-I005*.md
     # 期望: 有 1 个文件 + size > 0
     # 如果空 = 写失败，立即用 `~` 重写
     ```
  3. **如果必须 hard-code 绝对路径**（**不**推荐），用 `os.path.expanduser` 校验：
     ```bash
     # 终端验证
     echo "$(realpath ~/.hermes/incidents/2026-06-18-I005-...)"
     # 期望: /Users/loyuruan/.hermes/...（不是 /Users/loyuran/...）
     ```
- **不变量**：
  - **写文件用 `~/.hermes/...` / `~`**，**不**用 hard-code `/Users/loyuran/...` / `/Users/loyuan/...`（任何 home 拼写都禁）
  - **写完立即 ls 验证** size > 0 + 父目录真实存在（5 秒成本，避免 3 min 派工后才发现）
  - **不**信 tool 自报 `files_modified: <path>` / `resolved_path: <path>`——**必须**独立 `ls` 验证
  - **不**在 brief / 文档 / 派工命令里 hard-code home 绝对路径——派工 brief 用 `~` 或 `os.path.expanduser`
  - **不**仅凭 tool exit_code=0 判写成功——tool exit_code=0 是工具成功（创建空文件也 0），不是路径正确
- **反例信号（命中其一就是踩坑）**：
  - write_file path 含 `/Users/loyuran/`（少 u）→ 立即改用 `~/`
  - write_file path 含任何 hard-code 绝对 home 路径 → 改用 `~/`
  - 写完没立即 ls 验证 → 错！tool 自报成功 = 不可信
  - 派工 brief 含 hard-code 路径（特别是 8 字符用户名）→ 改用 `~`
  - 报"已落盘"但没 ls 验证 → 错
  - 看到 `files_modified: /Users/loyuran/...` 自报就当成功 → 必须 ls
- **实战案例（2026-06-18 I-005 立项）**：
  - 大象用 `/Users/loyuran/.hermes/incidents/...`（少 u）写 I-005 立项文档
  - tool 自报 "files_modified: /Users/loyuran/.hermes/incidents/2026-06-18-I005-..." + "resolved_path: /Users/loyuran/.hermes/..."
  - 大象信 tool 自报 → 派朱雀 brief 也用错路径
  - 朱雀 PID 4004 启动后 1:09 大象复查 → `ls ~/.hermes/incidents/2026-06-18-I005*.md` 空 → **没落盘**
  - 紧急用 `/Users/loyuruan/.hermes/incidents/...`（正确）重写 → 落盘 6021 字节
  - 修复耗时 ~3 min（如果写完立即 ls，5s 就能发现 = 36 倍效率差）
- **与已有 Pitfall 对比**：
  - Pitfall 52 = "白虎 dispatcher 默认 repo 错配 → commit 落到 NousResearch 上游"（**dispatcher cwd 错配**层）—— 已写"用 `~` 不用绝对路径"，但**没**展开 home 拼写错陷阱
  - Pitfall 58 = "review_gate 默认不扫 untracked → M 状态 stale 变更污染 commit"（**路径解析**层）—— 关注 git add 范围，**不**关注绝对路径拼写
  - **本 Pitfall 67 = "写文件路径 home 拼写错 / 工具自报'成功'不可信"**（**写文件层**）—— 与 pitfall 52 互补覆盖"绝对路径配置"两个独立踩坑模式（cwd 错配 / home 拼写错）

## Pitfall 51a：派工后 2 件套发现越界 commit 的 5 步诊断（2026-06-16 实战）

- **坑**：派工后大象跑 2 件套发现 brief 范围外 commit（"越界"），但 dispatcher 自报"Forbidden path audit: CLEAN"。大象无法判断：是 dispatcher 越界（要 revert）？是并行 dispatcher 合法派工（要接受）？是其它大象 session 派的？
- **真实案例**（2026-06-16 huben-forward 软硬超时治理）：
  - 大象派青龙（profile `qinglong`）跑 huben-forward 8 步方案
  - 青龙 7 commit 全部命中 brief allowed paths；self-audit 自报"Forbidden path audit: CLEAN"
  - 大象 2 件套 `git log --oneline -10` + `git show --stat --name-only` 实际发现 3 个越界 commit：
    - `409347f` "Pitfall 48 强化白虎自驱 commit + 新增 Pitfall 49（gates 96 大象不提交业务改动铁律）" → 改 `skills/devops/hermes-routing-brain/SKILL.md` → OUTSIDE ALLOWED
    - `230c13c` "Pitfall 49 配套 reference 落地（白虎自驱补全）" → 改 `routing-brain/SKILL.md` + `references/baihu-commit-autonomous-2026-06-16.md` → OUTSIDE ALLOWED
    - `1b33724` "hermes-self-rules-mutation v1.2.0 加 P11/P12" → 改 `skills/devops/hermes-self-rules-mutation/SKILL.md` → **HIT FORBIDDEN**
  - 3 commit 时间窗在青龙任务同一时段（08:35-08:42），commit message 字面提"白虎自驱补全"
  - **结论**：3 越界 commit = 白虎在并行做 Pitfall 48/49/50 自驱实施（已有 Pitfall 50 实战背景验证）——不是 dispatcher 越界，是合法派工。`1b33724` 命中大象 brief forbidden path 也不构成 dispatcher 越界（白虎不知道大象 brief 写了什么）
- **5 步诊断**（派工后 2 件套发现越界 commit 时必跑）：
  1. **全量对账**：`git log --oneline -N` + 每个 commit `git show --stat --name-only`（**不**信 dispatcher self-audit）
  2. **看 commit message 角色线索**：是否提"白虎"/"玄武"/"青龙 B"/"自驱补全"/"玄武补跑"/"reference 落地"等
  3. **看 commit 时间窗**：是否和当前派工时间重叠（同一时段 → 可能是并行 dispatcher）
  4. **判断归属**：(a) **同 dispatcher 越界**（派工 brief 没禁，但同 profile 顺手改） → revert + 派朱雀复盘；(b) **并行 dispatcher 各自派工**（commit message 自报其它角色） → 接受 + 留线索；(c) **其它大象 session**（commit message 不明） → 接受 + 看 author/profile 推断
  5. **关键**：是否命中 forbidden path？命中 → **必须 flag 主公 + 决定是否 revert**——即使归属是并行 dispatcher，forbidden path 是大象层面的纪律要求
- **修法——大象必做**：
  - **不**信 dispatcher self-audit 的"CLEAN"——必须全量 git log 对账
  - 越界 commit 大多是合法派工（白虎/青龙/玄武在并行执行各自任务），**不**默认 flag 越界 = 违规
  - flag 主公时给"3 事实 + 1 选项"：越界 commit 列表（SHA / 路径 / 时间）/ 归属判断 / 是否命中 forbidden / 接受 vs revert
- **反例信号**（命中其中任一就要警觉）：

## Pitfall 51b：派工完成后发现阻塞项 → 先派朱雀后给 A/B/C（2026-06-16 实战）

- **坑**：派工完成后大象发现阻塞项（如 CDP 9223 未监听），直接给主公 A/B/C/D 选项处理。**违反主公 2026-06-15 偏好"给选项前必先派朱雀给建议"**。
- **真实案例**（2026-06-16 huben-forward 实战）：派青龙完成后发现 CDP 9223 阻塞 6-17 09:00 → 大象直接给 A/B/C/D 4 选项（启动 CDP / 加 env / 改代码 / 暂不收口）→ 违反"先朱雀后选项"。
- **后续解决**（2026-06-16 13:08）：主公直接打开浏览器（--remote-debugging-port=9230），指令"做持久化"→ 改 `run_forward_zsjx.sh` 设 `FORWARD_BROWSER_CDP_URL=http://127.0.0.1:9230`。**主公已决策时不派朱雀**，详见 `references/huben-cdp-browser-channel-2026-06-16.md`。
- **纠正**：**任何阻塞项需要主公选 A/B/C 时，先派朱雀给推荐方案**。即使是"运维动作"（启动端口 / 加 env var / 改代码 / 加 wrapper）也派朱雀——因为：
  - 朱雀可以判断"这是运维还是治理"（CDP 9223 是外部启还是 forward 脚本自启？）
  - 避免大象越界（不知道 CDP 是谁启的、forward 脚本是否自启就给选项 = 不专业）
  - 朱雀方案回来后默认按 `rules/routing.md` 落地（主公 2026-06-15 选 A）
- **修法——派工完成后发现阻塞项**：
  - **先派朱雀调研（不要直接给 A/B/C）**
  - 朱雀 brief 模板（精简）：
    ```
    ## 派工 — 朱雀
    ### 任务：阻塞项 — <X>
    ### 角色与通道：朱雀 zhuque / 方案 / delegate_task
    ### 边界：只给建议不执行 / 不动业务文件
    ### 验证：推荐方案 + A/B/C 选项 + 推荐执行 Brief
    ### 回传：推荐方案 + 推荐执行 Brief
    ```
  - 朱雀方案回来后再给主公（朱雀建议 = 默认选项，不接受主公再选）
- **例外**（不需要派朱雀）：
  - 主公已经显式给指令（"用 X 方法修"/"直接做 Y"）
  - 明显的基础设施问题（磁盘满 / 进程僵死 / 网络断）→ 大象直接报主公
  - 选项已经在原派工 brief 里（朱雀已给）
- **Brief 模板必加段**（朱雀派工）：派工 brief 必须显式问"前置条件假设与处置"，让朱雀给出处置（不仅是诊断）：
  ```
  ### 前置条件假设与处置（朱雀派工必填）
  - 凭证/CDP/进程等外部依赖不在监听/过期时怎么办？
  - 环境变量缺失时 fallback 是什么？
  - 阻塞项出现时（基础设施/凭证/前置失败）怎么 abort 不污染？
  ```
- **反例**（huben-forward）：派朱雀 brief 只问"根因+方案"，没问"CDP 9223 不在听怎么办 / 凭证过期怎么办 / 进程不在怎么办"等**前置条件假设处置**。导致派青龙后才发现 → 大象直接给 A/B/C → 违反"先朱雀后选项"。
- **修法（补救）**：发现阻塞项后立即派朱雀补 brief，brief 包含"前置条件 + 主公偏好背景 + 已有方案选项"。朱雀 5-10 分钟出推荐 → 大象再给主公。
- **例外**：主公直接指令（"用 X"/"做持久化"）→ 直做，不派朱雀。

## Pitfall 52：白虎 dispatcher 默认 repo 错配 → commit 落到 NousResearch 上游（2026-06-16 实战）

- **坑**：`hermes_dispatch_brief.py` 用 subprocess 跑 `hermes --profile <p> --cli --yolo -z <brief>`，dispatcher 进程**没有强制 cwd**——白虎的 LLM 接收 brief 后，如果 brief 没显式写 `cd /Users/loyuran/.hermes`，白虎会按**默认 cwd** 操作，而默认 cwd 可能是 `/Users/loyuran/hermes-agent`（NousResearch 上游仓库，**绝对不能 commit**）。
- **症状**：
  - 白虎报告"任务完成 + commit hash `abc123`"
  - 大象 2 件套 path 抽查：`git show <sha> --name-only` 在 `~/.hermes` 仓库**找不到**这个 hash
  - 白虎报告里写 "repo=/Users/loyuran/hermes-agent"
  - 实际改动落到了 NousResearch 上游仓库（**高风险**：污染上游）
- **真实案例**（2026-06-16 17:50 加 .gitignore 行）：
  - 白虎 v3.1 dispatcher 跑完报告 commit `24e9caa` ✅
  - 大象 2 件套 `git show 24e9caa` 报 "fatal: bad object"
  - 实际 `~/.hermes/.gitignore` 完全没改
  - commit 落到了 `~/hermes-agent/`（白虎 dispatcher 默认 cwd）
- **修法**——派白虎到 `~/.hermes` 时 brief **必须**显式写 `cd ~/.hermes`（**不要 hard-code `/Users/loyuran/.hermes`**——home path 拼写易错，2026-06-17 实战写 `/Users/loyuran` 但实际是 `/Users/loyuruan`）：
  ```markdown
  1. **cd ~/.hermes**（**强制**，不是默认 home；用 `~` 别用绝对路径防 home 拼写错）
  2. ...
  ```
- **大象 2 件套 path 抽查是这道防御的唯一保险**：
  - 件套 1：白虎角色汇报（commit hash + 主题 + tier + verdict）
  - 件套 2：`git show <sha> --name-only --format=` 在 `~/.hermes` 仓库**实际验证**——bad object 立即 flag
- **反例信号**（命中其中任一就要警觉 dispatcher 错配）：
  - 白虎报告里出现 "repo=/Users/loyuran/hermes-agent" 或 "/Users/loyuran" 之外的路径
  - `git show <sha>` 报 "fatal: bad object"
  - 白虎报告的 hash 在 `~/.hermes` git log 找不到
  - 实际 `.gitignore` / SKILL.md 等文件**没改动**但白虎报"已 commit"
- **可推广到所有 profile**：派**任何 profile**（青龙/玄武/朱雀）跑 `~/.hermes` 仓库改动时，brief 都应显式 `cd /Users/loyuran/.hermes`——dispatcher 默认 cwd 不可信。

## Pitfall 53：crystallize 不是"异步后处理无需 commit"——是执行闭环硬步骤（2026-06-16 实战）

- **坑**：大象在收口汇报里写"🟡 不主动触发 Rainevo crystallize（异步后处理，无需 commit）"——**错的**。`rules/gates.md` 第 102 行明确："**以下任务收口前必须尝试 Rainevo crystallize**：跨会话可复用经验、稳定修复模式、运行踩坑、调度规则、权限/路径/provider 决策、失败复盘、重要技术取舍、高后果操作边界、规则/AGENTS/SOUL/skills 元规则变更"。
- **症状**：
  - 大象收口时只跑 review_gate + commit，不跑 crystallize
  - 把 crystallize 当"可选后处理"或"异步非阻塞"
  - 实际是 commit 之前必须跑的硬步骤
- **修法**——大象收口流程：
  1. **fresh verification**（执行角色跑）→ `scripts/review_gate.sh`（执行角色跑）→ **`cli crystallize` 写 Rainevo**（**大象派执行角色跑**）→ commit（执行角色跑）
  2. crystallize 命令：`python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict <pass|pass-with-note> --conclusions "<最多 5 条原子结论>" --domain <supremeformless|process|infra>`
  3. domain 选择：交易/选股/回测 → `supremeformless`；流程/pitfall/方案 → `process`；基础设施/路径/cron → `infra`
  4. **verdict pass-with-note 用于失败/阻塞/未完全闭环任务**——conclusions 写清失败阶段 + 证据 + 下一步
  5. **conclusions 必须含**：commit hash（如有）+ verification/review 证据 + 执行角色/载体
  6. Rainevo 临时不可用时 fail-open，但回传必须写明未结晶原因
- **触发条件**（满足任一即必须跑）：
  - 跨会话可复用经验 / 稳定修复模式 / 运行踩坑
  - 调度规则 / 权限/路径/provider 决策
  - 失败复盘 / 重要技术取舍 / 高后果操作边界
  - 规则/AGENTS/SOUL/skills 元规则变更
  - 本次任务包含新发现（pitfall / 模式 / 教训）
- **反例信号**（命中任一就要警觉）：
  - 大象收口汇报里出现"不主动触发 crystallize"/"异步后处理"/"无需 commit"
  - 任务有 commit 但 `~/.hermes/state/rainevo/pending_fusion_write.jsonl` 没增长
  - pending queue 状态卡在 `claim`（= 也没跑 auto_confirm）
  - 大象给主公的汇报里 commit hash 存在但 Rainevo 搜不到对应结论
- **实战背景**（2026-06-16 hermes-agent 4-commit cleanup 收口）：大象收口说"🟡 不主动触发 Rainevo crystallize"——主公追问"Rainevo crystallize 这个没修好吗？"才发现 gates.md 102 行明确 crystallize 是收口闭环硬步骤。补救：crystallize → auto_confirm → retry_pending 三步全跑通，pending 8 → 0。
- **与 Pitfall 50 的对比**：Pitfall 50 = "白虎全链路自驱实施"（实施阶段）；本 Pitfall = "大象收口必须包含 crystallize"（收口阶段）——两者覆盖派工全周期。

## Pitfall 54：Rainevo fusion 管道（auto_confirm + retry_pending）无定时调度，pending 队列堆积（2026-06-16 实战）

- **坑**：`cli crystallize` 只写 `pending_fusion_write.jsonl`（status=`claim`），需要再跑两步：
  1. `python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py auto_confirm` — 本地升级 `claim → confirmed`（**纯本地校验，无 LLM 成本**）
  2. `python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending` — 实际融合 `confirmed → processed`（可能调 LLM）
- **现状**（2026-06-16 调研）：
  - `auto_confirm` / `retry_pending` **没有 cron 调度**（grep `cron/jobs.json` 零结果）
  - 唯一相关 cron `fusion-memory-l1-reindex` (`55 23 * * *`) 只跑 `memory_l1_search.py --reindex`（**重建 L1 索引**，不处理 pending）
  - 后果：pending 队列长期堆积（实战看到 8 条 status=claim，retry=0）
  - 历史 `processed_fusion_write.jsonl` 1118 条是早期手动触发遗留，无定时维护
- **症状**：
  - `pending_fusion_write.jsonl` 持续增长（`wc -l` 越来越大）
  - `processed_fusion_write.jsonl` 长期不增长
  - `python3 -m skills.rainevo.cli recall "<query>"` 召回不到近期结论（pending 没融合就搜不到）
  - 主公问"crystallize 没修好吗"——实际是 fusion 管道缺调度
- **修法**——结构性修复（建议主公拍板后派青龙落地）：
  1. **新增 `cron/no_agent/fusion-pending-drain.sh` 脚本**（no_agent=true，不调 LLM）：
     ```bash
     #!/usr/bin/env bash
     set -uo pipefail
     HERMES_HOME="${HERMES_HOME:-/Users/loyuran/.hermes}"
     PY="$HERMES_HOME/venvs/hermes-runtime/bin/python"
     $PY $HERMES_HOME/skills/rainevo/scripts/memory_consolidation/fusion_write.py auto_confirm
     $PY $HERMES_HOME/skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending
     ```
  2. **新增 Hermes cron** `fusion-pending-drain`（schedule `*/30 * * * *`，每 30 分钟）：
     - 改 `~/.hermes/cron/jobs.json`
     - 字段：id / agentId=xuanwu / payload.kind=noAgentScript / script 指向 wrapper
     - 走 review_gate + commit（按 Pitfall 48 主题拆 commit）
  3. **验收**：`pending_fusion_write.jsonl` 定期清空 + `processed_fusion_write.jsonl` 持续增长
- **临时手动跑**（cron 没加前的兜底，大象发现 pending 堆积时）：
  ```bash
  python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py auto_confirm
  python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py retry_pending
  python3 ~/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py status  # 验证
  ```
- **反例信号**（命中其中任一就要警觉 fusion 缺调度）：
  - `pending_fusion_write.jsonl` wc -l > 0 且 retry=min=max=0
  - `processed_fusion_write.jsonl` 长期没增长
  - 主公召回某结论时 recall 不到
  - crystallize 输出 `"ok": true` 但 recall 搜不到对应 atom
- **状态机参考**（CLAIM-CONFIRM 门禁）：
  - `claim` — 刚 crystallize，待 auto_confirm 升级
  - `confirmed` — 已升级，待 retry_pending 融合
  - `completed` — 已融合，写入 processed
  - `rejected` — 校验失败，丢弃
  - `awaiting_confirmation` — retry_pending 内部状态（still_pending）
- **与 Pitfall 53 的关系**：Pitfall 53 是"必须 crystallize"（写 pending）；本 Pitfall 是"crystallize 之后必须有人 drain"（融合）——两者构成完整闭环，缺一不可。

## Pitfall 55：研究/评估/分析任务，大象直接分析而不派朱雀（2026-06-16 实战）

- **坑**：主公问"研究这两个（ICR + PerfCodeBench）能否提升青蛇的执行力"→ 大象直接 `web_extract` 两个链接 + 自己开始分析 → 主公纠正：**"研究任务应该朱雀把"**。大象在"快速响应"和"正确路由"之间选择了前者，跳过了"先问自己：这是研究还是问答"这道自检。
- **症状**：
  - 主公发"研究 X..."/"评估 Y...能否..."/"分析...和...的区别"
  - 大象秒开 `web_extract` / `web_search` 自己分析
  - 跳过 30 秒自检 #3 —— 回答了"是否需要研究？=是"但没执行"→派朱雀"的后续动作
- **修法**——任何"研究 X / 评估 Y / 分析 Z"类指令，大象的行为顺序：
  1. **先判语义**：属于研究/评估/方案/技术取舍（不是简单问答）→ 立即派朱雀
  2. **即使是"快速评估一下"语气**，如果本质是研究/分析，仍派朱雀。大象不做以下动作：`web_extract` 论文、`web_search` 项目资料、阅读文档原文、自己写分析初稿
  3. **派朱雀前只做**：确认任务属于研究/分析类 → 按 Brief 模板派朱雀（可附已拉取的上文作为 context，但不再继续读材料）
- **关键边界（2026-06-17 个股分析实战补充）**：
  - **「分析 X 个股」≠ 派朱雀**——如果 SF 有标准研报工具（`analysis/stock_report/cli.py`），这是**执行型任务**（跑 CLI 出报告），不是出研究方案。派 L1/L2 subagent 跑 CLI + 给主公摘要即可，**不**派朱雀
  - 派朱雀的判断：「这个任务是否需要选 A/B/C 方案？」「是否需要技术取舍？」「是否需要根因分析？」——只要答案是"否"，就不是派朱雀
  - **但**：跑 CLI 时碰到工具缺陷（模块缺失/数据缺失/接口错误）→ 派 subagent **修工具 + 跑**（不派朱雀出研究方案；详见 Pitfall 47 类比"立即派工修"）
  - **示例**（2026-06-17 688286 敏芯股份实战）：
    - 主公："帮我分析一下688286"
    - 大象：先识别 = 个股分析（执行型，跑 SF 标准研报工具）→ 派青蛇跑 `cli.py 688286.SH`（L1 简单）
    - 跑出 `ModuleNotFoundError: wiki_context` → 不修工具（违反 SOUL 不执行业务）+ 不自己写分析（违反 Pitfall 55）→ 派青蛇 **stub 修复 + 跑 CLI**（仍 L1 简单；stub 临时方案不 commit）
    - 报告出来后给主公**简明摘要 + 风险警示**（不二次研究；标注数据完整度问题）
- **反例信号**（命中其中任一就要警觉，立即停止分析并改派朱雀）：
  - "研究这两个..."/"评估一下...能否..."/"分析...和...的区别"/"比较...和..."/"看看...是否可以..."
  - 大象已经自己在拉 `web_extract` / `web_search` + 开始写分析结论
  - "快速评估一下"后缀（语气词不改变语义类别）
- **实战背景**（2026-06-16 16:40）：主公发"https:...，研究这两个能否提升青蛇的执行力"→ 大象 `web_extract` 了两个链接+开始比对→主公一句"研究任务应该朱雀把"纠正。正确流程应是：识别为研究/评估任务 → 立即派朱雀 → 朱雀出推荐方案+选项 → 主公拍板 → 大象派执行角色落地。本 session 后续的朱雀→主公→青蛇全链路即按此正确流程完成。

## Pitfall 57：hermes CLI 派工 flag 错误（`-z` vs `-q`），chat 子命令只接受 `-q`（2026-06-16 实战）

- **坑**：`hermes --profile <p> chat -z "brief"` 报 `unrecognized arguments: -z`。顶级 `hermes` 命令的 `-z PROMPT` flag 和 `hermes chat` 子命令的 `-q QUERY` flag 是**两套不同命令**的 flag。`chat` 子命令不接受 `-z`。
- **症状**：
  - `hermes --profile zhuque chat -z "..." --yolo --cli` 报 `hermes: error: unrecognized arguments: -z <brief>`
  - 大象按 memory §5 旧版（`hermes --profile p --cli --yolo -z "brief"（-z非-q）`）派工失败
- **正确命令模板**（2026-06-16 实战验证）：
  ```bash
  # brief 写到文件（避免 shell 转义 + 支持多行）
  cat > /tmp/<task>-brief.md <<'BRIEF_EOF'
  ...
  BRIEF_EOF

  # 派工（background + notify_on_complete 模式）
  hermes --profile <p> chat -q "$(cat /tmp/<task>-brief.md)" --yolo --cli -Q 2>&1
  #                                       ^^^                                  ^^^^^
  #                                       query flag                            quiet mode（抑制 banner/spinner/tool previews）
  ```
- **flag 对照表**：
  | 命令 | prompt flag | 说明 |
  |---|---|---|
  | `hermes`（顶级） | `-z PROMPT` | 直接启动一次 LLM 调用，**不进入 chat 模式** |
  | `hermes chat`（子命令） | `-q QUERY --yolo --cli -Q` | single query 模式（非交互）；`-Q` = quiet mode |
  | `hermes chat`（子命令，交互 TUI） | 不带 `-q` | 默认进入 TUI 交互 |
- **修法——派工前 3 步校验**：
  1. brief 写到 `/tmp/<task>-brief.md`（避免 shell 转义 + 支持多行 + 中文）
  2. 用 `-q "$(cat ...)"`（不是 `-z`）
  3. 加 `--cli -Q`（CLI 模式 + quiet 输出，方便 collect final response）
- **memory §5 旧版已修正**（2026-06-16）：从 `-z 非-q` 改为 `-q`。
- **反例信号**（命中其中任一就要警觉 flag 错误）：
  - 大象派工命令含 `chat -z` → 立即改为 `chat -q`
  - 报错 `unrecognized arguments: -z` → flag 用错
  - brief 直接 `-z "..."` 含换行/中文/特殊字符 → 应先写文件再 `-q "$(cat ...)"`
- **实战背景**（2026-06-16 huben-forward 根因复盘派朱雀）：第一次派工用 `chat -z` 报 unrecognized；查 `hermes chat --help` 发现 `-q QUERY`；改 `-q` 派成功，session `proc_64a645a3c0e9` running。教训：`hermes --help` 顶级 vs `hermes <subcommand> --help` 子命令必分别查。

## Pitfall 56：派工前必校验 profile 实际 config，禁凭过期 memory（2026-06-16 实战）

- **坑**：大象按 memory 铁律"玄武 unicom-cloud 不可用→wiki 改派 qinglong"派 qinglong 跑 Haystack 文章 wiki 编译（Wiki 编译/索引 → 玄武范畴）。主公纠正："玄武模型不是改了吗？" → 查 `config.yaml` 发现 6-11 已切 `zai/glm-4.7`+`deepseek-v4-flash` 兜底，memory 停留在 6-15 故障记录上。**玄武一直是 wiki 编译的语义主体**——Pitfall 42（wiki 误派青龙）就是同源问题，区别在于本次是"凭过期 memory 误派"而非"按动作误派"。
- **症状**：
  - 大象在派工 brief 里直接写"派 qinglong"（或其它 profile），未先 `cat ~/.hermes/profiles/<p>/config.yaml`
  - memory 里有 `<profile> 不可用 / 故障 / 已切`等历史记录，但 actual config 已变更
  - 派工 brief 写错 profile → 错路派工 → 主公纠正 → 重派 → 浪费派工 + 浪费 subagent 资源
- **修法——派工前校验 3 步**：
  1. **派工 brief 写"派 <profile>"之前**：先 `cat ~/.hermes/profiles/<p>/config.yaml` 看 `model.default / model.provider / model.fallback_provider / agent.disabled_toolsets`
  2. **对比 AGENTS.md 角色表**：派工的角色是否与"任务语义所属角色"一致？（Wiki 编译/索引/健康度 → 玄武；中等执行 → 青龙；研究/方案 → 朱雀……）
  3. **memory 漂移信号命中**（如下）→ 立即按 actual config 派工，禁止凭 memory 派工
- **memory 漂移信号**（命中其中任一就要警觉）：
  - memory 里写"<profile> 不可用 / 故障 / 已切" 超过 7 天没刷新
  - 涉及 model/provider/fallback 的 memory 表述与任何 `config.yaml` 不一致
  - 主公提到"X 改了" / "X 不是改了吗" → 立即 `cat config.yaml` 校验
  - 同 profile 之前派工失败过，但错误类别是 `Unknown provider` / `401` / `Model not found` → 可能是 model 迁移了
- **修法——brief 模板加段**（派工 brief 必加）：
  ```markdown
  ### 目标 profile config 校验
  - `cat ~/.hermes/profiles/<p>/config.yaml` 输出关键字段：
    - model.default: <X>
    - model.provider: <Y>
    - model.fallback_provider: <Z> / model.fallback_model: <W>
    - agent.disabled_toolsets: [...]
  - 校验结论：<profile 当前可用/不可用，理由>
  - memory 漂移检查：<memory 表述与 actual config 是否一致>
  ```
- **实战背景**（2026-06-16 Haystack wiki 编译）：
  - 大象凭 memory 派 qinglong 跑 wiki 编译（memory："unicom-cloud 不可用 → wiki 改派 qinglong"）
  - 主公纠正"玄武模型不是改了吗"
  - 查 `config.yaml`：玄武当前 `model.default=glm-4.7 / provider=zai / fallback=deepseek-v4-flash`（6-11 切）
  - 错路导致：subagent 多跑 1 次 + 主公额外纠正回合 + memory 漂移未被及时发现
  - 正确流程：派工前 `cat config.yaml` → 玄武当前可用 → 直派玄武
- **与 Pitfall 42 的对比**：
  - Pitfall 42 = "wiki 任务误派青龙"（**改派方向**错——按动作而不是语义派）
  - Pitfall 56 = "派工前没校验 profile config"（**派工前**漏校验——凭过期 memory）
  - 两者都是"玄武语义主体错路"，Pitfall 42 是按动作误派，Pitfall 56 是凭记忆误派
- **与 Pitfall 45 的对比**：
  - Pitfall 45 = "profile primary provider 失败但 fallback 不触发"（**派工后**遇到 provider 不可用）
  - Pitfall 56 = "派工前**主动**校验 profile config"（派工前**主动**校验）
  - 两者互补：Pitfall 45 是被动修法，Pitfall 56 是主动防御
- **不更新 memory 即可**（如 memory 漂移信号命中）→ 派工 brief 里写明"memory 漂移检查：<理由>"，派工后 crystallize 时写"profile config 漂移"作为新发现 → 派朱雀或大象更新 memory

### Pitfall 56a：派青蛇 (qingshe) 必先 curl 27B /health，27B 不可达必降级青龙（2026-06-18 实战新增）

- **坑**：派青蛇跑极小 commit 收口任务（SIGKILL 阻断 commit 后兜底）→ 青蛇依赖本地 27B（http://127.0.0.1:18085）→ 27B 未启时青蛇进程 SIGKILL / launchd hang → 派工浪费。
- **真实案例**（2026-06-18 I-003 dispatcher A-3 fix-up）：派青蛇 commit 时 27B 未启动（dispatcher pre-warm 失败 + SF realtime_quote exit -9 已是间接信号）→ 派青蛇 100% SIGKILL 阻断。
- **修法——派青蛇前 3 步**：
  1. **`curl -sf --max-time 3 http://127.0.0.1:18085/health`**：必须返回 `{"status":"ok"}` 才派青蛇
  2. **27B 不可达** → 派**青龙**（`qinglong` 走 `glm-5.2/zai` + `deepseek-v4-flash/deepseek` fallback，**不**受 Z.AI 401 影响）
  3. **27B 启不来** + 27B 是 SIGKILL 根因（H1b sleep-idle 唤醒期连接不稳）→ 主公授权重启 27B：
     - `launchctl bootstrap gui/501 ~/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist`
     - `launchctl kickstart -k gui/501/com.hermes.localmodel.llama-27b`
     - 等 60-120s（17GB MTP 模型加载）+ 轮询 health
- **大象间接信号**（27B 可能不可达）：
  - dispatcher pre-warm WARN：`WARN: 27B pre-warm failed after 3 tries, proceeding anyway`
  - SF realtime_quote 调失败（exit -9 / HTTP error）
  - SF 任何依赖本地 LLM 的模块失败
- **修法变体**（按 LLM 依赖层级排序）：
  - **青蛇**（27B）→ **青龙**（GLM-5.2/za + deepseek fallback）→ **大象自己收口**（非 LLM 任务如纯 git commit）→ **主公授权重启 27B**（最后兜底）
- **不变量**：
  - 派青蛇前**必** curl 27B /health；不靠 dispatcher pre-warm 间接信号
  - 27B 不可达时**不**派青蛇盲试（100% SIGKILL 浪费）
  - 重启 27B 是高后果操作（30s 不可用 + 显存常驻），**不**擅自执行——主公授权后才派或大象执行
  - SIGKILL 阻断 commit 后派工收口时**优先**青蛇（最简），但**先**验 27B 健康
- **与 Pitfall 56 的对比**：
  - Pitfall 56 = "派工前必校验 profile config"（**config 维度**）
  - **本 Pitfall 56a = "派青蛇前必 curl 27B /health"**（**LLM 端点健康维度**）—— 两者互补覆盖派工前的两个独立检查面
- **实战背景**（2026-06-18 I-003 fix-up 4 派工链路）：
  - 1st 派青龙 chat fix-up → SIGKILL
  - 2nd 派青龙 commit-only → SIGKILL
  - 3rd 计划派青蛇 → 大象**先** curl 27B /health → 空响应 → 27B 未启 → **不**盲派青蛇 → 报主公
  - 4th 主公授权重启 27B（113s 加载完成）→ 派青蛇 commit → **成功**
  - **关键**：第 3 步 curl health 节省了一次必然 SIGKILL 的青蛇派工

## Pitfall 51a：派工后 2 件套发现越界 commit 的 5 步诊断（2026-06-16 实战）

- **坑 1（review_gate 错 commit）**：`scripts/review_gate.sh --uncommitted` **默认只扫 M 状态（modified）文件，不扫 ??（untracked）文件**。如果工作区里有 7+ 个无关的 stale M（如其它主题的 SKILL.md / config.yaml 时间戳）但目标文件是新建的 ??，review_gate 会通过 PASS、但 auto-commit **其它 M 状态文件**而非目标 ??——dispatcher 报"成功"但你的目标文件根本没进 commit。
- **症状**：
  - 派工 brief 要求新建 1 个文件（如 wiki_context.py 完整版）
  - 跑 review_gate 输出 PASS + 1 个 commit hash
  - 大象 2 件套 path 抽查：commit `git show --name-only` 列出的是 SKILL.md / config.yaml 等 stale M，**目标 ?? 文件不在 commit 里**
  - 实测（2026-06-17 SF wiki_context 落地）：派 qinglong 跑 review_gate，输出 `commit fd8f7c90 "auto:docs(skills): update post-rename path references in auto-evolution contract"`——这是 stale M 之一 auto-evolution 的 commit，不是 wiki_context 的 commit
- **修法——bypass review_gate with scoped `git add <files> + git commit`**：
  1. 大象派工 brief 显式说**"不要跑 review_gate / lint / layout / git status 全量"**（避免 subagent 卡在 stale 变更扫描）
  2. brief 给精确 `git add <target_files>` 命令（**绝** `-A` / `.` / `--all`）
  3. brief 给精确 `git commit -m "<msg>"` 命令
  4. subagent 只跑 3 个 git 命令：`git add` + `git commit` + `git log -1` 验证
  5. 大象 2 件套 path 抽查确认 commit 只含目标文件

- **坑 2（派工预算）**：SF 大型实施（写新模块 ~200-500 行 + 单测 ~150-200 行 + 端到端 3 个用例 + commit）**实际需要 3-4 次派工**，不是 1 次：
  1. 派 1：实施主体（常 timeout / max_iterations 卡在 LLM 推理 / 工具调用）
  2. 派 2：补单测 / 端到端（如果派 1 卡在 review_gate 或 LLM 长推理）
  3. 派 3：修小 bug + 端到端（如果有 f-string 之类的 corner case）
  4. 派 4：scoped commit（如果派 1-3 都卡 review_gate stale）
- **症状**（派 1 没完成就派 2 继续时）：
  - subagent 跑了 50+ API call / 600s 满 → dispatcher timeout
  - 留下 partial work（如 wiki_context.py 622 行写完但单测没建）
  - 大象要继续派工补单测 / 端到端 / commit
- **修法——大象派工预算规划**：
  - **大改写 + 单测 + 端到端 + commit 一气呵成** → **预留 3-4 次派工**（不要假设 1 次能完成）
  - 派 1 brief **写明"如果 600s 不够，留 partial work 由大象派工续接"**——避免 subagent 试图一次跑完所有
  - 派 1 / 2 / 3 边界**逐步收窄**：派 1 = 实施主体；派 2 = 补单测 + 端到端 + 修 bug；派 3 = scoped commit
  - 派工 brief 显式说"**禁止跑 review_gate / lint / layout / git status 全量**"——避免 subagent 卡 stale 变更
- **派工后的"续派"模板**（小修复 / scoped commit）：
  - patch 1-3 行 → 跑 pytest → 跑端到端（3-5 条命令）→ scoped `git add <files>` + `git commit`
  - brief **只允许 patch / pytest / cli.py / grep / git add / git commit**——禁止 review_gate / lint / layout
  - 这种"续派"通常 30-120s 完成（5-15 API call）

- **反例信号**（命中其中任一就要警觉 + 立即 bypass review_gate）：
  - dispatcher 报告 "review_gate PASS" + "auto-commit X" 但 brief 要求改 Y → X ≠ Y = review_gate 错 commit
  - `git show <sha> --name-only` 列出 brief 范围外的 stale M（如 SKILL.md / config.yaml）
  - subagent 跑 600s 满但 dispatcher 报 "完成" → 大概率 review_gate 卡 stale
  - 派工 brief 写"跑 review_gate"但工作区有 5+ 个 stale M
  - `git status --short` 满屏 M 和 ??——大改前先清理或显式分主题 commit

- **实战背景**（2026-06-17 SF wiki_context 落地 4 次派工）：
  - 派 1（qinglong，600s timeout / 46 API call）：写完 wiki_context.py 622 行但卡在 review_gate stale 变更扫描
  - 派 2（qinglong 续派，max_iterations 573s / 50 API call）：写完单测 677 行 + 发现 f-string bug，但端到端没跑完
  - 派 3（qinglong 收尾，110s / 7 API call）：修 f-string bug + 跑 3 端到端 + 验证
  - 派 4（qinglong commit，36s / 4 API call）：scoped `git add 3 files + git commit d61dca1c`（明确不跑 review_gate）
  - **4 次派工 = 1 个 commit**，其中前 2 次卡 review_gate stale 是已知可避免的模式
  - **如果派 1 brief 显式说"不要跑 review_gate"**：派 1 一次跑完所有 + commit，可能 2 次完成
- **与 Pitfall 48 的对比**：
  - Pitfall 48 = "遗留 M + runtime 噪声 → 白虎一并审查 + 白虎自驱拆 commit"（白虎多主题 cleanup 模式）
  - Pitfall 58 = "目标 ?? + N 个无关 M → bypass review_gate + 大象 4 派工预算"（大改写 + scoped commit 模式）
  - 两者互补：Pitfall 48 是白虎范畴多主题收口；Pitfall 58 是单目标大改写收口
- **与 Pitfall 41 / 46 的对比**：
  - Pitfall 41 = "派工后 2 件套验证"（**派工后**必跑）
  - Pitfall 46 = "background notify 不可靠"（**派工中**通知）
  - Pitfall 58 = "review_gate 错 commit + 派工预算"（**派工前** brief 防御 + **派工后** bypass 收口）
  - 三者覆盖派工全周期

## Pitfall 59：朱雀 (zhuque) HTTP 429 限速 → 跨 profile 派 qinglong (GLM-5.2) 兜底（2026-06-17 实战）

- **坑**：派 L4 任务给朱雀 (zhuque profile) → `API call failed after 3 retries: HTTP 429: The service may be temporarily overloaded`。**不要**死磕同 profile——`hermes --profile zhuque chat` 反复 3 次都 429 时，继续重试会浪费时间（限速可能持续 5-30 分钟以上）。
- **真实案例**（2026-06-17 technical_forecast 模块方案）：
  - 大象派朱雀 3 次（间隔 8s / 30s / 30s）→ 全部 HTTP 429
  - 根因：zhuque profile 走 fallback GLM-5.2，Z.AI 公共池排队；primary 也不可达
  - **主公决策**：选 A = "派 qinglong (GLM-5.2 直调 API) 出方案，等朱雀恢复后由白虎审阅 / 朱雀复审"
  - 结果：青龙出方案 17K 字 / 366 行，质量验证合格（主公拍板按方案执行）
- **修法——朱雀连续失败 2-3 次后**：
  1. **停止重试**（按 "同类工具错 >=3 次停止重试" 铁律——AGENTS.md 红线 9）
  2. **大象报主公**：明确说 "朱雀 X 次 429，GLM-5.2 fallback 限速持续中" + 根因推测
  3. **给主公 3-4 个选项**：
     - **A. 派 qinglong (GLM-5.2 直调 API) 兜底出方案（推荐）**—— 主公 2026-06-17 决策
     - B. 等朱雀恢复（限速持续则阻塞）
     - C. 大象直接出方案（用大象自己的判断）
     - D. 主公明示其他
  4. **主公选 A 派 qinglong 出方案**后：
     - 派 qinglong brief 显式说 "这是 L4 任务：方案设计，不要写代码 / 不要直接执行"（避免青龙越界去实施）
     - brief 写明 "等朱雀恢复后由白虎审阅 / 朱雀复审"（质量门禁不能省）
     - 后续：朱雀恢复后**派朱雀复审**—— 即使方案已落地，决策质量有 LLM 双重校验
- **角色边界不破**：
  - 朱雀 = 方案/研究专责；fallback 时由 qinglong 临时担纲 = 主公决策（**不是默认行为**）
  - 白虎 = 审查/排查；朱雀恢复后由朱雀复审 = 主公偏好的 "研究质量门禁"
  - **默认仍 L4 派朱雀**；只有朱雀过载 + 主公明确决策才跨 profile 兜底
- **qinglong 兜底 brief 模板加段**（避免青龙越界实施）：
  ```markdown
  ### 任务类型
  - L4 方案设计（不要写代码 / 不要直接执行 / 不要 commit / 不要派执行）
  - 朱雀 (zhuque) 限速，主公决策让你临时担纲方案
  - 方案落地后由白虎审阅 / 朱雀恢复后由朱雀复审
  
  ### 边界
  - 允许：出方案文档（结构 / 算法 / 边界 / 派工下游 brief）
  - 禁止：写代码 / 跑 `python cli.py` / commit / 派执行
  ```
- **反例信号**（命中任一就要警觉 + 给主公选项）：
  - 派朱雀 2 次以上 HTTP 429 / 502 / 503 / 504
  - `hermes --profile zhuque chat` 报 "API call failed after 3 retries"
  - 朱雀模型连续超时（`cat ~/.hermes/profiles/zhuque/config.yaml` 显示 primary / fallback 都不可用）
  - 主公明确决策 "绕过朱雀"
- **与 Pitfall 45 / 47 / 56 的对比**：
  - Pitfall 45 = "profile 内部 primary 失败但 fallback 不触发"（**profile 内**的 provider 切换）
  - Pitfall 47 = "cron 失败 → 派工不分析"（**跨任务**派工模式）
  - Pitfall 56 = "派工前必校验 profile config"（**派工前**校验）
  - Pitfall 59 = "朱雀限速 → 跨 profile 兜底派 qinglong"（**跨 profile** 派工 + 主公决策）—— 4 个 Pitfall 互补覆盖 "派工失败的多种情况"

## Pitfall 60：hermes chat 长任务 stdout 缓冲陷阱（`tail -500` 缓冲到 EOF）（2026-06-17 实战）

- **坑**：`hermes --profile <p> chat -q "$(cat /tmp/brief.md)" --yolo --cli -Q 2>&1 | tail -500` 的 `tail` **会缓冲全部上游输出直到进程 EOF**——hermes chat 长任务期间 0 行输出（看起来像没启动），大象会误判 "任务没跑" 或 "卡死"，甚至 kill 实际在跑的进程。
- **症状**：
  - 大象派 `hermes --profile <p> chat ... | tail -500` 后
  - `process(action='poll')` 显示 "running" + "output_preview: ''"
  - `process(action='log')` 显示 "total_lines: 0"
  - 实际 hermes 已经在跑（pid 在，CPU 有活动），只是输出被 `tail` pipe 住
- **真实案例**（2026-06-17 technical_forecast 派 qinglong 出方案）：
  - 大象派 `hermes --profile qinglong chat ... | tail -500`，84s 0 输出 → 大象误判 "卡死" → kill
  - 改派 `hermes ... > /tmp/qinglong_build.log 2>&1; echo "DONE exit=$?" >> /tmp/qinglong_build.log`
  - 第二次跑 30s 后文件 17K 字节 = 实际有大量输出（青龙的 17K 字方案）
  - 第一次失败不是 hermes 慢，是 `tail` pipe 缓冲
- **修法——hermes chat 长任务必须直接写文件，不用 `tail` / `head` / `grep` 任何 pipe 收尾**：
  ```bash
  # ✅ 正确：直接写文件 + 末尾 echo DONE 标志
  hermes --profile <p> chat -q "$(cat /tmp/<task>.md)" --yolo --cli -Q > /tmp/<task>_out.log 2>&1
  echo "DONE exit=$?" >> /tmp/<task>_out.log
  
  # ❌ 错：tail 缓冲到 EOF（任务期间永远 0 输出）
  hermes --profile <p> chat -q "$(cat /tmp/<task>.md)" --yolo --cli -Q 2>&1 | tail -500
  ```
- **进度判断（不靠 process log，靠文件大小）**：
  - **不信** `process(action='log')` 的 0 lines（被 tail 缓冲）
  - 直接 `ls -la /tmp/<task>_out.log` 看文件大小（持续增长 = 跑中；稳定 = 完成或卡死）
  - 进程退出 + 文件不再增长 = 完成
  - **可加 `wc -c` / `tail -50` 看末尾输出**（但只是末尾，中间内容 buffer 走）
  - **更稳**：`cat /tmp/<task>_out.log | wc -l` 看总行数趋势
- **可推广到所有长时间 CLI 输出**（不只 hermes）：
  - `python script.py | tail -100`（长跑脚本）→ 同样问题
  - `pytest tests/ | tail -20`（测试输出）→ 测试期间看不到结果
  - 解决：直接 `python script.py > /tmp/out.log 2>&1` + 定时看文件大小
- **反例信号**（命中其中任一就要警觉 + 改写文件）**：
  - `hermes --profile chat ... | tail -500` 的 output_preview 长时间 0 行
  - `process(action='log')` total_lines 0 + status=running
  - 任务跑 X 秒但 stdout 缓冲 0 → 几乎肯定是 `tail` / `head` / `grep` pipe 缓冲
  - pid 在 + CPU 活动 + 但输出 = 0（用 `ps -p <pid> -o %cpu,%mem,etime` 验证）
- **与 Pitfall 46 / 58 的对比**：
  - Pitfall 46 = "background notify 不可靠 → 自驱 2 件套"（**通知**层）
  - Pitfall 58 = "review_gate 错 commit + 派工预算"（**派工**层）
  - Pitfall 60 = "stdout 缓冲陷阱"（**输出捕获**层）—— 三者覆盖派工生命周期不同切面
- **实战背景**（2026-06-17 zhuque 派工 17K 方案）：第一次 `tail -500` 卡 84s → kill → 改写文件 → 30s 后 17K 输出。教训：以后所有 hermes chat 长任务必须直接写文件，不再用 `tail` / `head` / `grep` pipe 收尾。

## Pitfall 61：review_gate tier high / 长 diff → macOS OOM (SIGKILL exit -9)（2026-06-17 实战）

- **坑**：`scripts/review_gate.sh` 跑 review 时进程被 SIGKILL（exit -9，signal 9）。**这是 macOS jetsam OOM，不是 review 工具逻辑 bug**——大象/执行角色不应死磕，必须降级。
- **症状**：
  - 跑 `review_gate.sh --tier high`（默认走 codex 深度 review）→ 进程在 review 阶段被 SIGKILL，**无"Auto commit"也无"REFUSED"**——是 review 中途被 OOM 杀
  - OpenCode 跑长 diff（>500 行 / 4+ 文件）→ 同样 SIGKILL
  - 跑 review 时 `log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h` 有输出 → OOM 实证
- **根因**：macOS memory_pressure 命中 jetsam 阈值 + OpenCode/codex review 加载大 diff 内存峰值 > 阈值
- **修法——3 步降级（按顺序）**：
  1. **第一步：低 tier + 单 review**：`scripts/review_gate.sh --tier low --single-review`——避免 high tier 走 codex 深度 review
  2. **第二步：cd 到 .hermes**：`cd /Users/loyuran/.hermes && scripts/review_gate.sh ...`——让 `python3 -m skills.rainevo.cli` 可 import（crystallize 模块依赖）
  3. **第三步：manual commit + 标注**（如果前两步仍 OOM）：
     - `git add <target_files>`（精确 pathspec，**绝** `-A` / `.` / `--all`，参考 Pitfall 48 / 58）
     - `git commit -m "<msg>\n\n[review: opencode tier low PASS; crystallize PASS; manual commit (review_gate SIGKILL on macOS OOM)]"`
- **反例信号**（命中其中任一就要警觉 + 降级）：
  - review_gate 输出 "OpenCode Review: PASSED" + "Crystallize: done" + "Auto commit: REFUSED — no review paths resolved" → pathspec 问题（先 `git add` 再跑 review_gate）
  - review_gate 跑 X 秒后无任何结束输出 + 进程消失（exit -9）→ SIGKILL OOM
  - 跑 `review_gate.sh` 报 "Verdict: PASS" 但 commit 没出现 → crystallize 失败 / commit 阻塞
  - 跑 review 时 `log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h` 有输出 → OOM 实证
- **与 Pitfall 58 的对比**：
  - Pitfall 58 = "review_gate 默认不扫 untracked → M 状态 stale 变更污染 commit"（**路径解析**问题）
  - Pitfall 61 = "review_gate 高 tier / 长 diff → macOS OOM SIGKILL"（**内存**问题）
  - 两者都需"bypass review_gate + manual commit"，但 Pitfall 58 是路径解析错、Pitfall 61 是内存不足
- **与 hermes-cron-ops §8b 的对比**：
  - hermes-cron-ops §8b = "cron 任务的 launchd SIGKILL + 0 字节 run_log"（**cron** 场景，mktemp / wrapper 修法）
  - Pitfall 61 = "review_gate 工具自身的 SIGKILL"（**review** 场景，降级 tier / manual commit 修法）
  - 两者诊断思路相似（看 0 字节 / 看 OOM 证据），但**修法不同**
- **实战背景**（2026-06-17 technical_forecast v2 升级）：
  - 派 qinglong 跑 v2 review_gate → 进程 SIGKILL exit -9（review diff 全在 log，但无 commit 收尾）
  - 大象降级跑：`cd .hermes && review_gate --tier low --single-review` → OpenCode PASS + crystallize ✅ done，但 auto commit REFUSED（no review paths resolved，untracked 文件没扫到）
  - 最终 manual commit `035cce5d` + 标注 review skipped
  - v2 文档 SKILL.md 更新同样走 manual commit `74bd4309`（大象直接 write_file，跨 profile 软保护不触发 default，详见 Pitfall 62）

## Pitfall 62：跨 profile soft guard 阻止 subagent 写其他 profile 的 SKILL.md（2026-06-17 实战）

- **坑**：派 subagent (qinglong profile) 写 `~/.hermes/skills/SupremeFormless/analysis/technical_forecast/SKILL.md`（**default profile 资产**）→ subagent 报 `[patch] Cross-profile write blocked by soft guard` + 0 行写入
- **症状**：
  - subagent 报告"SKILL.md 已更新 + 已 commit"
  - 实际 `git status` / `git diff` 显示 SKILL.md 仍是 v1 版本（**无变化**）
  - subagent 输出末尾："⚠️ File-mutation verifier: 1 file(s) were NOT modified this turn despite any wording above that may suggest otherwise. ... Cross-profile write blocked by soft guard: <path> belongs to Hermes profile 'default', but the agent i…"
- **根因**：hermes 系统的 cross-profile soft guard——当前 agent profile ≠ 文件所属 profile 时拒绝 patch/write_file
- **修法**：
  1. **大象 (default profile) 直接 patch**——`write_file` / `patch` 工具由大象发起，profile 一致（main = default），可写 default 资产
  2. **派对 profile 的 subagent**——如果改动是另一个 profile 的 skill（如 qinglong skill 改动），派 qinglong subagent 而非 default
  3. **不**绕路（不要让大象假装 qinglong 写 default 文件——会污染 commit author，且绕不过 soft guard）
- **大象直接改 default profile 资产的边界**（按 gates.md 第 96 行 + 本 Pitfall 实战）：
  - **SKILL.md / references/ / scripts/ 文档/元规则** → 大象可直接改（自身元规则变更）
  - **业务代码**（cli.py / fetcher.py / forecaster.py / 等） → **不**在大象边界内，**不**直接改；派 subagent 改
  - **SKILL.md 与业务代码混在同 commit** → **拆 commit**（先业务代码 by subagent，再 SKILL.md by 大象），保证 author 归属清晰
- **commit message 区分**：
  - 大象 commit（default / main author）：`docs(technical_forecast): 更新 SKILL.md 到 v2`
  - subagent commit（qinglong / 青龙 author）：`feat(technical_forecast): v2 - 量能+汉明+temp 0.10`
  - 两个独立 commit，便于 path 抽查 + author 归属
- **反例信号**（命中其中任一就要警觉 + 改派/大象直改）：
  - subagent 输出 "Cross-profile write blocked by soft guard"
  - subagent 报"已改 X"但 `git status` / `git diff` 看不到改动
  - 派的 profile ≠ SKILL.md 所属 profile（派 qinglong 改 default 的 SKILL.md = 必拦）
  - v1 → v2 升级场景下，新 SKILL.md 跨过 v1 commit——v2 算法 commit + v2 文档 commit 必须分作者
- **与 `references/cross-profile-write-2026-06-14.md` 对比**：
  - 旧 reference 覆盖"跨 profile 读文件" + 路径策略
  - 本 Pitfall 覆盖"跨 profile **写**文件被拦"——是大象在派工后处理 subagent 失败的关键边界
- **实战背景**（2026-06-17 technical_forecast v2 SKILL.md 更新）：
  - v2 升级 commit `035cce5d` 由 qinglong 跑 review_gate → SKILL.md 更新被 soft guard 拦 → 0 行写入 → subagent 报告"1 file(s) were NOT modified"
  - 大象发现 `git log` / `git show 035cce5d --name-only` 看不到 SKILL.md v2 改动 → 直接 `write_file` 改 + manual commit `74bd4309`（大象 = default = 软保护不触发）
  - v2 升级链路：f141034d (v1) → 035cce5d (v2 算法 by qinglong) → 74bd4309 (v2 文档 by 大象)

## Pitfall 63：`.hermes/skills/` 缺 `__init__.py` → `python3 -m skills.X` ModuleNotFoundError，review_gate crystallize 必踩（2026-06-17 实战）

- **坑**：`/Users/loyuran/.hermes/skills/` 是 5 个 profile 共享的 skill 根目录，但**没有 `__init__.py`** → `python3 -m skills.rainevo.cli` 报 `ModuleNotFoundError: No module named 'skills'`。直接原因：Python 要求 `skills` 必须是 package（`__init__.py` 必须存在）才能从 module path 启动。**间接原因**：SKILL 系统按「namespace package + 入口 sys.path.insert WORKSPACE_ROOT」设计——**模块内部 `import skills.rainevo.scripts.engine` 走得通**（cli.py 顶部自加 `sys.path.insert` workaround），**但 `python3 -m skills.rainevo.cli` 从 module path 启动时不能 resolve `skills`**。
- **症状**（review_gate.sh 跑 crystallize 必踩）：
  - `scripts/review_gate.sh` 跑 `python3 -m skills.rainevo.cli crystallize ...` 报 `ModuleNotFoundError: No module named 'skills'`
  - `Crystallize fallback failed for autoreview_gate-fallback-...` 写到 stderr
  - review_gate 整体 PASS（OpenCode 跑 review 没问题），但 crystallize 步骤必失败 → "commit blocked" 警告
  - 大象 / 执行角色**完全无法用 review_gate 跑 crystallize**，必须 manual commit + 标注
- **修法——3 选 1，按可执行性优先**：
  1. **`cd $WORKSPACE` 前缀给所有 `python3 -m skills.X` 调用**（**实战采用**，2026-06-17 review_gate.sh commit `838a4abd`）：
     - 根因：`python3 -m skills.rainevo.cli` 启动时 cwd 在哪都不重要——因为 `skills/` 没有 `__init__.py`，cwd 在 `.hermes` 时 Python 把 `skills/` 当 namespace package 才能 `import skills`
     - 修法：`cd /Users/loyuran/.hermes && python3 -m skills.rainevo.cli ...`（任何 cwd 都能 resolve）
     - 优点：不改 `skills/` 目录结构（不污染 5 profile 共享的 skills 根）
     - 缺点：每个 `python3 -m skills.X` 调用都要 `cd` 一次
  2. **加 `/Users/loyuran/.hermes/skills/__init__.py`**（**根治**，但有风险）：
     - 根因：让 `skills` 成为真正的 package
     - 修法：`touch /Users/loyuran/.hermes/skills/__init__.py`
     - 优点：彻底解决，所有 `python3 -m skills.X` 都走得通
     - 风险：`skills/` 是 5 profile 共享资产，加 `__init__.py` 可能让 Python 改变 namespace 行为（如某些 subagent 假设 `skills/` 是 implicit namespace package，加 `__init__.py` 后变 explicit package，import 行为可能变化）
     - 验证：加完跑 5 个 profile 的 LLM 启动（main / qinglong / zhuque / xuanwu / baihu）确认无 namespace 报错
  3. **改 SKILL 入口加 `sys.path.insert`**（**模块内部已用**，cli.py 已有）：
     - 不适用 `python3 -m skills.X` 启动场景（subprocess 启动时不执行 cli.py 顶部 import）
     - 仅适用「`from skills.rainevo.scripts.engine import ...` 在 SKILL 内部」场景
- **诊断 3 步**（review_gate 报 crystallize 失败时）：
  1. 看 stderr 是否含 `ModuleNotFoundError: No module named 'skills'`（确认是 namespace 解析问题，不是 LLM 调用失败）
  2. `ls /Users/loyuran/.hermes/skills/__init__.py` 不存在（确认 .hermes/skills/ 缺 __init__.py）
  3. 试 `cd /Users/loyuran/.hermes && python3 -m skills.rainevo.cli --help` 成功（确认 cd $WORKSPACE 修法有效）
- **实战修复**（2026-06-17 review_gate.sh commit `838a4abd`）：
  - `scripts/review_gate.sh` line 517/531 改 `python3 -m skills.rainevo.cli ...` 为 `(cd "$WORKSPACE" && python3 -m skills.rainevo.cli ...)`
  - 验证：`cd /Users/loyuran/.hermes && scripts/review_gate.sh --tier low --single-review` 输出 `Crystallize: done` ✅
  - 之前 5 个 commit (f141034d/035cce5d/74bd4309/65cf9153/bf9f3f80) 的 crystallize 都跑 fallback_raw 而非标准 crystallize——这次修复后从下次 commit 开始 crystallize 标准路径跑通
- **反例信号**（命中其中任一就要警觉 + 应用修法 1）：
  - review_gate 报 `ModuleNotFoundError: No module named 'skills'`
  - `python3 -m skills.rainevo.cli` 任何调用都报 ModuleNotFoundError
  - `ls /Users/loyuran/.hermes/skills/__init__.py` 不存在
  - SKILL 入口脚本顶部有 `sys.path.insert(0, WORKSPACE_ROOT)` workaround（说明设计者知道这个限制但 workaround 只在 import 时有效）
- **修法选择建议**（按「最小破坏 + 立即可用」原则）：
  - **首选修法 1**（`cd $WORKSPACE` 前缀）—— 1 行 patch，立即修，不污染 namespace
  - **不推荐修法 2**（加 `__init__.py`）—— 治本但有 namespace 行为变化风险，**不建议在没完整测试 5 profile 启动的情况下做**
  - **修法 3 不适用**（cli.py 已用，subprocess 启动不执行）
- **修法 1 的具体 patch 模板**（review_gate.sh 适用，其他脚本可类比）：
  ```bash
  # 原
  if python3 -m skills.rainevo.cli crystallize \
    --task "$RAINEVO_TASK" \
    --verdict "$verdict_for_cli" \
    --conclusions "$RAINEVO_CONCLUSIONS" \
    --domain "$RAINEVO_DOMAIN"; then

  # 改
  # cd 到 WORKSPACE 让 `python3 -m skills.rainevo.cli` 能找到 `skills` namespace package
  # (skills/ 没有 __init__.py，必须 cwd 在 .hermes 下才能从 module path 启动)
  if (cd "$WORKSPACE" && python3 -m skills.rainevo.cli crystallize \
    --task "$RAINEVO_TASK" \
    --verdict "$verdict_for_cli" \
    --conclusions "$RAINEVO_CONCLUSIONS" \
    --domain "$RAINEVO_DOMAIN"); then
  ```
- **与其他 Pitfall 的对比**：
  - Pitfall 58 = "review_gate 默认不扫 untracked → M 状态 stale 变更污染 commit"（**路径解析**层）
  - Pitfall 61 = "review_gate tier high / 长 diff → macOS OOM SIGKILL"（**内存**层）
  - Pitfall 63 = "`.hermes/skills/` 缺 `__init__.py` → `python3 -m skills.X` ModuleNotFoundError"（**Python module path**层）
  - 三者覆盖 review_gate 失败的三种根因层（路径 / 内存 / module path）
- **实战背景**（2026-06-17 review_gate 修复闭环）：
  - 5 个 SF commit (f141034d/035cce5d/74bd4309/65cf9153/bf9f3f80) 的 crystallize 全部走 fallback_raw（不是标准 crystallize）——因为 review_gate 跑 `python3 -m skills.rainevo.cli` 必报 ModuleNotFoundError
  - 大象发现根因（`.hermes/skills/` 缺 `__init__.py`）后用修法 1 patch review_gate.sh → commit `838a4abd` → 验证 `Crystallize: done` ✅
  - 下次 SF 任何 commit 走 review_gate 时，crystallize 标准路径第一次跑通
  - 升级点：5 个 profile 启动 / LLM 内部 import / cross-profile import 仍可能踩同类 namespace 解析问题——派朱雀出「profile 启动 / module 解析健康检查」方案（不主推，main 是 namespace 解析不是主路径）

## Pitfall 64：立项 → 朱雀方案 → 青龙执行 → 大象验收 派工链完整模板（2026-06-17 I-001 形态选股 SIGKILL 实战）

- **坑**：主公触发"incident → 立项"流程时，大象已默认走"立项 → 派朱雀 → 派青龙 → 大象 2 件套验收"链路，但**没有显式的 4 段模板**，每段都靠大象临时拼装 → 容易漏段（如漏 fresh verification、漏 path 抽查、漏 retry 块边界）或风格漂移（如朱雀 brief 没显式写"只给建议不执行"、青龙 brief 没显式列陷阱）。
- **实战背景**（2026-06-17 19:13 ~ 19:46）：主公"立项" → 大象立项登记 19:14 → 派朱雀 19:14~19:40（PLAN_READY 26min）→ 派青龙 19:43~19:46（4 模块 + 2 commit + review_gate PASS，3min）→ 大象 2 件套验收。**全程 33 分钟**。可作为标杆链路的完整范本。
- **完整派工链 4 段（每段都有不变量）**：
  1. **大象 立项登记**（5 min）：
     - **五段式立项文档**（可复用模板，写到 `~/.hermes/incidents/<YYYY-MM-DD-I<NNN>-<short-name>.md`）：
       1. **一句话结论**（状态行 + 严重度 P0/P1/P2）
       2. **事实链**（表格 + 原始 log/output 摘录 + 时间戳）
       3. **已排除假设**（带证据 + 反驳）
       4. **待评估假设**（优先级排序 + 每条验证方法）
       5. **派工 Brief 草稿**（目标 profile + 入口命令草稿）
       6. **大象自检**（不执行、仅汇总证据）
       7. **下一步选项 A/B/C**（主公决策）
     - **不变量**：不写代码、不跑业务脚本；不预先 commit；不预设根因；末尾给主公 A/B/C 决策（不直接派）
  2. **派朱雀**（20-40 min）：
     - **入口**：`hermes --profile zhuque chat -q "$(cat /tmp/zhuque_brief_<task>.md)" --yolo --cli -Q`
     - **brief 必含 9 段**（按朱雀能一次到位产出方案为目标）：
       - 任务定位（朱雀只研究不执行）
       - 背景（事实摘要 + 关联文档指针）
       - **用户约束（必填）**：从 memory / user profile 收集主公已知偏好作为硬约束，参考 Brief 模板 §用户约束（朱雀派工必填）。**必须**显式列出会改变推荐优先级的偏好（如"主公偏好本地 > 零代码修改"）
       - 关键证据（已采集、可直接读文件验证）
       - 已排除假设（带证据）
       - 待评估假设（带优先级）
       - 需交付的输出（**4 项**：根因 + A/B/C 方案 + 验证设计 + 派青龙清单）
       - 不变量（**5 项**：朱雀不执行/可验证/可回滚/低风险/不假设 100% 修复）
       - 输出位置 + 末行 `PLAN_READY` 标志
     - **朱雀会主动纠正 brief**（实战确认）：曾纠正过"捕获 SIGKILL 不可行（只能 SIGTERM）" + "已排除 OOM 证据不严密"两点。**brief 写得越准，朱雀纠错越少**。
     - **不变量**：朱雀不改文件、不 commit、不派执行；朱雀方案默认按 `rules/routing.md` 落地（主公 2026-06-15 选 A）
  3. **派青龙**（5-15 min 实施 + review_gate + commit）：
     - **入口**：`hermes --profile qinglong chat -q "$(cat /tmp/qinglong_brief_<task>.md)" --yolo --cli -Q`
     - **brief 必含 6 段**：
       - 派工决策（主公已确认的 A/B 选项，朱雀方案 A/B/C 中选哪个）
       - 模块清单（每模块：文件路径/改法/验证/回滚）
       - 关键陷阱（**派工必标**：跨 profile 兼容/资源清理/推广边界/单位/版本兼容等）
       - 收口要求（review_gate + commit + 汇报）
       - 派工边界（**必写**：可做 / 不可做 / 允许改动路径 / 禁止改动路径）
       - 输出格式（commit hash + 验证结果 + 遗留事项 + 下一步建议）
     - **青龙会顺手修 brief 之外的相邻坑**（实战确认）：I-001 中青龙在主 brief 之外多 commit `55b4f8ae` 修 silent 误报（命中 `hermes-cron-ops` 坑 12）。**这是优点不是越界**——相邻坑的批量收口更高效。**大象 2 件套 path 抽查要包含这些顺手 commit**（按 Pitfall 41）。
     - **不变量**：青龙不越界到主 brief 范围外的高后果操作；青龙不调大象代 commit（按 Pitfall 41 + 49）
  4. **大象 2 件套验收**（1-2 min）：
     - **件套 1 角色汇报**（青龙回传）：commit hash + 主题 + 文件数 + tier（low/medium/high）+ verdict（PASS/FAIL/WARN）
     - **件套 2 path 抽查**（大象跑）：
       - `git show <sha> --stat --name-only` × N commits
       - 对账 brief 允许/禁止路径
       - 列 `actual_changed_files` / `outside_allowed` / `hit_forbidden`
       - 任一 commit 差集/交集非空 → 标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`
     - **大象不重新跑 review_gate**（已由青龙跑过；按 Pitfall 49）
     - **大象不 amend / reword 青龙 commit**（按 Pitfall 49）
     - **验收后向主公汇报**：状态行 + 关键数字 + 验收通过项 + 遗留/下一步
- **总时长参考**（I-001 实战）：立项 5min + 朱雀 26min + 青龙 3min + 大象验收 1min ≈ **35min 端到端**
- **可压缩环节**（如时间紧）：
  - 朱雀 26min 是因为朱雀主动读 evidence + 出 286 行方案——可缩短 brief 长度（如只列路径+输出位置，朱雀自己读文件），但**不**能省根因排序
  - 青龙 3min 是因为批量 mktemp 改动机械——如只 1-2 文件可压缩到 1min
  - **不可省**：立项登记 / 朱雀 4 项输出 / 青龙陷阱段 / 大象 2 件套
- **完整实战范本**：`hermes-cron-ops/references/incidents-2026-06-17-I001-pattern-selector-sigkill.md`（五段式立项文档 / 朱雀 brief 8 段 / 青龙 brief 6 段 / 大象验收 4 步）
- **与已有 Pitfall 的关系**：
  - Pitfall 47 = "cron 失败 → 派工不分析"（**派工入口**层：不分析直接派）
  - Pitfall 55 = "研究/分析任务派朱雀不直分析"（**研究路由**层）
  - Pitfall 41 + 49 = "派工后 2 件套 + 白虎自驱 commit"（**验收/commit 归属**层）
  - **本 Pitfall 64 = "立项 派工链完整模板"**（**链式治理**层）——4 段模板 + 4 段不变量 + 总时长参考 + 与已有 Pitfall 的关系
- **反例信号**（命中其一就要警觉 + 检查派工链是否漏段）：
  - 大象没建立项文档就派朱雀（漏"立项登记"）
  - 朱雀 brief 没列"不变量"段（漏"5 项不变量"）
  - 青龙 brief 没列"陷阱"段（漏"派工必标陷阱"）
  - 大象派工后没跑 2 件套（漏"path 抽查"）
  - 立项 → 派执行中间没经过朱雀（漏"朱雀方案"——除非主公明确"直接做"）
  - 朱雀方案落地后没等主公确认就派青龙（漏"主公决策 A/B/C"——除非主公 2026-06-15 选 A 默认落地）
- **立项 crystallize 收口**（按主公 2026-06-15 决策"每次任务无论成败都结晶"倾向）：
  - 立项闭环时按 `rules/gates.md` 第 102 行跑 Rainevo crystallize：domain=`infra`（基础设施/cron）
  - 总结教训到 `references/incidents-<YYYY-MM-DD>-<incident-id>.md` 形式（参考本 I-001 案例）
  - 复杂教训额外 patch `hermes-cron-ops` 坑（如 I-001 patch 坑 8a/8b/13/14）
  - 主公若明示不 crystallize（如"先观察一周再说"）→ 听主公，跳过 crystallize 步骤


## 按需引用

只在需要时读取：

| 需要 | 文件 |
|---|---|
| 白虎边界与小修 pitfall | `references/baihu-small-repair-pitfalls-2026-06-14.md` |
| 白虎自驱 commit 边界 + 实战案例 + 派 Brief 模板（2026-06-16） | `references/baihu-commit-autonomous-2026-06-16.md` |
| 朱雀方案默认落地边界 | `references/zhuque-plan-direct-landing-2026-06-15.md` |
| 派工失败历史坑（含 2 件套、wiki 误派、provider fallback、jobs.json 卫生、后台通知延迟） | `references/dispatch-pitfalls-2026-06-14.md` |
| 派工载体选择细节 | `references/dispatch-carrier-decision.md` |
| dispatcher 用法 | `references/dispatcher-usage-2026-06-14.md` |
| 跨 profile 写文件 | `references/cross-profile-write-2026-06-14.md` |
| Cron 静默失败与一致性巡检 | `references/cron-silent-failure-2026-06-15.md`, `references/cron-consistency-checker.md` |
| no_agent runtime 治理（独立 venv + 11 wrapper + preflight + checker F） | `references/no_agent_runtime_governance-2026-06-15.md` |
| provider fallback | `references/google-gemini-provider.md` |
| profile config schema | `references/profile-config-schema-2026-06-14.md` |
| 历史完整展开归档 | `references/routing-brain-expanded-archive-2026-06-15.md` |
| jobs.json 提交卫生工具（文本级 patch 模板） | `scripts/safe_jobs_json_patch.py` |
| Rainevo crystallize 完整流程（crystallize + auto_confirm + retry_pending 状态机 + fusion 管道缺调度修复） | `references/rainevo-crystallize-pipeline-2026-06-16.md` |
| gitignore `**` 否定模式父目录约束（`/profiles/**` 阻止 negate 生效的正确写法） | `references/gitignore-negation-parent-directory-constraint.md` |
| qingshe-self-check 轻量门禁落地案例（朱雀→主公→青蛇全链路） | `references/qingshe-self-check-implementation-2026-06-16.md` |
| memory 管理教训：memory tool replace 整条替换陷阱 / 仅 verified 事实写 memory / 大改派朱雀方案 | `references/memory-management-patterns-2026-06-16.md` |
| huben-forward CDP 浏览器通道模式（端口 9230 + 连接常驻浏览器/主公指令可绕过"先朱雀后选项"） | `references/huben-cdp-browser-channel-2026-06-16.md` |
| review_gate.sh auto-commit pathspec 修复（逗号转空格 normalization + 正确工作流 + 验证信号） | `references/review-gate-auto-commit-pathspec-2026-06-16.md` |
| 子代理多 commit 任务被 max_iterations 截断 → 大象接手收口（2026-06-16 实战 x2，1-2 commit 派子代理，3+ 拆批或自己收） | `references/subagent-multi-commit-interruption-2026-06-16.md` |
| 派工前 profile config 校验（必 cat `~/.hermes/profiles/<p>/config.yaml`，禁凭过期 memory）+ 实战案例（6-16 错派 qinglong 跑 wiki 编译） | `references/dispatch-profile-freshness-check-2026-06-16.md` |
| 派工中玄武 deepseek override 实战 2（`--provider`/`--model` 必须配对 / fallback 不自动级联）+ smoke test 验证模板 | `references/dispatch-profile-freshness-check-2026-06-16.md` §实战 2 |
| 代庖朱雀小决策模式（已知方案 + 3 选 1 + 主公已接受过代庖 + 非元规则 → 大象自标"朱雀建议"标签）+ 3 次实战接受 | `references/zhuque-deputy-small-decisions-2026-06-16.md` |
| 朱雀 (zhuque) HTTP 429 限速 → 跨 profile 派 qinglong (GLM-5.2) 兜底（2026-06-17 实战，含 brief 模板 + 角色边界） | 本文件 § Pitfall 59 |
| hermes chat 长任务 stdout 缓冲陷阱（`tail -500` 缓冲到 EOF；必须直接写文件，2026-06-17 实战） | 本文件 § Pitfall 60 |
| review_gate tier high / 长 diff → macOS OOM (SIGKILL exit -9)（3 步降级 + manual commit 收口，2026-06-17 实战） | 本文件 § Pitfall 61 |
| 跨 profile soft guard 阻止 subagent 写其他 profile 的 SKILL.md（qinglong 拦 default；大象可直接改 default，2026-06-17 实战） | 本文件 § Pitfall 62 |
| 派工后 2 件套发现越界 commit 的 5 步诊断（dispatcher self-audit 不可信，2026-06-16 实战） | 本文件 § Pitfall 51a |
| 派工完成后发现阻塞项 → 先派朱雀后给 A/B/C（2026-06-16 实战） | 本文件 § Pitfall 51b |
| `.hermes/skills/` 缺 `__init__.py` → `python3 -m skills.X` ModuleNotFoundError（review_gate crystallize 必踩，2026-06-17 实战） | 本文件 § Pitfall 63 |
| 立案 → 朱雀方案 → 青龙执行 → 大象验收 派工链完整模板（2026-06-17 I-001 实战） | 本文件 § Pitfall 64 |
| Gbrain 本地 Embedding 基础设施踩坑（LLAMA_API_KEY 环境变量覆盖 --api-key、gbrain auto-launch 继承 env、切换后端完整工作流） | `references/gbrain-embed-bootstrap-known-issues.md` |
| delegate_task 600s 超时卡在 commit 步骤 → 文件已改未 commit 恢复模式（2026-06-17 68f17d30 二次重构实战） | 本文件 § Pitfall 65 |
| 大象收口汇报"X 建议"标签的 X 必须 = 实际执行角色，禁止代笔"朱雀建议"（2026-06-17 实战 + 主公两次纠正） | 本文件 § Pitfall 66 |
## Pitfall 70：派工 Brief 传参用 heredoc 嵌 `$()` 必爆 bash EOF → 必须先写文件再 `$(cat <path>)`（2026-06-19 实战新增）

- **坑**：`hermes --profile <p> chat -q "$(cat <<'BRIEF' ... BRIEF)"` 的嵌套组合（heredoc + command substitution）在 bash 解析阶段爆 `bash: unexpected EOF while looking for matching ')'` 或 `bash: unexpected end of file`。**dispatcher 完全没启动**（无 stdout / 立即 exit code 2），大象看到 "Background process started" 但实际**派工从未发生**。
- **症状**：
  - `terminal(background=true)` 返回 `Background process started` + `exit_code=0`（wrapper 成功）
  - 实际派工命令**立即**返回非 0（exit code 2 = bash 解析错）
  - `process(action='poll')` 立即 status=completed / exit_code=2
  - 输出尾部含 `bash: unexpected EOF while looking for matching ')'` 或 `bash: unexpected end of file`
  - 主公可能数小时才发现 "朱雀没跑"
- **真实案例**（2026-06-19 止损 sweep 派 zhuque 实战）：
  - 大象派 zhuque 第一次：`hermes --profile zhuque chat -q "$(cat <<'BRIEF' ... BRIEF)" --yolo` 嵌了 heredoc
  - 派工命令 exit code 2 + 输出尾部 `bash: unexpected EOF while looking for matching ')'`
  - 修法：`write_file` 写 brief 到 `/tmp/stop_loss_brief.md` → `hermes --profile zhuque chat -q "$(cat /tmp/stop_loss_brief.md)" --yolo` → 成功
- **根因机理**：
  - bash 的 command substitution `$()` 与 heredoc `<<'BRIEF'` 在嵌套时**容易错配**——尤其是 brief 体内含 `)`、单引号、反引号、美元符号、中文时
  - bash 4.x 之后对嵌套更严格，heredoc body 内出现 `)` 会让 `$()` 提前闭合
  - `<<'BRIEF'`（带引号）的目的是禁止 body 内变量展开，但**不**防 `)` / 嵌套语法错
  - 错用后 bash 在解析阶段就退出，**dispatcher wrapper 都没启动**，只看到 "Background process started" 是 wrapper 层的伪成功
- **修法——Brief 必须先写文件再读，3 步固定**：
  1. **`write_file` 写 brief** 到 `/tmp/<task>-brief.md`（避免任何 shell 转义/嵌套问题）
     ```python
     write_file(path="/tmp/<task>-brief.md", content="<完整 brief>")
     ```
  2. **派工命令**用 `$(cat <file>)`（**纯** command substitution，无 heredoc）：
     ```bash
     hermes --profile <p> chat -q "$(cat /tmp/<task>-brief.md)" --yolo --cli -Q
     ```
  3. **写完立即 cat 验证**（防御性，~3 秒）：
     ```bash
     head -3 /tmp/<task>-brief.md && wc -l /tmp/<task>-brief.md
     ```
- **反例信号**（命中其一就要警觉 + 改用 file 模式）：
  - 派工命令含 `chat -q "$(cat <<'BRIEF' ... BRIEF)"` 或 `<<EOF` 嵌套
  - 派工命令含 `heredoc` + `$()` 同时出现
  - brief 体超过 5 行（多行 + 嵌套 + 容易爆）
  - brief 体含 `)`、反引号、shell 特殊字符
  - 派工输出尾部含 `bash: unexpected EOF` / `syntax error: unexpected end of file`
  - `process(action='poll')` 立即 status=completed / exit_code=2（**不要**只信 wrapper 层的 "Background process started"）
- **不变量**：
  - **Brief 必先写文件**（`write_file` 工具），不直接用 `cat <<EOF` 嵌到派工命令里
  - 派工命令的 brief 来源只能是 `$(cat <file>)` 形式（纯 command substitution）
  - 写完 brief 必 `head` / `wc -l` 验证（不靠 write_file 工具自报）
  - 派工后必看 `process(action='poll')` 的实际 exit_code（不靠 wrapper 层的 "Background process started" 伪成功）
- **与已有 Pitfall 的对比**：
  - **Pitfall 57** = "hermes CLI 派工 flag 错误（`-z` vs `-q`）"（**flag 维度**）—— 本 Pitfall 是 **brief 传参**维度
  - **Pitfall 60** = "hermes chat 长任务 stdout 缓冲陷阱"（**输出捕获**层）—— 本 Pitfall 是**输入组装**层
  - **Pitfall 65** = "delegate_task 600s 超时卡在 commit 步骤"（**subagent 端**）—— 本 Pitfall 是**bash 端**解析错
  - 三 Pitfall 互补覆盖派工命令生命周期的不同切面（flag / 输入组装 / 输出捕获 / subagent 端）
- **实战背景**（2026-06-19 止损 sweep 派 zhuque）：
  - 大象 brief 含多行 markdown + 中文 + `)` + 嵌套引号
  - 派工：`hermes --profile zhuque chat -q "$(cat <<'BRIEF' ...)"` 嵌 heredoc
  - bash 立即 exit code 2，输出尾部 `bash: unexpected EOF while looking for matching ')'`
  - 大象改用 `write_file` 写 `/tmp/stop_loss_brief.md` → `$(cat /tmp/stop_loss_brief.md)` → 派工成功
  - 浪费 ~3 min（第二次派工前才发现 wrapper 伪成功）

| 派工 Brief 传参用 heredoc 嵌 `$()` 必爆 bash EOF → 必须先写文件再 `$(cat <path>)`（2026-06-19 实战） | 本文件 § Pitfall 70 |

## Pitfall 71：Brief 写脚本含 token 必用 `***` 占位符 → markdown 截断 sed/heredoc → 必须 Python 脚本 + 运行期 .replace（2026-06-19 实战新增）

- **坑**：大象写派工 brief 时，brief 体里要包含"修改某个含 `$API_KEY_VALUE` / `*** 的 sed 命令"——大象本能用 `***` 或类似字符代替 token 字面（怕泄露）。但 markdown 渲染把 `*** token` 解析为粗体+斜体的开始标记，**截断该行**——sed 命令在 markdown 渲染后变成 `sed -i '' 's|pattern|*** <BREAK>`，bash 解析直接报 `syntax error`。派工后 27B 拿到截断的 brief 完全跑不动。
- **症状**：
  - 大象 `write_file` brief 含 `***` 占位
  - `read_file` 读出来发现 `***` 之后整行被截断
  - 派工后 27B 报 `bash: syntax error: unexpected end of file`
  - 或 sed 命令缺闭合引号直接报 `unterminated 's' command`
- **真实案例**（2026-06-19 review_gate 修复 brief 实战）：
  - 大象 brief 用 `***` 占 token 隐藏 GLM review.sh header 里的 `*** 4 次写 brief，4 次都被 markdown 截断
  - 最后用 Python 脚本（brief 中含完整 python 脚本）+ `new_template.replace('***, '$API_KEY_VALUE')` 在 python 运行期替换 → 完美解决
- **修法——3 选 1**：
  1. **Python 脚本 + 运行期 .replace**（**实战采用**）：
     ```python
     # brief 里的 Python 脚本
     old = '-H "x-api-key: $API_KEY_VALUE" \\'
     new_template = '-H "Authorization: Bearer *** \\'  # 写入时字面包含 ***
     new = new_template.replace('***', '$API_KEY_VALUE')  # 运行期替换
     ```
     优点：brief 文件里含 `***`（无 markdown 截断），python 替换为真实 `$API_KEY_VALUE` 字面，bash 执行时 bash 展开为真实 token
  2. **完全不用占位符，直接写 `$API_KEY_VALUE` 字面**（推荐）：
     ```bash
     sed -i '' 's|x-api-key: \$API_KEY_VALUE|Authorization: Bearer *** scripts/glm_review.sh
     ```
     sed search 部分用 `\$` 转义避免 bash 展开 $API_KEY_VALUE；replace 部分保持字面 `$API_K...bash 不会在 sed 操作时展开
     优点：最直接，无 placeholder 风险
  3. **dquote 嵌单引号 + 多次 escape**（不推荐，容易错）：
     ```bash
     sed -i '' 's|x-api-key: '"'"'\$API_KEY_VALUE'"'"'|Authorization: Bearer *** shell 嵌套引号复杂，易错
     ```
- **不变量**：
  - 写 brief 含 token / `$VAR` 引用时，**绝**不 用 `***` 或 `XXX` 或 `<token>` 等占位符
  - 直接用字面 `$VAR` 即可——bash 不会在 sed/python 操作时展开，bash 执行脚本时才会展开
  - 如必须用占位符（避免 token 在 brief 里裸跑），用 `.replace('***', '$VAR')` 在运行期替换
  - **写完 brief 必 `head` / `read_file` 验证**：`head -50 /tmp/<task>-brief.md | grep -n '***'` → 出现就改
- **反例信号**（命中其一就要警觉 + 改用字面 `$VAR`）：
  - brief 文件含 `***` 字符（不论是否被 markdown 截断）
  - sed / heredoc 命令末尾是 `*** bash 解析必爆
  - 派工后 27B 报 `bash: syntax error` / `unterminated` / `unexpected EOF`
  - brief 文件 read 出来发现 `***` 后整行消失
- **与已有 Pitfall 对比**：
  - Pitfall 70 = "Brief heredoc 嵌 `$()` 必爆 bash EOF"（**shell 嵌套语法**层）
  - Pitfall 71（本 Pitfall）= "Brief 用 `***` 占位 → markdown 截断 sed"（**markdown 渲染**层）
  - 两 Pitfall 互补：Pitfall 70 是 shell 解析层；Pitfall 71 是 markdown 渲染层
- **实战背景**（2026-06-19 review_gate 修复 brief）：
  - 大象 brief 4 次重写都用 `***` 占位 → 4 次都被截断
  - 浪费 ~5 min（每次重写 + read_file 验证 + 写 brief）
  - 最终改用 Python 脚本（brief 内含完整 python） + `new_template.replace('***, '$API_KEY_VALUE')` → 1 次过
  - 教训：以后写 brief 含脚本命令，**直接用字面 `$VAR`**，**绝**不 用 `***` 占位

## Pitfall 72：改 review_gate / 鉴权/凭证类工具的派工必加 sentinel detection 步骤（2026-06-19 实战新增）

- **坑**：派 27B 修 review_gate 工具（GLM 422 + Codex 401）时，brief 写"加 `env -u CODEX_API_KEY` 隔离"——但**不**告诉 27B 检查 `CODEX_API_KEY` 是否真实 key（用户 API key）vs sentinel（`codex-app-server` placeholder）。如果 27B 无条件 `env -u`，**会误伤真实 key 环境**（CI / API-key-only 部署）。
- **真实案例**（2026-06-19 Codex 401 修复）：
  - 27B 跑完发现无条件 `env -u CODEX_API_KEY` 误伤真实 key → 主动改为**条件式 sentinel stripping**（`if [[ "$CODEX_API_KEY" == "codex-app-server" ]]; then unset CODEX_API_KEY; fi`）
  - 这个偏离 brief 字面但**严格更优**——保留真实 key 兼容 CI
- **修法——派工前 brief 显式列 sentinel / placeholder 模式**：
  ```markdown
  ### Sentinel 探测（先做再改）
  - 检查 `CODEX_API_KEY` 实际值：是真实 key（`sk-xxx...`）还是 sentinel（`***` / `codex-app-server`）？
  - 仅 strip sentinel；不 strip 真实 key（避免误伤 CI/API-key-only 部署）
  - 条件式：`if [[ "$CODEX_API_KEY" == "<sentinel_value>" ]]; then unset CODEX_API_KEY; fi`
  ```
- **3 类高后果改动 brief 必加"防误伤"段**：
  1. **鉴权/凭证/认证类**（review_gate / oauth / token / api_key）：
     - 加 sentinel detection
     - 加"仅 strip sentinel，不动真实 key"
  2. **路径类**（CRITICAL_PATH / default_path / fallback_path）：
     - 加"区分用户 path vs system path"
     - 加"preserve user override"
  3. **配置类**（default_model / fallback_provider / timeout）：
     - 加"区分 user config vs system default"
     - 加"preserve user explicit value"
- **与 Pitfall 62 对比**：
  - Pitfall 62 = "跨 profile soft guard 阻止 subagent 写其他 profile 的 SKILL.md"（**文件边界**层）
  - Pitfall 72（本 Pitfall）= "改鉴权工具的派工必加 sentinel detection"（**误伤防御**层）
  - 两者都涉及 subagent 越界但**方向不同**：Pitfall 62 是 subagent 越界写（被拦）；Pitfall 72 是 subagent 改工具时可能误伤（防御）
- **实战背景**（2026-06-19 review_gate 修复）：
  - 大象 brief 写"无条件 `env -u CODEX_API_KEY`" → 27B 主动改条件式 → 避免 CI 误伤
  - 浪费 ~3 min（重写 brief 解释 sentinel 探测）
  - 教训：以后改鉴权/凭证/配置类工具，brief 必加"sentinel detection"段

