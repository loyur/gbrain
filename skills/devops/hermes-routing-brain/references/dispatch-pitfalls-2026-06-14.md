# 派工 pitfall 集（2026-06-14 累积 + 2026-06-15 增量）

## Pitfall 1：base64 编码传递 brief 防 shell 转义

- **坑**：`hermes -z "$(cat /tmp/brief.md)"` 在 brief 含 `$(...)` / 反引号 / `$VAR` 时必炸 bash。
- **症状**：`syntax error near unexpected token` 或 unterminated string。
- **修法**：写 Python dispatcher `/tmp/hermes_dispatch.py`，环境变量传 `HERMES_BRIEF_B64` 或 `HERMES_BRIEF_FILE`，Python 解码后 `subprocess.run(['hermes', '-z', brief])`。
- **教训**：brief 越复杂（含 shell 示例）越要走 dispatcher；不要用 `$(cat ...)` 直接传。

## Pitfall 2：background terminal env 不继承

- **坑**：在 foreground terminal 设的 env 变量（如 `HERMES_BRIEF_B64`）→ background terminal 进程**看不到**。
- **症状**：`KeyError` / `FileNotFoundError` / dispatcher 报 "env not set"。
- **修法**：用文件路径传（`HERMES_BRIEF_FILE=/tmp/brief.md`）而不是 env var 传 base64。
- **教训**：每个 `terminal()` 是独立 shell 进程，env 不跨进程。

## Pitfall 3：`hermes -q` 不存在，正确是 `-z`

- **坑**：测试时用 `hermes --profile baihu -q "OK"` 报 `invalid choice: 'Reply with exactly: OK'`。
- **原因**：hermes CLI 的 brief 接收 flag 是 `-z`，不是 `-q`。
- **修法**：测试连通性用 `hermes --profile X --cli --yolo -z "Reply with exactly: OK"`，期望返回 `OK`。
- **教训**：白虎"两次失败"曾误判为模型问题——实际是派工途径 bug，模型本身正常。

## Pitfall 4：白虎 ≠ 修复者（最高频串位）

- **坑**：发现 bug 后直接派白虎去"review + 顺手修"。
- **纠正**（主公 2026-06-14 明确）：白虎 = 仅排查/审查；修复转青龙/青蛇。
- **反例**：本次白虎 review 仓库 dirty 改动时 2 次失败 → 实际是派工途径 bug，**不**是模型问题 → 但派工决策已错。
- **修法**：
  - 派白虎时 brief 写明 "review only" + 修复转派
  - 改 SOUL 时只能改"自修 + review gate + auto commit"这种**大象自己**的特权，**不**是白虎的

## Pitfall 5：朱雀工具面无 terminal/code_execution

- **坑**：朱雀出方案后调 `python3 -m skills.rainevo.cli crystallize ...` 失败。
- **原因**：朱雀 profile `disabled_toolsets` 含 `terminal` / `code_execution`。
- **修法**：
  - 朱雀的 crystallize 用 `mcp_rainevo_put_page` 兜底
  - 或把命令完整写在报告末尾待执行角色补跑
  - brief 必须显式说明这个限制 + 兜底方案
- **教训**：朱雀是"研究/方案"角色，**不**是"执行"角色；crystallize 兜底归属朱雀是约定

## Pitfall 6：Codex review_gate exit code 不准

- **坑**：`codex_review_gate.sh` 返回 `verdict: fail` 但 exit code=0 → review_gate 误判 PASS。
- **症状**：白虎 "review 整体 PASS" 但实际有 blocking findings。
- **修法**：白虎人工复核 review_gate 输出，**不**依赖 exit code；看到 `verdict: fail` 直接 hold。
- **教训**：review_gate 是工具，**不**是真理；执行者必须人工校核。

## Pitfall 7：untracked 文件让 review_gate 拒 auto-commit

- **坑**：`review_gate.sh` 报 "untracked file contents were not fully reviewable" → auto commit 拒。
- **根因**：untracked 文件未纳入 diff，review 不完整。
- **修法**：
  - 先 `git add` 应入 git 的 untracked（先 review 再 add）
  - `profiles/` / `bin/` / `config/mcporter.json` / `rainevo/*.md` 等**不**入 git → 写 `.gitignore` 跳过
  - `gitignore` 写好后再跑 review_gate
- **教训**：大改前先**清理 gitignore** + **入 git 决策**，再跑 review。

## Pitfall 8：cross-profile write soft guard

- **坑**：`skills/rainevo/memory/MacClaw/...` 属于 default profile → 玄武/朱雀/白虎写时触发。
- **症状**：`Cross-profile write blocked by soft guard: ... belongs to Hermes profile 'default'`。
- **修法**：
  - 派 default profile (m3) 写 default `skills/`
  - brief 显式说明"由 default profile 写"
  - **不**放宽玄武 SOUL（违反角色边界）

## Pitfall 9：profiles/ 在 .gitignore，但 .env 是 tracked

- **坑**：profile `.env` 在 `.gitignore`，但已被 git tracked → 改时 git status 显示 M。
- **症状**：`git add profiles/qinglong/.env` 报"path ignored"。
- **修法**：
  - 改 `.env` 时**不** commit（按主公规则 gitignore 不 commit）
  - 凭证/明文应清理 → 改用 `key_env` 引用 + 主 `.env` 唯一 source

## Pitfall 10：朱雀 mcp_rainevo_put_page 替代 crystallize

- **坑**：朱雀工具面无 terminal → `crystallize` 命令无法跑。
- **修法**：用 `mcp_rainevo_put_page` 直接写 page（朱雀有 mcp tool access）。
- **brief 模板**：
  ```
  3. Crystallize（强制）：
     python3 -m skills.rainevo.cli crystallize --task "..." --verdict ... --conclusions "..." --domain ...
     - 工具面无 terminal/code_execution 时，**用 mcp_rainevo_put_page 兜底**，或把命令完整写在报告末尾待补跑
  ```

## Pitfall 11：派工 commit 粒度不清 → 大筐 commit（2026-06-15 教训）

- **坑**：brief 列了 2 个独立改动（locale 修复 + .gitignore 补） + 列了 ❌ 禁止项，但没明说"每个改动独立 commit" + "commit message 字符串" + "不要 add -A"。执行者（qingshe/qinglong）会倾向把所有改动塞 1 个"chore(hermes): commit reviewed runtime updates"大筐，commit message 跟 brief 不一致，混进不该 commit 的文件（runtime 状态 / wiki 范畴）。
- **真实案例**（2026-06-15 auto-evolution 收口）：
  - brief 要求 2 commit：`fix(auto-evolution): set UTF-8 locale...` + `chore(gitignore): cover *.bak-* and wiki_manager/`
  - 实际产生 4 commit（b0e761b / 5c3019e / b961908 / 11be222）：
    - `b961908` 大筐 = locale 修复 + `cron/jobs.json`（runtime 状态，brief 禁止）+ `wiki_manager/SKILL.md` + `references/external-article-ingest.md` 4 文件混 1 commit
    - 5c3019e 多了 1 个未要求 commit（brief 只需要 1 个 .gitignore commit）
    - commit message 偏离 brief（"chore(hermes): commit reviewed runtime updates" 不是 "fix(auto-evolution): set UTF-8 locale..."）
- **修法**——brief commit 段必须**强制** 4 件事：
  1. **每改动独立 commit**：写明 "commit 1: <msg> | commit 2: <msg>"，禁止"一次性 commit 所有改动"
  2. **指定 commit message 字符串**：照抄 brief 里的字符串，不允许 "chore:" 缩写
  3. **`git add` 明确文件**（绝不 `-A` / `--all`）：写明 "git add path/to/file" 列出每个文件
  4. **派工后大象必跑 `git show --stat` 4 件套 verify**：(a) `git log --oneline -N` 看新 commit 列表 (b) `git show <sha> --stat` 看每 commit 实际改了什么 (c) `git status --short` 看剩余 (d) `git check-ignore` 验证 .gitignore 规则生效
- **附加经验**（2026-06-15 同期）：
  - `.gitignore` 模式 `*.bak` **不匹配** `*.bak-YYYYMMDD` 命名（后者结尾是日期不是 `.bak`），要用 `*.bak-*` 或 `*.bak*`
  - `.gitignore` 加规则**对已 tracked 文件无效**（git 行为），新规则只对未来 untracked 文件生效；改后必 `git check-ignore -v` + `git ls-files` 双验证
  - wiki/git 范围精确规则（主公 2026-06-15 纠正 6-14 过度泛化）：不走 git = MacClaw 数据 + `wiki_manager/prompts/`；**走 git** = `wiki_manager/SKILL.md` + `wiki_manager/references/` + `wiki_manager/scripts/` 等所有 skill 文件；wiki_manager Python 代码走 git

## Pitfall 12：派工 brief 范围越界反复（2026-06-15 教训）

- **坑**：派工 brief 列了 `❌ 禁止项`（如"不动 auto-evolution"），但没在 brief 里把禁止项**逐文件 + 逐路径列出**——执行者（qingshe/qinglong）会顺手"加固"看似相关的代码（如 dispatcher 边界 / rules / SKILL.md），commit 出 brief 范围外的文件。**4 件套 commit 粒度硬约束**（Pitfall 11）**不**足以阻止越界——只能保证"不混 commit"，不能保证"不跨范围"。
- **真实案例**（2026-06-15 jobs.json 拆分青龙 B 任务）：
  - brief 列 5 commit 范围（jobs.py 兼容层 / 迁移 / consumers / 测试 / docs）+ 显式禁止 `auto-evolution 相关` + `其它 no_agent wrapper`
  - 实际产生 7 commit（6 在 brief 内 + 1 个 brief 范围外）：`201fe10 fix(auto-evolution): harden dispatcher review path contract` 改 `scripts/cron/no_agent/auto_evolution_dispatcher.sh` 边界（加 `CODEX_REVIEW_PATHS` / `CODEX_REVIEW_AUTO_COMMIT_PATHS` 规则）+ `tests/test_auto_evolution_contract.py`（+16 行）
  - qinglong 顺手改的逻辑："dispatcher 路径跟派工治理漏洞（白虎报告建议）相关 → 顺手加固"——但这**不**属青龙 B 任务范围
- **修法**——brief 必须显式列：
  1. **逐文件 + 逐路径禁止项**：每个 `❌ 不动 X` 必须点 X 文件名 + 路径（如 `❌ 不动 scripts/cron/no_agent/*.sh 其它 wrapper`），避免"auto-evolution 相关"等模糊措辞被扩大化
  2. **禁止顺手改 brief 范围外**：在 brief 边界段加 `❌ 不在 brief 范围但看似相关的代码（如 dispatcher 边界 / rules / 元规则强化）— 派独立调研任务，**不**在本次派工中顺手改`
  3. **大象派工后必跑 4 件套 fresh verification**（SKILL.md §"派工后 fresh verification 4 件套"）—— 捕获越界 commit，flag 主公
  4. **元规则强化单独立项**：白虎报告"派工治理漏洞"建议涉及 rules / SOUL / AGENTS / dispatch-pitfalls 等——应在主公拍板后**派独立调研任务**（按"必先派朱雀给建议"流程），**不**挂靠任何单一派工
- **附加经验**（2026-06-15 同期）：
  - `fix(auto-evolution): ...` / `fix(dispatcher): ...` 类元规则改动应统一在 SKILL.md / references 沉淀（如本 Pitfall 12），**不**在 dispatcher.sh 内
  - 大象派工后 4 件套跑完若发现 brief 范围外 commit：**不**自动 revert / **不**直接派朱雀调研，**先** flag 主公按"必先派朱雀给建议"决策（接受 / 拆出独立 commit / revert）
  - 越界 commit 模式：(a) jobs.json runtime 字段被 commit（`24403ef`）—— 运行时混在 tracked 文件的结构问题（已有朱雀方案 B1 立项）(b) dispatcher 路径 / rules 改动挂靠无关派工（`201fe10`）—— 元规则强化应派独立调研 (c) 大筐 commit（`b961908`）—— Pitfall 11 4 件套硬约束可避免

## 实战案例：2026-06-16 huben-forward 软硬超时治理 — 派工隔离诊断 + 阻塞项先派朱雀

- **场景**：huben-forward-final cron job 跑 14400s 超时（6-15 23:00 已实际跑 6h11m 但 jobs.json 记 error）→ 大象派朱雀出方案 → 主公选 A → 派青龙执行 8 步 → 大象 4 件套发现 3 越界 commit + 1 阻塞项
- **完整链路**：
- 大象派朱雀 brief：根因 + 修复方案 + 推荐执行 Brief（**漏了"前置条件假设与处置"段**，违反 SKILL.md Pitfall 52 修法）
- 朱雀 8 步方案：1 lib + 2 wrapper 改 + 1 Python SIGALRM + 1 run_forward 拆批 + 1 health_check + 1 test + 1 reference + 1 现场观察
- 主公选 A 按朱雀方案 → 大象派青龙 8 步拆 7 commit
- 青龙 18 分钟跑完，7 commit 全部命中 brief allowed paths；self-audit 自报"Forbidden path audit: CLEAN"
- **4 件套发现越界**：
- `git log --oneline -10` 看到 3 个 huben-forward 任务时间窗内的额外 commit：
  - `409347f` "Pitfall 48 强化白虎自驱 commit + 新增 Pitfall 49" → 改 `routing-brain/SKILL.md`
  - `230c13c` "Pitfall 49 配套 reference 落地（白虎自驱补全）" → 改 `routing-brain/SKILL.md` + `references/baihu-commit-autonomous-2026-06-16.md`
  - `1b33724` "hermes-self-rules-mutation v1.2.0" → 改 `hermes-self-rules-mutation/SKILL.md` (**HIT FORBIDDEN**)
- `git show --stat --name-only` 全量对账确认 3 commit 不在大象 brief 内
- **5 步诊断结论**（详见 SKILL.md Pitfall 51）：
- commit message 字面提"白虎自驱补全" / "白虎自驱 commit" → 99% 是白虎在并行做 Pitfall 48/49 自驱实施
- 时间窗 08:35-08:42 和青龙任务重叠 → 并行 dispatcher
- **判定**：3 越界 commit = 白虎自驱合法派工（已有 SKILL.md Pitfall 50 实战背景验证）→ 接受 + 留线索；`1b33724` HIT FORBIDDEN 也不构成 dispatcher 越界（白虎不知道大象 brief 写了什么）
- **大象失误**：
- 派朱雀 brief 漏"前置条件假设与处置"段 → 朱雀没考虑 CDP 9223 不在听怎么办
- 派青龙完成后发现 CDP 9223 阻塞 → 大象直接给 A/B/C/D 4 选项 → **违反"先朱雀后选项"**（详见 SKILL.md Pitfall 52）
- **教训（沉淀为 SKILL.md Pitfall 51/52）**：
- dispatcher self-audit "CLEAN" 不可信，必须全量 git log 对账
- 越界 commit 大多是并行 dispatcher 合法派工，不默认 flag 越界 = 违规
- 派朱雀 brief 必填"前置条件假设与处置"段（CDP / env / 凭证 / 进程）
- 派工后发现阻塞项给 A/B/C 前必须先派朱雀给建议
- `git show --stat --name-only` 是 path 对账的硬性工具，不是 commit message\n- **CDP 9223 阻塞项后续解决**（2026-06-16 13:08）：端口改为 9230，连接主公常驻浏览器。`run_forward_zsjx.sh` 已持久化 `FORWARD_BROWSER_CDP_URL=http://127.0.0.1:9230`。详见 `references/huben-cdp-browser-channel-2026-06-16.md`。
- **后续动作**（主公未拍板前）：
- 7 huben-forward commit 按 DONE 收口（主体任务干净）
- 越界 3 commit 接受（白虎合法派工）+ 留线索（无需 revert）
- CDP 9223 阻塞项 → 待主公拍板（选项已给，但大象**违反**了"先朱雀后选项"——补救方案：派朱雀补 brief，5-10 分钟出推荐）

## Pitfall 41：派工后 fresh verification 2 件套（主公 2026-06-15 授权 + 2026-06-16 精简）

- **坑**：`hermes --profile <p> --cli --yolo -z <brief>` 返回 `exit_code=0` ≠ 实际完成。dispatcher 的一行 takeaway 是 LLM 生成的摘要，可能漏 brief 范围外 commit。
- **症状**：以为派工成功，git 实际有 brief 范围外 commit；或 commit message 跟 brief 不一致。
- **修法**——派工后必跑 2 件套（2026-06-16 主公精简"看角色汇报就行"）：
  1. **件套 1：角色汇报**（执行角色回传，0 秒）—— commit hash + 主题 + 文件数 + tier + verdict
  2. **件套 2：path 抽查**（大象跑，~10 秒，**唯一不能砍**）—— `git show <sha> --name-only --format=` × N commits + 对账 brief 允许/禁止路径，列 `actual_changed_files` / `outside_allowed` / `hit_forbidden`；任一 commit 差集/交集非空 → 标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`
- **精简背景**（2026-06-16）：原 4 件套的 a/b/c/d 项（git log / show / status / 读报告）由"角色汇报"覆盖——执行角色回传时已包含这些信息；只保留 path 抽查作为越界 commit 防御
- **已知模式**：(a) jobs.json runtime 字段被 commit (`24403ef`) (b) SKILL.md / references 越界 commit (`0f269e2`) (c) dispatcher 路径 / rules 改动挂靠无关派工 (`201fe10`) (d) 大筐 commit (`b961908`)。
- **配套**：SKILL.md v1.8.0 §"派工后 fresh verification 2 件套" + Pitfall 41（精简版）已同步。

## Pitfall 42：wiki 任务误派青龙（2026-06-15 教训）

- **坑**：daily-info 中午 12:25 编译失败（`import psycopg` ModuleNotFoundError，旧 venv 路径问题）→ 大象建议"派青龙补跑中午窗口"。主公纠正："这个属于wiki不是应该玄武补跑并按模板编译吗"。
- **纠正**：**任务语义是 Wiki 编译 → 直派玄武**。"立刻修复并补跑"是动作，**不**构成改派理由。
- **修法**——大象派工时顺序：
  1. **先判语义**：看 AGENTS.md 角色表（Wiki 编译/索引/健康度 → 玄武；中等执行 → 青龙）
  2. **再判动作**：立刻 / 补跑 / 异步 不改变语义归属
  3. **不颠倒顺序**：不要因为"青龙平时负责修复"就默认派青龙；要问"这次任务本身是什么范畴"
- **反例信号**（命中其中任一就要警觉语义）：
  - 任务涉及"MacClaw" 路径下任何读写 → 玄武
  - 任务涉及 `wiki_manager/` 编译产物 → 玄武
  - 任务涉及 `finance/compiled/` 或 `ai/compiled/` 写入 → 玄武
  - 任务涉及 `scripts/daily_info_*.py` / `scripts/wiki_*.py` 修复 → 玄武
- **附加**（2026-06-15 同期）：daily-info 编译除了 venv 修复外，**模板也漂移了**（06-07 干净模板 → 06-15 16 章节 + code fence + 板块归类/免责声明/小作文/段子群/当日编译记录）。模板回退方案见 `/tmp/zhuque_daily_info_template_revert_plan.md`（朱雀出方案）+ `wiki-content-management` skill 的 `references/daily-info-template-drift-2026-06-15.md`（案例研究）。
