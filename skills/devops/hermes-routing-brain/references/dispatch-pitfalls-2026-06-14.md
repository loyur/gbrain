# 派工 pitfall 集（2026-06-14 累积）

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
