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

> **2026-06-21 角色合并（物理合并）**：原「青蛇 `qingshe`」已物理合并进「白虎 `baihu`」，`profiles/qingshe/` 目录已删除。白虎单一 `baihu` profile，模型配置以 `profiles/baihu/config.yaml` 为准（2026-07-03 起改为 qwen27b 本地主模型 + kimi-k2.7-code opencode-go fallback）。白虎同时承担审查与原青蛇的 L1 执行职责，不再切换 profile。`agentId` 统一为 `baihu`。本文中历史案例/Pitfall 仍保留「青蛇」字样作为档案，但**派工角色**一律理解为白虎；下文「派 青蛇」均指「派白虎做 L1 简单执行」。

> ⚠️ **模型配置硬编码陷阱**：本 skill 曾多次硬编码白虎模型名（deepseek-v4-flash → kimi-k2.7-code → qwen27b），每次主公修改 config 后即漂移。2026-07-03 起不再在 skill 中写死具体模型名，改以 `profiles/baihu/config.yaml` 为准。如需引用，派工前 `cat profiles/baihu/config.yaml` 读取当前值。

## 派工 Brief 模板（2026-06-20 落地）

派工前必选对模板，按目标 profile 加载：

- **修复 brief**（派 青蛇/青龙/玄武 做 bug 修复 / cron 错误修复）→ `templates/fix_brief.md`
- **研究 brief**（派 朱雀 做根因研究 / 跨模块方案设计 / 技术取舍）→ `templates/zhuque_research_brief.md`（**2026-06-20 新增**）
- **9 字段结构化 brief**（执行类任务，scope 清晰、路径可枚举）→ `templates/brief.md` + `scripts/render_brief.py`（**2026-06-20 新增** [TODO: templates/brief.md not found]） [TODO: render_brief.py not found]

派工前推荐使用 CodeBase Memory MCP 快速了解目标模块结构，降低派工失误。

> **2026-07-07 验证**：`~/.hermes` 已完成索引（73,567 节点 / 146,534 边），所有 MCP 工具查询亚毫秒级。完整方案见 `skill://devops/codebase-memory-mcp/references/hermes-integration-deliverable-2026-07-07.md`。

```bash
# 推荐：派工前代码理解（1s 内完成，不阻塞）
codebase-memory-mcp cli get_architecture '{"project":"Users-loyuruan-.hermes"}'
codebase-memory-mcp cli trace_path '{"project":"Users-loyuruan-.hermes","function_name":"target_fn","depth":3}'
codebase-memory-mcp cli search_code '{"project":"Users-loyuruan-.hermes","pattern":"search_term"}'
```

**推荐级别**：L3 困难任务（跨模块 / 目标模块不熟悉 / brief 边界不清）**推荐使用**，非可选。L1-L2 简单任务按需使用。0 token 消耗，不增加 LLM 成本。

工具选择决策矩阵见 `skills/software-development/code-intelligence/SKILL.md`。

派工命令固定模式（避免 auto-evolution skill Pitfall 6-19 反复踩）：

```bash
hermes --profile <profile> chat -q "$(cat /tmp/<brief_filename>.md)" --yolo
```

要点（违反任何一条都会复盘踩坑）：

- brief 写到 `/tmp/<brief>.md`，**不**用 heredoc 嵌 `$(...)`（auto-evolution skill 已记录：nested double-quote + `<<'EOF'` 触发 bash parse error）
- brief 内**不**含 `***` placeholder（markdown 渲染会把 `***` 当粗斜体开始，截断嵌入的 shell 命令）
- 用 `terminal(background=true) + notify_on_complete=true` 跑（auto-evolution skill 派工载体）
- **OAuth profile 后台派工不可靠**（2026-06-28 验证）：用 `openai-codex` 等 OAuth 认证的 profile（如朱雀）时，`terminal(background=true)` 会静默失败（进程消失无输出），`terminal` foreground 也因长任务 >10min 超时。替代方案：改用 `delegate_task` 派工——child agent 继承 parent 认证上下文，兼容 OAuth 认证。实测朱雀(gpt-5.5)研究任务：terminal 后台无声消失 / 前台 10min 超时 vs `delegate_task` 2.5min 完成。详见 `references/zhuque-dispatch-delegate-2026-06-28.md`。
- **`.env` 环境变量陷阱**（2026-07-03 实战）：`delegate_task` 子代理运行的终端 shell **不自动加载 Hermes 的 `.env`**（Hermes 内部读取 `.env` 用于 API 调用，但不会 export 到子进程环境）。当研究/排查 brief 要求子代理 curl 测试 API 端点或验证密钥时，必须：(a) 在 context 中显式告知 `source ~/.hermes/.env`；或 (b) 大象先测试 API 将结果（HTTP code）传 context，不让子代理自己测。2026-07-03 实战：朱雀测试 opencode-go key 时 terminal 无 `$OPENCODE_GO_API_KEY` → curl 报 `"Missing API key."` → 误判 key 过期。实际 key 有效（大象直接测 HTTP 200）。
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

**Cross-ref**：auto-evolution SKILL.md §Run Modes → "Dispatch strategy" 有完整 N≥5 context compaction 实证 + dispatch hygiene 规则；`skill://local-imports/auto-evolution/references/manual-single-preflight.md` + `skill://local-imports/auto-evolution/references/dispatch-strategy.md` 含 brief guard + idempotency + 27B scope check 三件套。本段是大象侧的**前置 guard**（派工前主动 check），auto-evolution 段是执行侧的**经验规则**。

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
python3 ~/.hermes/skills/devops/hermes-routing-brain/scripts/render_brief.py \\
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
改 review_gate / 鉴权/凭证类工具的派工必加 sentinel detection 步骤（2026-06-19 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 72 |

## 路由纪律：meta 变更不豁免路由

> 2026-07-02 实战纠正：大象直接改 gates.md + 两个 SKILL.md，被主公纠正"不是应该按任务路由处理么？"

AGENTS.md 红线 7 允许大象对自己的 rules/AGENTS/SOUL/skills 元规则变更走 `rules/gates.md` 收口。
**但授权走 gates 不等同于可以直接修改**。即使改动在大象权限范围内，也必须先按本 skill 路由流程走：

1. **语义分类**：这是"执行"还是"研究"？——即使是 docs/skill 变更也是执行类。
2. **难度判定**：按 §难度判定表（文件数/diff 行数/跨模块/风险）判定 L1-L4。
3. **角色选择**：按 §角色速判选执行角色（L1 白虎/L2 青龙/L3 朱雀），**不是直属大象**。
4. **Brief 生成**：按 §Brief 模板写 brief。
5. **派工**：按 §载体选择派执行角色。
6. **收口**：按派工后 fresh verification 2 件套验收，按 `rules/gates.md` 收口。

**不因"是大象自己的文件"而跳过路由直改**。违反本条等于预设大象自己才是合适的执行角色——违背路由设计的角色分离原则。

**反例信号**：
- 改了 gates.md 后自己跑 review_gate 提交——应派执行角色，大象只调度门禁和汇总
- "这是 meta 变更"作为直改理由——应由路由判难度再派角色，不是按文件归属判
- 文件少、diff 小 → 自己改更快——路由纪律不因工作量缩小豁免

## 30 秒自检

派工前先回答：

0. **是否收到外部文章/链接/内容分享？**（mp.weixin.qq.com、网页文章、公众号文章、网页链接、TMT日报等）
   - 是则 → 先加载 `skill_view(name='content-to-wiki')`，按该 skill 的 raw→compiled 双步入库流程执行
   - 该 skill 的 triggers 包含：微信文章、公众号文章、网页链接、外部内容入库、保存到 wiki、TMT日报、弹幕组、文章入库等
   - **如果只是分享链接+要求总结，不涉及入库** → 走纯问答，不加载 content-to-wiki
   - 2026-07-01 实战教训：收到 mp.weixin.qq.com 链接后直接总结未入库，主公纠正"没有调用 skill 存入 macraw 再编译到 macwiki"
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
9. **是否需要 A/B/C 选型**？是则先派朱雀给推荐方案 + 理由；朱雀方案回来后按难度执行（L1-L2→白虎/青龙，L3→朱雀直接执行）。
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
        2. `git log --oneline -5 -- ~/.hermes/scripts/cron/no_agent/huben-forward-final.sh` → 最新 `79c7a78f` (00:20:47) fix(self-heal)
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
        - 文件：`/Users/loyuran/.hermes/~/.hermes/scripts/cron/no_agent/huben-forward-final.sh`（仅此 1 个）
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
      - **⚠️ 派工前验证 bug 是否仍 open**：cron `last_status=error` 不等于当前 bug 仍 open。修复 commit 可能已落地但 cron 尚未跑出"成功"记录。派修复工单前先核实：
        1. `git log --oneline --grep="<线索>" -- <target_file>` 看是否有修复 commit
        2. 看文件当前内容是否已正确
        3. 文件已正确 → bug 已修，**不派修复工单**
        > 2026-07-02 实战：玄武发现周末清理 cron error → 派白虎修复 → 白虎发现已于 6 天前修复，文件已正确，白虎自述"fix commit"为幻觉（实际未产生任何变更）。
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
14. **派工前是否核实了任务的"前提诊断"？**（2026-07-07 实战新增）——收到上轮/历史会话的**诊断结论**（"X 停更了""Y 缺口是 Z""A 已坏"）时，**不假定诊断准确**，先跑 1-2 条验证命令核实再据此设计方案。
    - **触发信号**：复述/引用上轮诊断、引用 memory 中状态描述、引用历史会话结论、brief 基于某"缺口/故障/停更"判断
    - **验证手段（≤30 秒）**：`cronjob list` 看 `last_status/last_run_at`、`ls -lt <path>` 看实际文件时间戳、`git log` 看 commit 时间、`cat <config>` 看实际配置——用**事实**对冲**诊断**
    - **实战（2026-07-07 对话沉淀）**：上轮诊断称 `hermes-session` cron"停更 13 天 ✗"，派工前核实发现 `last_status=ok / last_run_at=2026-07-04` 实际在跑；真正缺口是"无 LLM 提取层"而非"已停更"。若据错误诊断"恢复 cron"会南辕北辙。同期 macraw 路径也被记错（实际在 `~/.hermes/skills/rainevo/memory/macraw/` 而非 `~/macraw/`）。
    - **macraw 路径双重陷阱（2026-07-07 主公纠正）**：brief 引用 macraw 路径时需验证两层：(1) **基础路径** = `~/.hermes/skills/rainevo/memory/macraw/`（不是 `~/macraw/`，不是 `~/Documents/macraw/`）；(2) **禁止 `raw/` 子目录前缀**——macraw 本身就是 raw 层，写入路径形如 `macraw/ai/经验沉淀/对话沉淀/` 而非 `macraw/ai/raw/经验沉淀/对话沉淀/`。主公纠正原话："这目录也不对，已经没有raw这一个前缀了。macraw本身就属于raw。" 完整 macraw 路径规则详见 `content-to-wiki` skill Pitfall #9 + Step 2.5（Active 目录白名单校验）。**派工前若 brief 含 macraw 路径，必读 content-to-wiki 验证**，不要凭对话上下文/历史诊断中的路径直接写 brief。
    - **与 Pitfall 13 的区别**：Pitfall 13 = 核实"X 是否已落地"（事实层）；本条 = 核实"X 的诊断/前提是否准确"（判断层）。两者覆盖派工前不同切面。
    - **反例信号**：复述上轮诊断后立即派工（不验证）；据 memory 中过期状态描述设计方案；brief 基于"X 坏了"但没查 X 是否真坏。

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

**实战**（2026-06-18 本会话）：重启打断 I-002 22:20 wrapper 补修 + I-003 派青龙 dispatcher 改造 2 派工；session_search 找到 3 个相关 session（20260618_081632 / 20260618_080935 / 20260618_075522），识别 2 未决任务；主公"选 B"后写合并 brief 派青龙后台执行。完整重启后流程见 `references/session-restart-recovery-2026-06-18.md`。

## 角色速判

| 任务语义 | 角色 | 通道 |
|---|---|---|
| 问答、澄清、分类、汇总 | 大象 `main` | 直接答 |
| L1 简单难度 repo-contained 执行 | 白虎 `baihu`（27B + SmallCode CLI） | 直派 |
| L2 中等执行 | 青龙 `qinglong` | 直派执行 |

| L3 困难/研究/方案/根因/技术取舍/2 次失败复盘 | 朱雀 `zhuque` | 方案+执行 |
| Wiki 提炼、编译、索引、健康度、巡检、入库、巡查、审计 | 玄武 `xuanwu` | 直派 |
| 问题审查、风险排查、疑难验证 | 白虎 `baihu` | 审查 |

### ⚠️ Pitfall：玄武 token 消耗豁免

**现象**：Wiki 巡查/审计/健康度检查等任务，大象倾向用 no_agent shell 脚本（零 token 成本），而不是派玄武（消耗 LLM token）。

**主公 2026-07-04 纠正**："要用玄武，玄武本身工作就是处理 wiki，不要怕消耗玄武 token。"

**规则**：
- 玄武的职责就是处理 wiki，包括巡查、审计、编译、索引、健康度检查
- **不要为了省 token 把 wiki 工作转到 no_agent 脚本**——玄武的 LLM 判断力正是 wiki 内容质量的核心保障
- token 消耗是 wiki 维护的正常运营成本，不是异常
- 需要控制 token 时：缩短 patrol brief（只给关键检查项），让玄武聚焦可判断部分

**反例信号**：主公纠正"XXX 本身工作就是做 wiki，不要怕消耗 token"；设计 wiki 巡检方案时本能选 no_agent 脚本而非派玄武。

### 玄武 dispatch 模式（每日 wiki 巡检/巡查）

用于每日定时巡检 macwiki 健康度、玄武出报告的场景。先写 patrol brief 到文件，再由 cron wrapper 脚本派到玄武：

```bash
# cron wrapper 脚本（no_agent=true）
cd ~/.hermes
source .env
hermes --profile xuanwu chat -q "$(cat /tmp/macwiki_patrol_brief_for_xuanwu.md)" --yolo
```

**要点**：
- patrol brief 定义检查项（索引一致性/时间戳/raw 积压/log 异常等）
- 玄武执行后输出报告到 stdout（cron 自动投递）
- 成功静默：一切正常只输出"一切正常 ✅"；发现问题输出完整报告
- 每日两次（09:00/21:00）是标准调度
- **cron wrapper 脚本必须** `source ~/.hermes/.env` 确保 API key 可用

**macwiki 巡检案例**（详见 `references/macwiki-patrol-pattern-2026-07-04.md`）：
- 文件：`~/.hermes/scripts/cron/macwiki_patrol_dispatch.sh` + `/tmp/macwiki_patrol_brief_for_xuanwu.md`

白虎只接审查/排查/疑难验证与 L1 简单执行。审查中发现问题可以顺手修复并走 review gate；大象已知 bug、已知配置改、已知 patch 不派白虎审查，按难度派白虎（L1 执行）/青龙。

朱雀输出研究、方案、风险边界、验证设计，并可直接执行 L3 困难任务（含改文件、跑脚本、提交等）。L1-L2 任务仍派白虎/青龙。朱雀方案默认作为执行依据，除非方案歧义、涉及大象元规则变更，或与已 commit 规则冲突。

**主公选 A 后（2026-06-15 永久）**：朱雀任何方案（含高后果）都直接落地，**不再主公拍板**。唯一例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突时仍 ask 主公。详见 `references/zhuque-plan-direct-landing-2026-06-15.md`。

## 数据复用型追问分流（已有数据 → 大象直接答，2026-06-19 止损 sweep 实战）

主公追问已有 sweep / 分析报告（如 "X% vs Y% 对比"、"精细到 0.1%"、"短中长分别"、"严格最优 vs 实用最优"）时，**已有数据 → 大象直接答**，**不派执行角色重跑**（避免 30+ min 浪费）。

### 决策表

| 追问类型 | 数据是否已有 | 动作 | 耗时 |
|---|---|---|---|
| 已有 stop_pct / 维度内对比/分组（如 5%/6%/7%） | ✅ csv/json 全量 | **大象直接读 + filter + groupby** | <1 min |
| 新精细网格（0.1% 步长、5.5-7.5% 11 点等） | ❌ 未跑 | 派青蛇（L2）扩展 grid 重跑，**只跑相关 bucket** 提速 | 5-15 min |
| 替代算法（ATR/trailing 等） | ❌ 需新实现 | 派朱雀方案+执行（L3） | 30+ min |
| 跨报告对比（如 sweep vs MA stop） | 看 csv 是否同口径 | 大象直接读两份 csv 对齐过滤 | <1 min |

### Pitfall — 已有数据不重跑

`backtest/reports/<sweep>_<date>_trades.csv` 等通常含 stop_pct × lot × bucket 全量（如 11 stop_pct × 1914 lot = 21054 行），足以覆盖绝大多数对比/分组问题。

**避免**：派朱雀重新跑 sweep 浪费 30+ min（朱雀方案+执行 + review_gate + commit）。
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
| "ATR vs fixed" | L3：朱雀方案+执行 | 30+ min |
| "扩展到 20+ stop_pct" | 派青蛇扩展 grid（保留已有，只跑新增） | 10-20 min |

### 反例信号（命中其一就要警觉 + 立即复用 csv）

- 大象准备派朱雀/青龙重跑已有 sweep（30+ min 浪费）
- 主公问 "X vs Y" 但 sweep 报告里已有 X 和 Y 数据
- 大象没看 `_trades.csv` / `_report.json` 就开始派工
- 报告给单点最优但没说明高原创/分水岭
- 大象用"朱雀建议"代笔（按 Pitfall 66，**主公问"X 最优吗"答案必须大象直答，不挂朱雀标签**——除非主公明示）

### 实战背景

2026-06-19 止损 sweep：主公连续 3 次追问（"5%/6%/7% 各自效果" → "6.2% 精细度" → "6.3% 最优吗"）。前两次大象直答 trades.csv + 派青蛇跑细网格，第三次大象直接答"严格按 26 点 sweep 7.4% 是 PnL/夏普/胜率三冠，6.3% 是分水岭"。3 次追问 < 5 min 完成，无重跑浪费。

## 难度判定（三级，主公 2026-07-05 简化）

| 维度 | L1 简单 0 | L2 中等 1 | L3 困难 2 |
|---|---|---|---|---|
| 文件数 | <=3 | 4-7 | >7 |
| diff 行数 | <=80 | 81-350 | >350 |
| 跨模块 | 否 | 单模块 | 多模块 / 跨 2+ 模块 |
| 风险 | 无 Red 项 | 中等风险 | 命中 Red 项 / 高后果 / 不可逆 / 2 次失败 |
| 验证 | 单命令 | 多命令 | 朱雀方案 + 完整验证 |

分流：

L1 简单：白虎直派；Wiki 类派玄武。
L2 中等：青龙直派执行，**不派朱雀**（青龙默认模型即可）。
L3 困难：先派朱雀方案+执行（朱雀按需改文件、跑脚本、提交），朱雀方案默认按 `rules/routing.md` 直接落地（主公 2026-06-15 选 A，例外：方案歧义 / 元规则变更 / 与已 commit 规则冲突）；按 `rules/gates.md` 收口。

### ⚠️ 主公纠正：按路由分类，中等让青龙执行（2026-07-07）

**现象**：在实现 quality gate 时，medium（主题明确但无个股关联）和 high（高价值多目标）被放进同一个 LLM 路径处理。主公纠正：**"你应该按路由分类，如果中等难度就让青龙执行就行"**。

**规则**：

- **入口决定执行角色**：quality gate 不是"降级"或"弱化"，而是**重新路由**——low→白虎机械追加，medium→青龙单目标编译，high→朱雀/青龙多目标 LLM 编译。三者是完全不同的执行路径，不是同一道流程的不同参数。
- **不要因为"已经进了某个模块"就把多种分类用一个角色处理** — 入口判出 medium 后，应退出多目标路径，回到原单目标编译（青龙）。不继续在 multi_target.py 内兜着。
- **路由分类决定执行角色，不是难度级别决定方案复杂度** — 判出"中等"意味着"青龙做这个就够了"，不需要朱雀出方案再给青龙执行。

**反例信号**：

- 一个功能的三种分类（high/medium/low）用了同一个 LLM 调用模式
- medium 被当作"high 的弱版本"（应路由给青龙走单目标，不是放到多目标路径里降权重）
- 只在"是否启动"上做二元分类，没有按执行角色分流

### 朱雀介入门槛（主公 2026-06-15 + 2026-06-16 四级路由）

朱雀只接 L3 困难任务。L2 及以下直派青龙/白虎（L1 简单执行），不先派朱雀：

⚠️ 朱雀方案落地陷阱（2026-06-25 主公纠正）：朱雀出方案后，**执行角色仍按任务的真实难度判定**。朱雀可能被派去研究根因（L3），但实际落地的修复可能只是 L1 简单改动——这时执行角色应是**白虎**，不是朱雀。判定流程：朱雀方案回来后，按 §难度判定 重新评估执行部分的难度，再选执行角色——L1 白虎，L2 青龙，L3 朱雀。

L1 / L2 / L3 直派清单（不派朱雀）：

| 任务 | 难度 | 执行链 | 理由 |
|------|------|--------|------|
| 单文件中低难度功能改动（~40行） | L1/L2 | 白虎(L1)/青龙直派 | 非特难 |
| 已知根因的修复补丁 | L1/L2 | 白虎(L1)/青龙直派 | 无需方案研究 |
| 测试适配/修复 | L1/L2 | 白虎(L1)/青龙直派 | 无需方案研究 |
| 配置微调、cron 参数调整 | L1 | 白虎(L1)/青龙直派 | 低后果 |
| 主公明确说"直接做"的任务 | 按难度 | 直派 | 主公已决策 |
| 多模块重构、跨 profile、>7 文件、>350 行 diff | L3 | 朱雀方案+执行 | 需朱雀研究+执行 |
| 困难执行但根因/技术取舍已明确 | L3 | 朱雀方案+执行 | 由朱雀判断是否需要高级模型 |

### L3 朱雀场景

| 任务 | 执行链 |
|------|--------|
| 方案不清楚、技术取舍有分歧 | 朱雀方案+执行 |
| 同一任务连续失败 2 次 | 朱雀复盘 → 重出方案 → 按难度定执行角色 |
| 元规则冲突、角色边界不清 | 朱雀厘清 → 大象决策 |
| 高后果操作（实盘 / 对外发送 / 权限 / 不可逆） | 朱雀出方案+执行 |
| >7 文件或 >350 行 diff | 朱雀方案+执行 |
| 跨 profile 改动 | 朱雀方案+执行 |

### §L3 Decision Tree（朱雀派工决策树，2026-07-05 三级简化版）

> 背景：L3 触发条件收敛为单一决策树——派工时只读本段即可完成 L3 判定。详细边界仍以上方 §难度判定三级表 + §朱雀介入门槛为准；本段不重复规则，只做收敛决策流。

**决策流（4 问串行，任一 yes → L3 朱雀；全否 → L1-L2 直派）**：

```
任务进来 → 先按 §难度判定定 L1-L3 级别
            ↓
Q1: 跨 2+ 模块 / 跨 profile？
     ├─ yes → L3 朱雀（方案+执行）
     └─ no  ↓
Q2: 根因未明？（已有 pitfall / 报错 / 失败现象，但具体根因未确定）
     ├─ yes → L3 朱雀（根因研究 → 出方案+执行）
     └─ no  ↓
Q3: 跨技术取舍？（多个 LLM 选型 / 多方案 A/B/C 对比 / 取舍有分歧）
     ├─ yes → L3 朱雀（方案对比 + 推荐+执行）
     └─ no  ↓
Q4: 主公明示"派朱雀研究 / 出方案 / 评估 A/B/C"？
     ├─ yes → L3 朱雀（主公点将，不判难度）
     └─ no  → L1-L2 白虎/青龙直派（按 §难度判定 + §朱雀介入门槛细化）
```

**4 触发条件明细**（对应上方 §L3 朱雀场景）：

| Q | 触发条件 | 判定要点（命中即 L4） | 不触发（→ 下一问 / else） |
|---|---|---|---|
| Q1 | cross-module（跨模块） | 改动跨 profile；或多模块需跨切面协调方案；或 >7 文件 / >350 行 diff | 单模块 / scope 清晰 = L2 青龙 |
| Q2 | root-cause（根因未明） | 已有失败现象 / pitfall 但**具体根因未定位**；或同一任务连续失败 2 次（红线 5） | 已知根因的修复补丁 = L1/L2 白虎/青龙直派 |
| Q3 | 跨技术取舍 | 多 LLM 选型 / 多方案对比 / 方案不清楚取舍有分歧 | 根因+取舍已明确 = L2 青龙 |
| Q4 | 主公明示 | 主公直接说"派朱雀研究 / 出方案 / 评估" | 主公说"直接做" = 按难度直派 |

> 边界澄清：Q1 "跨 2+ 模块" 指超出单执行单元的多模块/跨 profile 范围；精确阈值见上方 §难度判定三级表。Q1-Q3 是**能力触发**（需朱雀研究能力），Q4 是**指令触发**（主公点将）。

**典型 case（5 例，覆盖 4 触发 + 1 反例）**：

| # | 任务 | 命中 | 判定 | 依据 |
|---|---|---|---|---|
| 1 | huben-forward-final SIGKILL 反复失败：现象已知（SIGKILL）但根因未定位（jetsam？CDP？进程？） | Q2 | L3 朱雀（根因研究 → 方案+执行） | 2026-06-16 实战 |
| 2 | gbrain embedding 选 local vs cloud，需方案对比 + 主公偏好约束 | Q3 | L3 朱雀（方案对比 + 推荐+执行） | 2026-06-18 实战 |
| 3 | 同时迁 qinglong/zhuque/xuanwu 三 profile 的 provider 配置（跨 profile + 多模块） | Q1 | L3 朱雀（跨 profile 方案+执行） |  |
| 4 | 主公："这个 cron 反复失败，派朱雀研究下根因和彻底修法" | Q4 | L3 朱雀（主公明示，不判难度） | 主公点将优先于难度判定 |
| 5 | 把决策树显式化到本 skill（单文件 docs，risk_tier=low） | 全否 | L2 青龙直派（else 分支） | 单 skill 文件、根因明确、无技术取舍 |
| 6 | 制定 wiki 定期自动巡检方案（如 macwiki） | Q4（主公明示）+ Wiki 域 | L3 朱雀方案 → 玄武执行 | 2026-07-04 落地 |

**Case 5 走决策树自检**：
- Q1 跨模块？否
- Q2 根因未明？否
- Q3 技术取舍？否
- Q4 主公明示派朱雀？否
- → else：L2 青龙直派

**反例信号**（命中其一 = 决策树误用，回看 §朱雀介入门槛）：

- L2 中等执行被误派朱雀 → 浪费研究轮；应青龙直派
- 已知根因的修复补丁派朱雀"确认根因" → 朱雀只接根因**未明**的
- 主公说"直接做"的任务派朱雀出方案 → 主公已决策，不研究

### §Wiki 定期巡检路由模式（2026-07-04 落地）

当主公要求建立 wiki 定期自动巡检/巡查机制时，路由模式与常规 L3 不同：

**流程**：朱雀（研究方案）→ 玄武（执行巡检 + 出报告）

**步骤**：
1. 朱雀研究方案（巡查项清单、告警阈值、报告模板、执行方式）
2. 根据方案写玄武执行用的 patrol brief
3. 创建 cron job 派玄武出报告（通过 wrapper 脚本调用 `hermes --profile xuanwu chat -q "<brief>" --yolo`）

**关键纪律**：
- **玄武应作为 agent 执行**（而非 no_agent 脚本）—— 主公明确"玄武本身工作就是处理 wiki，不要怕消耗玄武 token"。巡查需要 LLM 分析判断，不是纯 shell 命令。
- 报告策略：一切正常→轻量确认（如"一切正常 ✅"）；发现问题→详细报告
- cron wrapper 脚本中**必须** `source ~/.hermes/.env` 确保 API key 可用
- 玄武 patrol brief 应写至 `/tmp/`，不内嵌在 wrapper 脚本中

**反例（2026-07-04 实战纠正）**：
- 初始方案：no_agent shell 脚本做纯文件检查（0 token 成本）
- 主公纠正："要用玄武，玄武本身工作就是处理 wiki，不要怕消耗玄武 token"
- 修正后：wrapper 脚本 dispatch 玄武 agent 执行

**macwiki 巡检案例**（详见 `references/macwiki-patrol-pattern-2026-07-04.md`）：
- 调度：每日 09:00 + 21:00
- 巡查项：索引一致性、时间戳异常、raw 积压、log 异常、空板块
- 文件：`~/.hermes/scripts/cron/macwiki_patrol_dispatch.sh` + `/tmp/macwiki_patrol_brief_for_xuanwu.md`

---

## 载体选择

| 场景 | 载体 |
|---|---|
| 短同步子任务、快速验证 | `delegate_task` |
| 多 profile、长链、多 worker | Kanban 或多个 `hermes --profile <profile>` 进程 |
| 明确单 profile 长任务 | `hermes --profile <profile> chat -q ...` |
| 定时、可重试、需要 delivery | `cronjob` / `hermes cron` |
| 当前工具面缺失 | 只输出 Brief、目标 profile、边界、无法派工原因 |

### ⚠️ delegate_task 600s 超时限制

`delegate_task` 的 `child_timeout_seconds=600` 为全局配置（config.yaml `delegation.child_timeout_seconds`），不可按角色/任务单独设置。

- **研究类长任务**（朱雀分析/方案/根因研究）：使用 `terminal(background=true)` + `hermes --profile <role> chat -q`，无 600s 硬性超时限制
- **执行类短任务**（青龙/白虎 L1-L2 执行、快速验证）：继续用 `delegate_task`（600s 足够）
- **OAuth profile 注意**：部分 OAuth 认证 profile 可能受 terminal background 静默失败影响（2026-06-28 验证），此时改用 `delegate_task` 并接受超时风险，或拆成多段执行

2026-07-05 主公确认方案 B：保持 600s 全局配置不动，长任务按场景选择载体。

### 并行只在不同文件/独立资源且无数据依赖时使用

并行子任务必须是**不同文件、不同资源、无数据依赖、无执行顺序依赖**的独立工作流。

**强制串行场景（Pitfall 73：依赖任务串行）**：

当任务 B 的执行方案依赖于任务 A 的研究输出时，**必须串行派工**：先派 A（朱雀研究）→ 等 A 完成 → 再派 B（青龙执行）。

2026-06-27 实战事故：大象并行派了朱雀（研究 LLM provider 根因）和青龙（执行 B 方案清积压）。但 B 方案的执行策略（是否用 LLM、走哪个模式）取决于朱雀的研究结果。主公纠正："让青龙先暂停"、"等朱雀修好后再跑，不要做无用功"。

**判定流程**（派工前 5 秒自检）：

1. 本次是否派了多个任务？
2. 各任务之间是否有数据/知识/方案依赖？（B 是否需要 A 的输出来决定怎么做？）
3. 有依赖 → **全部串行**（哪怕会造成总耗时增加）
4. 无依赖 → 可并行（但保持 ≤3 并发）

**反例信号**（命中任一即踩坑）：

- 朱雀研究根因 + 青龙执行修复同时派工 → 青龙可能基于错误假设做工
- 朱雀研究方案 + 青龙执行 B 方案同时派工 → B 方案可能被 LLM 修复结果影响
- 自认为"朱雀研究根因，青龙修别的"——但跨管道/共享资源的操作仍然相互影响

**选项呈现陷阱（2026-06-30 主公纠正）**：独立任务（不同 profile、不同目标）不应以 A/B 互斥形式让主公选。例：SAG 实现（青龙）vs wiki 巡查（玄武）是两条独立线，应问"A 和 B 是独立任务，建议并行：A→青龙，B→玄武。同意吗？"而非"A 还是 B？"。

判定：A 和 B 的 profile 不同且数据无依赖 → 非互斥，不框成互斥选项。

### 实现方案优先级（2026-06-30 主公纠正沉淀）

当主公同意引入某项新能力，且涉及实现方式选择时，按以下优先级从高到低决策：

1. 🥇 **Rainevo 子功能**（Python 模块）— 不创建新 skill，不修改 gbrain 源码，复用 Rainevo 现有 Python 库结构
2. 🥈 **Hermes skill**（SKILL.md + 引用文件）— 纯指令文本，agent 执行时调现有 MCP 工具实现
3. 🥉 **修改 Rainevo/gbrain 源码** — 侵入核心代码，周期长、风险高

**实战触发**（2026-06-30 SAG 多跳检索实现）：
- 大象先提议改 gbrain 源码（新增 SearchMode `sql_join` + 数据表 + 管道臂）
- 主公纠正：**"如果要改造gbrain源代码，那还是封装成skill更好"**
- 大象提议 skill vs Rainevo 子功能二选一 → 主公选 Rainevo 子功能

**核心原则**：优先选**不改源码、可独立演进、被其他模块可复用**的方案。Rainevo 子功能 > skill > gbrain 源码改。

## Brief 模板

```markdown
## 派工 — <profile>

### 任务
<一句话说明用户目标和当前阶段>

### 角色与通道
- 角色：<青龙/朱雀/玄武/白虎>（白虎按任务类型走单一 `baihu` profile：审查或 L1 执行均派 baihu；L1 执行时走本地 27B + SmallCode CLI，审查时大象 Brief 指定模型覆盖或改派青龙）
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
### 验收标准声明（2026-07-02 借鉴官方 Completion Contract 5 字段）

> 借鉴 Hermes v0.18.0 官方 Completion Contract 结构化声明思路，将验证标准从隐式变为显式。
> 不替代 execution_receipt 6 件套，仅作为 Brief 中可审计的补充描述。

执行类 Brief **验收段**建议显式填写以下 5 字段（可选，但鼓励填写）：

```markdown
### 验收标准声明（可选补充）
- **outcome**（预期产出）：本次任务完成后的具体交付物（文件路径、数据变更、配置生效等）
- **verification**（验证方式）：用什么命令/证据证明 outcome 已达成（命令行、文件内容、运行状态等）
- **constraints**（约束条件）：不允许越界的路径/操作/副作用
- **boundaries**（边界声明）：scope 内外明确分界（哪些在本次任务内、哪些不在）
- **stop_when**（停止条件）：任务在什么具体条件下算完成（避免"差不多了就交"的模糊判定）
```

填写后由执行角色逐项对照回传，大象 path 抽查时也可用 stop_when 判定"是否已收口"。

- Fresh verification：<命令或证据>
- Review gate：执行角色按 `rules/gates.md` 跑 `~/.hermes/scripts/review_gate.sh`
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

## 计划执行策略：按序全量落地 + review gate（2026-07-05 主公确立）

当朱雀/青龙的审查/研究方案返回，包含按优先级分级的行动项（P0/P1/P2 或 高危/中危/安全）时，大象的执行偏好：

> **"下次我没特殊说明，你就按顺序全部落地，然后跑 review gate"**

### 规则

1. **默认全量执行**：方案返回的 action items 按优先级从高到低全部实施，不逐一询问每一级是否要修
2. **不再主公确认每级**：除非主公明确说"先修 P0"、"先修哪些"等分批指令，否则默认全量
3. **review gate 是强制收口**：所有修改落地后必须跑 `~/.hermes/scripts/review_gate.sh`，不省略
4. **顺序优先**：P0 → P1 → M → P2（或 高危 → 中危 → 低危），同优先级内按方案列表顺序

### 适用场景

| 场景 | 举例 |
|------|------|
| Cron 冲突审查 | 朱雀错峰方案回来，27个job按优先级全量落地 |
| Wiki 审计发现 | 按分类（P0-P4）全量修复 |
| 代码审查建议 | 按严重度逐项落地 |
| 优化方案 | 按收益/风险优先级全量执行 |

### 不适用场景

- 主公明确说"先修 XX"（部分执行）
- 方案包含 A/B/C 互斥选项（需主公选型）
- 高后果操作（SQL 迁移、权限变更、对外发送）— 走高后果通道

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

## Pitfall 速查索引（完整内容已外迁，按需读 references）

> 以下 Pitfall 完整诊断/实战/修法已外迁，主文件仅保留被规则正文引用的核心结论。
> 红线 41/53/54/56/66 在规则条款中被当作硬约束依据，摘要见下；其余详见对应 reference。

**派工闭环类**（详见 `references/dispatch-loop-pitfalls-2026-06-25.md`）：
- **Pitfall 41（2 件套）**：派工后必跑 fresh verification 2 件套——角色汇报 + path 抽查（`git show <sha> --name-only` 对账 brief 允许/禁止路径）。详见上文「派工后 fresh verification 2 件套」段。
- **Pitfall 42（wiki 误派）**：任务语义是 Wiki 编译 → 直派玄武，"立刻补跑"不改变语义归属。
- **Pitfall 43（review_gate 不可用收口）**：基础设施 401/超时不等价任务失败，用 Codex 内部 review 收口。
- **Pitfall 44（jobs.json 卫生）**：禁用 `json.dumps` 重写，文本级 patch + 字段对账。
- **Pitfall 45（provider fallback 不触发）**：primary 失败先判基础设施，跨 profile 或大象接手。
- **Pitfall 46（notify 不可靠）**：后台通知可能丢失，必须自驱 2 件套。
- **Pitfall 47~52、51a/b**：cron 失败不分析立即派工、白虎自驱 commit 闭环、越界 commit 5 步诊断等，详见 reference。

**派工错误与恢复类**（详见 `references/dispatch-error-pitfalls-2026-06-25.md`）：
- **Pitfall 53（crystallize 是硬步骤）**：crystallize 不是异步后处理，是执行闭环硬步骤，必须 commit。
- **Pitfall 54（fusion 管道缺调度）**：Rainevo fusion（auto_confirm + retry_pending）需定时调度，否则 pending 堆积。
- **Pitfall 56（profile config 校验）**：派工前必 cat `~/.hermes/profiles/<p>/config.yaml`，禁凭过期 memory。
- **Pitfall 66（汇报标签）**：收口汇报"X 建议"的 X 必须 = 实际执行角色，禁止代笔"朱雀建议"。
- **Pitfall 55/57/58~65/67/68/70~72**：研究任务派朱雀、CLI flag、review_gate 错 commit、429 限速兜底、stdout 缓冲、OOM、soft guard、`__init__.py`、delegate 超时、home 拼写、heredoc EOF、token 占位符、sentinel detection 等，详见 reference。
  - 注：原编号冲突的 L1289「Pitfall 51a」实为 review_gate 错 commit 内容，已统一修正为 **Pitfall 58**。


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
| Finance wiki 内容路由规则（内容类型→目标目录、个股 wiki slug 命名、更新不新建） | `references/finance-wiki-content-routing.md` |
| macwiki 巡检路由模式实战案例（朱雀方案→玄武执行 + cron wrapper 模板） | `references/macwiki-patrol-pattern-2026-07-04.md` |
| 巡查发现项修复跟随模式（主公"立刻处理"→大象核实→派玄武） | `references/patrol-finding-fixup.md` |
| 朱雀研究报告→分阶段滚落模式（多阶段方案按风险等级串行执行，2026-07-04 auto-evolution 实战） | `references/research-phased-rollout.md` |
| 技能优化 3 阶段模式（研究→重构→加固→自动化，朱雀方案后的标准落地框架） | `references/skill-optimization-phased-pattern.md` |
| no_agent runtime 治理（独立 venv + 11 wrapper + preflight + checker F） | `references/no_agent_runtime_governance-2026-06-15.md` |
| provider fallback | `references/google-gemini-provider.md` |
| profile 模型配置变更工作流 | `references/profile-config-change-workflow.md` |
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
| 朱雀 (zhuque) HTTP 429 限速 → 跨 profile 派 qinglong (GLM-5.2) 兜底（2026-06-17 实战，含 brief 模板 + 角色边界） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 59 |
| hermes chat 长任务 stdout 缓冲陷阱（`tail -500` 缓冲到 EOF；必须直接写文件，2026-06-17 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 60 |
| review_gate tier high / 长 diff → macOS OOM (SIGKILL exit -9)（3 步降级 + manual commit 收口，2026-06-17 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 61 |
| 跨 profile soft guard 阻止 subagent 写其他 profile 的 SKILL.md（qinglong 拦 default；大象可直接改 default，2026-06-17 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 62 |
| 派工后 2 件套发现越界 commit 的 5 步诊断（dispatcher self-audit 不可信，2026-06-16 实战） | `references/dispatch-loop-pitfalls-2026-06-25.md` Pitfall 51a |
| 派工完成后发现阻塞项 → 先派朱雀后给 A/B/C（2026-06-16 实战） | `references/dispatch-loop-pitfalls-2026-06-25.md` Pitfall 51b |
| `.hermes/skills/` 缺 `__init__.py` → `python3 -m skills.X` ModuleNotFoundError（review_gate crystallize 必踩，2026-06-17 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 63 |
| 立案 → 朱雀方案 → 青龙执行 → 大象验收 派工链完整模板（2026-06-17 I-001 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 64 |
| Gbrain 本地 Embedding 基础设施踩坑（LLAMA_API_KEY 环境变量覆盖 --api-key、gbrain auto-launch 继承 env、切换后端完整工作流） | `references/gbrain-embed-bootstrap-known-issues.md` |
| delegate_task 600s 超时卡在 commit 步骤 → 文件已改未 commit 恢复模式（2026-06-17 68f17d30 二次重构实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 65 |
| 大象收口汇报"X 建议"标签的 X 必须 = 实际执行角色，禁止代笔"朱雀建议"（2026-06-17 实战 + 主公两次纠正） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 66 |
| 派工 Brief 传参用 heredoc 嵌 `$()` 必爆 bash EOF → 必须先写文件再 `$(cat <path>)`（2026-06-19 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 70 |
| Brief 写脚本含 token 必用 `***` 占位符 → markdown 截断 sed/heredoc → 必须 Python 脚本 + 运行期 .replace（2026-06-19 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 71 |
| 改 review_gate / 鉴权/凭证类工具的派工必加 sentinel detection 步骤（2026-06-19 实战） | `references/dispatch-error-pitfalls-2026-06-25.md` Pitfall 72 |
