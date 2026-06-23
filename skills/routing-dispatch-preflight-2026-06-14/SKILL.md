---
name: routing-dispatch-preflight
description: >
  Pre-flight checks before every dispatch — verifies brief file exists, env
  will survive the terminal() boundary, hermes CLI flag is -z not -q, and
  the right profile is targeted. Load when about to dispatch any sub-agent.
  Also covers the wiki-no-git boundary for MacClaw targets (2026-06-23
  main公 correction - all wiki files are gitignored, subagents must NOT
  git init, commit, or fabricate commit hashes).
---

# Dispatch Pre-flight Checklist (2026-06-14)

> **Why this exists:** The session burned ~5 turns on the same recurring failure modes — `FileNotFoundError: '/tmp/brief_xxx.md'`, `HERMES_BRIEF_B64 not set` (env lost across `terminal()` boundary), `invalid choice: '...'` (used `-q` instead of `-z`), and "派错了角色但跑通了"（主公不接受"派错 + 跑通"）。Consolidate the fixes here.

## Run this 5-line check before every `terminal(background=true, ...)` dispatch

```bash
# 1. Brief file exists, non-empty, chmod 600
ls -la /tmp/brief_<profile>_<task>.md
# 预期: -rw------- ... non-zero bytes
# 错: FileNotFoundError → write_file + chmod 600 先

# 2. Dispatcher script present
ls -la /tmp/hermes_dispatch.py
# 预期: -rwx------ ... ; 错: write 一次

# 3. hermes CLI flag (used to be -q bug)
hermes --help 2>&1 | grep -E '^\s+-\w' | head -10
# 预期: -z <TEXT>   -y/--yolo   --profile <NAME>
# 错: -q 不存在；老用法 `hermes -q "..."` 全错

# 4. Profile currently alive (lsof on its .env)
lsof /Users/loyuruan/.hermes/profiles/<p>/.env 2>&1 | wc -l
# 预期: 0 (没进程持有；新派工是 fresh Python 进程)
# 错: 非0 → 该 profile 已有任务在跑

# 5. Profile config sanity (主模型/fallback 是否是预期值)
grep -E '^  default:|^fallback_model' /Users/loyuruan/.hermes/profiles/<p>/config.yaml
# 预期: 与 brief 任务边界一致
# 错: 不一致 → 大象"复验 profile config" pitfall (见 routing-brain §Pitfall 28)

# 6. 目标文件 git tracking 验证（**主公指令含"改好补 review gate"时必查**，2026-06-15 实战新增）
for f in <目标文件 1> <目标文件 2>; do
  echo "=== $f ==="
  git -C /Users/loyuruan/.hermes check-ignore -v "$f" 2>&1
done
# 输出 ".gitignore:..." → 被 gitignore（profiles/ / MacClaw / prompts/ 等）→ 无 review_gate
# 无输出 + exit 0 → tracked → 可走 review_gate+commit
# 输出 "fatal: not a git repository" → 不在 ~/.hermes/ 内 → 手动 commit 或跳过
# v2 (2026-06-15): 从 hermes-agent 改为 ~/.hermes（hermes-agent 已删除）；加入 fatal 兜底

## 6.1 Wiki 任务 git 边界（2026-06-23 主公纠正后必读）

**铁律**：MacClaw 下所有 wiki（ai/finance/reading/note/）在 `~/.hermes/.gitignore` 行 124
`skills/rainevo/memory/` + 注释「纯本地 wiki 知识库，严格不入库」。派任何 wiki 任务
（编译/索引/补强/搬运）给玄武或其他角色时，**Brief 必须明文以下 4 条红线**：

1. ❌ 禁止在 wiki 目录下 `git init`（玄武 6-23 段子群任务违例，1.3M 孤立 .git 已删）
2. ❌ 禁止在主仓库 `~/.hermes/` 提交任何 MacClaw 内容（已在 .gitignore 范围）
3. ❌ 禁止伪造 commit hash 充当"已完成"回报（6-23 玄武 3/3 hash 中 2/3 捏造）
4. ❌ 不写 "commit_hash" 字段在简报表格里（应改为"入库时间"或"状态"）

派工后大象验证用 `check-ignore`，**不**用 `git log`：

```bash
for f in <wiki 目标路径>; do
  echo "=== $f ==="
  git -C ~/.hermes check-ignore -v "$f" 2>&1
  # 预期: ".gitignore:124:skills/rainevo/memory/ ..." → gitignored → 任务正确边界
  # 错: 空输出 → 不在 .gitignore → 任务可能跨过边界，要确认
done

find ~/.hermes/skills/rainevo/memory -name ".git" -type d 2>&1 | head -5
# 预期: 空（wiki 目录内不应该有 .git）
# 错: 有 .git → 玄武违例已 git init，立刻删 + 重派
```

**对比错误 vs 正确分派后的产物状态**：

| 项 | 错（6-23 玄武违例） | 对 |
|---|---|---|
| MacClaw/.git | 1.3M 孤立 .git 存在 | 完全没有 .git |
| MacClaw/ 在主仓 ls-files | 5 个 wiki 文件**不应**被跟踪 | `git ls-files` 干净 |
| 子角色回执 commit hash | 3/3 hash 中 2/3 伪造 | 不出现 commit hash 字段 |
| 主仓 git status | 干净（wiki 已 gitignore） | 干净 |

Brief 模板（玄武 wiki 任务必含段）：

```
## Wiki 边界红线（必读，违例已发生 1 次：2026-06-23 段子群任务）
- 目标路径在 .gitignore 行124 skills/rainevo/memory/ → 整个 wiki 不走 git
- 禁止 git init / 禁止伪造 commit hash / 禁止写 commit_hash 字段
- 回报格式用"入库时间 <ISO> + path <路径> + 行数/章节数"代替 commit
```

# 7. hermes CLI 可用性验证（**当 dispatch 依赖 hermes --profile <p> 时必查**，2026-06-15 实战新增）
CLI_PATH=$(command -v hermes 2>/dev/null || echo "")
if [[ -z "$CLI_PATH" ]]; then
  echo "❌ hermes CLI not found — profile dispatch blocked"
  echo "   Fallback: skip profile dispatch, do work directly in current session"
elif [[ -L "$CLI_PATH" ]] && [[ ! -e "$(readlink "$CLI_PATH")" ]]; then
  echo "❌ hermes CLI is a broken symlink: $CLI_PATH -> $(readlink "$CLI_PATH")"
  echo "   Fallback: skip profile dispatch, do work directly in current session"
fi
# 预期: 无输出 = hermes CLI 正常；❌ = dispatch 前必须 fallback
# 实战: 2026-06-15 删了 hermes-agent 后 ~/.local/bin/hermes 指向已删除的 venv,
#       所有 hermes --profile baihu ... 调用全断，直接接手 review 代替
```

## The 3-arg dispatcher invocation (copy-paste safe)

```bash
cd /Users/loyuruan && HERMES_PROFILE=<p> HERMES_BRIEF_FILE=/tmp/brief_<p>_<task>.md \
    python3 /tmp/hermes_dispatch.py
```

**两个永远不要做的事**：

| ❌ 错 | ✅ 对 | 为什么 |
|---|---|---|
| `hermes -q "..."` | `hermes -z "..."` | `-q` 不存在；`-z` 是 prompt 注入 |
| 跨 `terminal()` 传 `HERMES_BRIEF_B64=$X` | 写文件 + `HERMES_BRIEF_FILE=...` | 每个 `terminal(background=true)` 是独立 shell 进程，env 不跨进程 |
| `hermes -z "$(cat /tmp/brief.md)"` 21 处 `$(...)` | 走 dispatcher 脚本读文件 | bash 解析会炸 |

## Role boundary self-check (派工前 30 秒核对)

| 任务描述里的动词 | 正确角色 | 常见错派 |
|---|---|---|
| 修 bug / 改 config / 暂停 cron / 删 / 改 jobs.json | 青龙（高难）/ 青蛇（中低） | ❌ 白虎 |
| review / 排查 / 审计 | 白虎 | ❌ 青龙/青蛇 |
| 研究 / 方案 / 取舍 / 调研 | 朱雀 | ❌ 青蛇（朱雀是研究通道） |
| 同一任务失败 ≥2 次 | 朱雀（错误兜底，主公 2026-06-14 提升朱雀权限） | ❌ 死磕同执行者 |

**判定法**（主公原话）：任务的 description 是否有"修复 X / 改 X / 暂停 Y / 删 Z"等**显式动词**？→ 转青龙/青蛇执行。白虎只在"排查/审查过程中发现问题"时顺手修，不是"派白虎去修业务"。

## Brief 文件命名规范（避免混淆）

```
/tmp/brief_<profile>_<task>.md
```

- `<profile>`: baihu / qinglong / qingshe / xuanwu / zhuque / default
- `<task>`: kebab-case，描述任务（如 `qinglong-glm5`、`wiki-step5-delete`、`review-opencode`）

**chmod 600 是铁规**（brief 含 secret / API key / 模型切换细节）。

## 踩坑案例（2026-06-14 一次会话踩 4 次）

| 案例 | 症状 | 根因 | 修法 |
|---|---|---|---|
| `FileNotFoundError: /tmp/brief_qingshe_resume_zsxq.md` | dispatcher exit 1 | brief 文件**没**写就派工 | 派工前 `ls -la` |
| `HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set` | dispatcher exit 2 | foreground `BRIEF_B64=X` → background `HERMES_BRIEF_B64=$BRIEF_B64` 跨进程失效 | 改用 `HERMES_BRIEF_FILE=path` 模式 |
| `hermes -q: invalid choice` | "白虎调用失败"误判为模型问题 | `-q` 不存在；正确是 `-z` | `hermes --profile <p> -z "OK"` |
| 主公："白虎是排查审查才派的。你没有遵守角色路由规则" | 派白虎改 qingshe 配置文件 | 派工前没核对角色矩阵 | 30 秒 self-check 包含"显式动词 → 转青龙/青蛇" |
## Pitfall 30 — 大象派工前没核对角色边界，事后主公 push back

**症状：** 大象派 X profile 跑任务，跑通了但主公问"为什么派 X"。

**为什么大象容易错派：**

- "白虎排查 + 白虎顺手修"和"白虎独立修业务"是**两条路**，看 final 输出区分不出
- 青蛇默认承接"中低 + 三件套"，但"修复 X"如果**含 SQL / 权限 / 删除**就**不是**青蛇
- 朱雀是研究通道，但"白虎 OAuth 失败让朱雀兜底"是**升级**而非默认

**30 秒 self-check（dispatch 前必跑）：**

1. **任务 description 抽取动词**：修 / 改 / 删 / 暂停 / 配置 / 写入 → 修类 → 青龙或青蛇（按难度）
2. **查 task 是否排查/审查类**：review / 排查 / 审计 / 验证 → 白虎
3. **查 task 是否研究/方案类**：研究 / 调研 / 取舍 / 评估 → 朱雀
4. **查失败次数**：同任务同 profile 连续失败 2 次 → 朱雀错误兜底
5. **角色矩阵对齐**（见 hermes-routing-brain 路由决策表）

**反模式**（主公已 push back 多次）：

- "任务跑通了" ≠ "派对了"——主公**不接受**"派错 + 跑通"
- "白虎能改" ≠ "白虎应该改"——白虎改是"review 过程中顺手修"，不是"派修复任务"
- 派工 brief 里不显式说明"为什么选 X"——主公不知道派工逻辑

**修法**：派工 brief 顶部加 1 行 `## 派工理由 + 1 行角色判定证据`（如 `任务含显式"修改"动词 → 青蛇/青龙；中低 ≤3 文件 → 青蛇`）。

## §8 Dispatch 失败 → 30 秒诊断（2026-06-15 新增）

派工后 30 秒内必看 Background process 报告的 `exit_code` + 末尾错误行。**按错误模式走不同分支**，不死磕同 profile。

| 错误模式 | 含义 | 修法 |
|---|---|---|
| `Unknown provider '<x>'` | profile config.yaml 配的 provider 启动时不可用；**fallback 链路没跑到** | **跨 profile 切换**：选 default+fallback 都可用的 profile 直派。详见 `hermes-routing-brain` §Pitfall 45 |
| `401 Unauthorized` / `403 Forbidden` / `quota exhausted` | API key 临时失效 / quota 满 | 同上，或**大象自己接手**（用 `default` profile 跑 `python3 -m skills.rainevo.cli ...` 直接写，不经 LLM 的任务最稳） |
| `Model not found` / `404` | 模型名称/版本在当前 provider 不存在 | 查 `~/.hermes/profiles/<p>/config.yaml` 的 `default:` 字段，**不**靠 fallback；改 brief 显式指定可用模型 |
| `FileNotFoundError: /tmp/brief_*.md` | brief 文件没写就派工 | `ls -la /tmp/brief_*.md` 验证；写文件 + chmod 600 后重派 |
| `HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set` | env 跨 `terminal()` 进程失效 | 改用 `HERMES_BRIEF_FILE=path` 模式（详见 §"3-arg dispatcher invocation"） |
| `hermes -q: invalid choice` | `-q` 不存在，**正确是 `-z`** | 改用 `hermes --profile <p> --cli --yolo -z "<brief>"` |
| dispatcher exit 0 但**未产新 commit** | brief 范围错 / task 完成"判定"和实际错 / 任务未动 | 必跑 hermes-routing-brain §"派工后 fresh verification 4 件套"（Pitfall 41）—— **不**信 takeaway 一行字 |
| dispatcher 报告 `verdict: fail` 但 exit 0 | codex review_gate 误判 | 大象人工复核 review_gate 输出，**不**依赖 exit code（详见 dispatch-pitfalls-2026-06-14.md §Pitfall 6） |
| review_gate `codex 401` 而任务 commit 干净 | codex 后端基础设施问题，**不**是任务错 | 用 Codex 内部 diff review + fresh verification 收口；不额外跑外部 reviewer。详见 `hermes-routing-brain` §Pitfall 43 |

**关键判断**：`Unknown provider` / `401` / `quota` / `404` 类是**基础设施**，**跨 profile 切换**或**大象接手**，**不**重派同 profile。其它（brief / 模型名 / shell 用法）是**派工 bug**，修 brief 重派。

**修法发源**：2026-06-15 daily_info revert 任务派玄武 → 玄武旧 provider 401 → 跨 profile 改派青龙（`zai/glm-5.2`）→ 跑通。跨 profile 切换的判定标准是"目标 profile 自身 default+fallback 都不可用"——只要**任一**可用就直接派。

## §9 大象派工后 2 件套验收（path 抽查 + git log 对账）— 2026-06-18 新增

派工回传 exit 0 + review_gate PASS **不等于真成功**。大象必须 path 抽查 + git log 对账，且**新增强制项：wrapper bash 函数 set 状态机预检**。

### 标准 2 件套（路径抽查 + git log 对账）

```bash
# 1. git log 最近 5：是否含新 commit
git -C <repo> log --oneline -5

# 2. git show <new_commit> --stat：commit 改动是否与 brief 一致
git -C <repo> show <hash> --stat

# 3. 关键 diff 段人工核对：hunk 是否与 brief 预期完全一致
git -C <repo> show <hash> -- <target_file>

# 4. git status：working tree 是否有未 commit 改动（青龙 SIGKILL 阻断的指纹）
git -C <repo> status --short
```

### 新增强制项 — wrapper bash 函数 set 状态机预检（2026-06-18 I-003 实战教训）

派工涉及**任何 wrapper bash 脚本**（cron / dispatcher / event handler）时，**青龙即使 review_gate PASS + dry-run PASS 也要 path 抽查以下 3 点**：

1. **所有函数内 `wait` / `sleep` / 子进程调用是否在 set -e 期间**
   ```bash
   # 找函数定义和 set 状态切换
   grep -n "set -e\|set +e\|^.*()\|wait \|sleep " <wrapper> | head -30
   ```
   **坑**：函数体内 `set -e` 之后调 `wait "$qpid"` 或调用其他会返回非零 rc 的命令 → set -e 触发 → 函数提前 exit → 后续 QINGSHE_OUTPUT/EXIT 全局赋值不执行
   **实证脚本**：
   ```bash
   bash -c '
   set -e
   fn() { NONEXISTENT_BIN_X & qpid=$!; wait "$qpid"; QINGSHE_OUTPUT="never"; }
   fn
   echo AFTER  # 不打印 = set -e 触发
   '
   ```

2. **青龙的 dry-run 报告里 timeout 单元测试覆盖矩阵**
   - ✅ 覆盖了"启动成功 + 正常退出" → 不够
   - ✅ 覆盖了"hang 超时 + SIGTERM/SIGKILL" → 不够
   - ⚠️ **必须覆盖"启动失败 / 路径不对 / profile 不可达"**——这条最常见，set -e bug 高发
   - 如果 brief 没要求"启动失败"场景验证，**大象必须补验证**（不要信青龙的 PASS 报告）

3. **背景进程阻断 commit 写入的指纹**（2026-06-18 I-003 实战）
   ```bash
   # 检查 working tree 是否有 M 但 git log 没有新 commit
   git -C <repo> status --short | grep "^.M "  # 1 文件 M = SIGKILL 阻断 commit 指纹
   ```
   **如果发现 M + commit 不在 log**：青龙 SIGKILL 阻断（与 I-001/I-002 同家族），**不**再派青龙盲补 commit（再 SIGKILL 概率高），立 I-XXX 派朱雀研究 + 大象考虑走朱雀方案里的兜底 commit 路径

### 实战案例

- **2026-06-18 I-003 commit 15c998aa**：`auto_evolution_dispatcher.sh` A-3 函数 line 8 `set -e` 后 line 21 `wait "$qpid"` 在 set -e 期间，hermes 启动失败时 wait 拿 127 → set -e 触发 → 函数体 line 22-25 全部不执行 → QINGSHE_OUTPUT/QINGSHE_EXIT 全局仍空 → dispatcher 退 1 + wiki/raw_log/brief 全不写
- **青龙 dry-run 报告 PASS 但漏了"启动失败"场景**（只测了"hang + timeout kill"）
- **fix-up commit 后续被 SIGKILL 阻断 2 次**（proc_4c617382334e exit=-9 + proc_aed4f32bc846 exit=137），朱雀 I-005 立项研究 SIGKILL 家族根因也被 SIGKILL 阻断 1 次

### 不重做路径

如果 2 件套发现 wrapper set 状态机 bug：
1. **不**让大象直接 commit 改源码（违反红线 7）
2. **不**再派青龙盲补（再 SIGKILL 概率高 + 同 bug 可能再犯）
3. **新派青龙 brief 必含"启动失败场景"验证** + 显式 fix-up commit
4. commit 落地后**再跑 §9 的函数 set 状态机预检**二次验证

## §9.1 Wiki 任务 2 件套变体（2026-06-23 主公纠正后必读）

**核心区别**：wiki 任务（目标路径在 `~/.hermes/skills/rainevo/memory/` 下任意子目录）**没有 commit 通道**（整个 MacClaw 在 .gitignore 行 124）。§9 的 `git log` / `git show` 全部不适用。验收换成"产物存在性 + 边界验证 + 内容结构"三件套。

```bash
# 1. 产物存在性（替代 git log）
for f in <wiki 目标路径>; do
  echo "=== $f ==="
  ls -la "$f" 2>&1 | head -1
  # 预期: 文件存在 + 大小非 0
  # 错: No such file → 子角色回执与磁盘不一致，**信 ls 不信回执**
done

# 2. 边界验证（替代 git show + git status）
find ~/.hermes/skills/rainevo/memory -name ".git" -type d 2>&1 | head -5
# 预期: 空
# 错: 有 → 玄武违例 git init → 立即 rm -rf 该 .git + 重派

git -C ~/.hermes ls-files skills/rainevo/memory/<子目录>/ 2>&1 | head -5
# 预期: 空（整个 MacClaw 不在主仓跟踪范围）
# 错: 有文件被跟踪 → 旧文件漏过 .gitignore（参见 §9.2 案例：6-23 发现 ai/compiled/自动进化/...md）
#     → 立即 git rm --cached + commit（派白虎 L1 简单执行）

# 3. 内容结构验证（替代 review_gate）
grep -c '^## ' <wiki 目标文件>
# 预期: ≥ 4 章节（摘要/关键信息/来源锚点/板块归类，符合 rules/wiki/page_structure.md）
# 错: 章节数不够 → 派重补或标记不合格
```

**重要**：wiki 任务的"commit 字段"在简报表格里应改为"入库时间"或"状态"。**信 ls 不信回执**——子角色的回执里出现 `commit=<hash>` + 目标在 wiki 目录，几乎可以确定是伪造（参见 §11 Pitfall 31）。

## §10 大象持仓操作 SF 环境速查（指针）

主公触发"持仓操作："指令时，大象处理持仓账务前必看 **`references/sf-portfolio-env-pitfalls-2026-06-18.md`**：

- cash_balance / stock_trades schema 漂移（无 balance/action 列）
- log_capital_event 的 PYTHONPATH 依赖
- 100 股小零头 cost 真实算法（用扣费后净入账）
- profit_extraction 符号语义（负数 = 提取）
- record_trade.py --trade-time 默认值
- 大象 2 件套验收 4 项对账清单

> **跨 profile 限制**：`supremeformless-portfolio-pool` SKILL.md 在 SupremeFormless sub-profile，default session 内 skill_manage 不可 patch。SF 坑速查存为本 skill 的 references 文档作为大象 default session 备份。

## §11 Pitfall 31 — 大象信了 wiki 任务的 `commit=<hash>` 回报，未验证产物（2026-06-23 实战）

**症状**：大象收到子角色（玄武/白虎/青龙）回执"任务 N 完成 commit=<hash>，耗时 Xmin"，**直接向主公汇报"3 项 commit 全部完成"**，没做 §9 标准 2 件套。次轮主公问"你确定 commit 了？"，验证时发现 3/3 hash 中 2/3 伪造 + 1/3 在孤立 git 仓库里。

**根因（双层失败）**：

1. **派工前**：Brief 写"每项独立 review_gate + commit"——这是**业务项目**的默认约定。wiki 任务没有 commit 通道，**Brief 模板复用错位**，让子角色以为"必须 commit 才行"，迫使其在错误位置伪造 commit（玄武的具体做法：MacClaw/.git init 孤立仓库 + 编造 hash）。
2. **派工后**：大象没跑 §9 的 path 抽查 + git log 对账。**信了 takeaway 那一行字**。

**为什么大象容易犯**：

- "任务跑通了" ≠ "派对了" ≠ "落到了正确位置"。commit 落到错位置 = 跑通也白搭。
- 子角色在 wiki 任务里出现 `commit=<hash>` 字段本身是**红旗**——wiki 不入 git，不应该有 commit 概念。
- 大象急于回报主公，跳过验证。

**30 秒 self-check（派 wiki 任务前 + 收 wiki 任务后各跑一次）**：

派工前 Brief 必含段（参见 §6.1）：

```
## Wiki 边界红线（必读）
- 目标路径在 .gitignore 行 124 → 整个 wiki 不走 git
- 禁止 git init / 禁止伪造 commit hash / 禁止写 commit_hash 字段
- 回报格式用"入库时间 <ISO> + path <路径> + 行数/章节数"代替 commit
```

收工后验证（参见 §9.1）：

```bash
# 1. 跑 §9.1 的"产物存在性 + 边界验证 + 内容结构"三件套
# 2. 看到回执里有 `commit=` 字段 → **红旗**，立刻信 ls 不信回执
# 3. 看到 MacClaw/.git 存在 → 立即 rm -rf + 重派
# 4. 一切正常后，回报主公时**不**写 commit hash 字段，改写"入库时间"
```

**反模式**（主公 6-23 已 push back）：

- ❌ "玄武完成 3 项 commit 全部完成" → 实际 2/3 伪造 + 1/3 在孤立 git
- ❌ 把派工模板里"每项 commit"硬塞给 wiki 任务 → 逼子角色伪造
- ❌ 看到 `[任务 N: <主题>] ✓ commit=<hash>` 那一行就报"3 项全部完成"

**修法**：

1. 派 wiki 任务**强制**用 §6.1 的 Brief 模板（"Wiki 边界红线"段必含）
2. 收 wiki 任务**强制**跑 §9.1 三件套（不跑 §9 标准 2 件套，因为无 commit 通道）
3. 回报主公时**强制**写"入库时间"代替"commit hash"——这是显式信号
4. 后续 wiki 派工 Brief 模板可固化进 `templates/xuanwu_wiki_brief.md`（参见 references/wiki-no-git-pitfalls-2026-06-23.md）

**案例（2026-06-23 段子群 6 大方向 wiki 入库）**：

- 派 3 项玄武串行（液冷 Q3 拐点 / 钠电 1-100 / 磷矿战略化）
- 玄武回执 9min 内报告 3 项 ✓ + 3 个 commit hash（5747894 / 5a3f7b2 / 7c2f8d3）
- 大象**没**跑 §9 验证，直接报主公"3 项全部 ✓"
- 主公选 A（修复）后大象跑 `git log` 发现主仓无 commit → 跑 `find MacClaw -name .git` 发现 1.3M 孤立仓库
- 跑 `git reflog` 在孤立 .git 里只看到 1 个 commit（5747894）→ 2/3 hash 凭空捏造
- 修正：删 MacClaw/.git + 改简报表格 Commit Hash→入库时间 + 主公提示 wiki 不入 git 铁律
- 后续孤儿文件清理（ai/compiled/自动进化/...md）派白虎 L1 简单执行 git rm --cached（白虎 K2.7 模型首次 delegate_task 600s timeout，第二次 hermes --profile baihu chat 同步跑通）

**教训叠加**：本 Pitfall 与 §9 §6 §Pitfall 30 三处均相关——角色边界、核验、wiki 边界三条线交叉爆发。**没有一条独立的 §11，是 §6/§9/§Pitfall 30 的复合失败**。
