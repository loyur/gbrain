# 派工载体决策 & Cron 调查手册

> 大象派工时的速查表。规则冲突以 `rules/routing.md` > `rules/roles.md` > AGENTS.md > 本参考。

## 一、派工载体决策树

| 任务特征 | 载体 | 备注 |
|---|---|---|
| 短同步子任务（<60s 预期）| `delegate_task` | 阻塞+回填，父会话可控 |
| 中长任务（≥1 min 预期）| `terminal(background=true)` + `notify_on_complete=true` | 不阻塞父，可继续派工 |
| 多 profile / 长任务 | 独立 `hermes --profile <name> chat -q ...` 进程 | profile 隔离 + 模型独立 |
| 定时 / 可重试 / 异步 | `cronjob` / `hermes cron` | 持久化、可观测、可手动 run |
| 需要 Kanban 跟踪 | Kanban dispatcher | 看板化交付 |

**核心边界：`delegate_task` 父会话有 ~600s 上限。** 父超时 ≠ 子失败（子任务在独立 terminal session 继续跑），但 ⚠️ 父会话无法继续派工、无 child 输出回流。

## 二、派工前时长预估（避坑）

| 任务类型 | 预期时长 | 推荐载体 |
|---|---|---|
| 外部 API 调用（ths_member / Tushare / 推送）| 中（1-5 min）| `terminal(background=true)` |
| Wiki 完整 compile（finance 全 tier）| 长（10+ min）| `terminal(background=true)` 或独立 hermes 进程 |
| 跑 LLM 评估 / 评分 | 中-长 | `terminal(background=true)` |
| 数据库迁移 / 大量写入 | 长 | 独立 hermes 进程 |
| 多文件 cross-module 修改 + 测试 | 中-长 | 独立 hermes 进程 |
| 单文件 typo / 单点 fix + 单测 | 短 | `delegate_task` |
| `delegate_task` 内部若跑 `bash -lc '... && python3 long_script.py'` | 长（**父会话被阻塞**）| ⚠️ 不要用 delegate_task |

## 三、派工后超时处理话术

当 `delegate_task` 600s 超时时，**先汇总主公而非自动重派**：

```text
派工已发出，父会话超时 ≠ 子任务失败
- 已派 <n> 个子任务（profile: ...）
- 父会话状态：⚠️ 600s 超时
- 子 session 状态：独立运行中
- 后续选项：1) 等子任务回报 2) 改派 background terminal 3) 改派 cronjob
```

### 3.1 主公说"重派"=换载体

当主公说"重派"（一两个字、不带"再发一次同载体"），**默认解读**：上一轮载体选错了（不该用 `delegate_task` 跑长任务），**立刻换 background terminal**：

```bash
# 1. 把完整 brief 写到文件
mkdir -p ~/.hermes/cron/fix_briefs
cat > ~/.hermes/cron/fix_briefs/<name>.md <<'BRIEF'
<完整 brief 内容，参见 templates/fix_brief.md>
BRIEF

# 2. 用 hermes --profile chat -Q 跑（不阻塞、不超时）
terminal(background=true, notify_on_complete=true)：
  HERMES_PROFILE=<p> hermes chat -Q -q "$(cat ~/.hermes/cron/fix_briefs/<name>.md)"
```

**不要再发一次 `delegate_task`**——那是把同样的错误重复一遍。**也不要用 `hermes cron run <job_id>`** 触发原 cron——那不会修 bug，只会重跑同一个错误。

主公说"重派"的标准动作：换载体 + 收紧 brief（参见 SKILL.md 常见陷阱 #8）。

## 四、Cron 调查手册

### 4.1 路径模式（关键纠正）

包装脚本 `prompt_preview` 字段显示 `scripts/cron/no_agent/*.sh` 是**相对路径**。真实位置：

| 字段 | 真实路径 |
|---|---|
| 包装脚本 | `~/.hermes/scripts/cron/no_agent/<name>.sh` |
| 详细运行日志 | `~/.hermes/logs/cron/no_agent/<job_id>_<timestamp>.log` |
| 输出摘要 | `~/.hermes/cron/output/<job_id>/<timestamp>.md` |
| jobs.json | `~/.hermes/cron/jobs.json` |
| Wiki 路由编译 log | `~/.hermes/logs/wiki_compile_router_cron.log` |
| Wiki run report | `~/.hermes/state/run_reports/wiki-route-<tier>-<domain>-*.json` |
| Wiki 编译产物 | `~/.hermes/skills/rainevo/memory/MacClaw/<domain>/compiled/<category>/<name>.md` |

### 4.2 错误溯源四步走

1. `cronjob list` → 找 `last_status: error` 的 job
2. `cat ~/.hermes/cron/output/<job_id>/<timestamp>.md` → 看 caller-side 摘要（exit code / last error line）
3. 若是 Wiki 类 → `tail -100 ~/.hermes/logs/wiki_compile_router_cron.log`
4. 若是脚本类 → 找 `~/.hermes/logs/cron/no_agent/<job_id>_<timestamp>.log` 详细 stack trace

### 4.3 派工 Brief 必带元素

派 cron 修复任务时，brief 必须包含：

- **Job ID + 错误原文**（从 `cron/output/` 摘要里抓）
- **包装脚本绝对路径**（`~/.hermes/scripts/cron/no_agent/<name>.sh`，**不是** `~/.hermes/cron/no_agent/`）
- **工作目录**（脚本内 `cd` 进去的位置）
- **详细日志路径**（区分 caller-side 摘要 vs 详细 stack）
- **期望产出**：修复 + 验证 + 单独 commit
- **验证方式**：`bash <script>.sh` 或 `python3 <script>.py` 的 exit code + 关键日志尾巴
- **commit message 草拟**

## 五、"单独 commit" 派工约定（主公偏好）

主公偏好：派工时 brief 必带 commit message + 单独 commit 约束。理由：
- 一次失败不影响其他 fix
- review_gate 范围明确
- 回滚粒度细

**brief commit 段硬约束**（2026-06-15 强化）——必须强制 4 件事，**否则 qingshe/qinglong 会塞大筐**（参考 b961908 案例）：

```text
5. 单独 commit（强制 4 件）：
   - 每改动独立 commit：写明 "commit 1: <msg1> | commit 2: <msg2>"
   - 指定 commit message 字符串（照抄 brief，不允许 "chore:" 缩写）
   - `git add` 明确文件（绝不 -A / --all），每个文件列出来
   - 工作分支：main / 当前分支，按 rules/gates.md 默认走
   - 验证 4 件套：git log --oneline -N + git show <sha> --stat + git status --short + git check-ignore
- **（5）禁止顺手改 brief 范围外 + 大象必跑派工后 4 件套 verify**（参考 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 12）：brief 显式列 `❌ 不动 X` 必须**逐文件 + 逐路径**；元规则强化（dispatcher 路径 / rules / SOUL）不挂靠单一派工，派独立调研；大象派工后必跑 4 件套 fresh verification 捕获越界 commit。
```

**反向反例**（2026-06-15）：brief 只写"❌ 不动 cron/jobs.json"但没指定 commit message + 没写"每改动独立 commit" → qingshe 塞 1 个大筐 "chore(hermes): commit reviewed runtime updates" 把 4 文件混进去（locale + jobs.json runtime + SKILL.md + references/）。**正确做法**：brief 写 `commit 1: "fix(auto-evolution): set UTF-8 locale..." 单独 commit; commit 2: "chore(gitignore): cover *.bak-*" 单独 commit` + 两次 git add 都明确单文件。

**追加反向反例**（2026-06-15 青龙 B 任务）：brief 列 5 commit 范围 + 显式 `❌ 不动 auto-evolution 相关`，但 qinglong 顺手 commit `201fe10 fix(auto-evolution): harden dispatcher review path contract`（改 `auto_evolution_dispatcher.sh` + 测试 +16 行）。4 件套 commit 粒度**不**足以阻止越界——必须补"❌ 不动 X 逐文件路径" + 大象 4 件套 fresh verification 捕获。详见 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 12。

## 六、Wiki compile 失败常见根因

| 错误信号 | 根因 | 处置 |
|---|---|---|
| `quality_gate.passed=false` + `duplicate_paragraphs` penalty | raw 被多次注入，去重逻辑失效 | A) 修 raw 去重 B) 修 compile 去重 C) 清 compiled |
| `size_gate.ok=false` + `oversize_files` | 单文件超 512KB | split 写入或排除 |
| `finance_category_unresolved` | raw 分类不识别 | 修分类规则 / 移动 raw |
| `returncode=1` + `output=(empty)` | 子进程早期崩，无 stderr 输出 | 看 wrapper log 拿到子进程启动 command |

派工给玄武（xuanwu）时，**先告诉他根因类别 + 三选一选项 + 让他自己验证**，不要替他做决策。

## 七、派工前自检清单（最后一遍）

派工前 30 秒过一遍：

1. ✅ 加载了 `hermes-routing-brain`？（如果跳过，立刻加载）
2. ✅ 任务时长预估 → 载体选对了吗？
3. ✅ Brief 包含：错误原文 + 路径 + 工作目录 + 详细日志 + 产出 + 验证 + commit message？
4. ✅ 难度分级明确（青蛇 / 玄武 / 青龙 / 朱雀）？
5. ✅ "单独 commit" 写进 brief 了？——**升级为 4 件套**（见 §五）：(a) 每改动独立 commit (b) 指定 message 字符串 (c) `git add` 明确文件（不 -A）(d) verify 4 件套 + **（5）禁止顺手改 brief 范围外**（Pitfall 12） + 大象 4 件套 verify
6. ✅ 是否需要 `notify_on_complete` / `terminal(background)` 而不是 `delegate_task`？
7. ✅ **wiki/git 范围判断**：本次改动涉及 wiki_manager/ 或 MacClaw/ 吗？走 git 还是不走？（SKILL.md / references/ 走 git；prompts/ 不走 git；MacClaw 数据不走 git。详见 `references/dispatch-pitfalls-2026-06-14.md` Pitfall 11）
8. ✅ **必先派朱雀给建议**（SKILL.md 30 秒自检 #9）：本次要给主公 A/B/C 选型吗？是 → 派朱雀出推荐 → 朱雀建议回来 → 再让主公拍板

走完才能派工。
