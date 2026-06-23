---
name: pending-tree-rollup
description: 当 ~/.hermes/ 工作树里堆了大量未 commit 改动（来自多个 subagent / 多次派工），主公说"让白虎跑一次 review，pass 都 commit"或类似指令时使用。覆盖端到端模式：派白虎做整树审查 → 按白虎拆分建议分批 review_gate + commit → 处理 FAIL 项（派朱雀评估）→ 处理待主公确认项。**不是**单文件改动（走 review_gate.sh 一次就够）；**不是**脚本代码改动（走 hermes-review-gate skill）；**不是**新派工（走 hermes-multi-role-system skill）。本 skill 是把上述多个 skill 串起来的"工作树清理场景"。
---

# Pending Tree Rollup — 全工作树审查 + 分批 commit 收口

工作树里堆 20+ 项未 commit 改动（多数是 subagent 没 commit 的产物）是常见状态。**核心矛盾**：不能"一把全 commit"（可能含破坏性脚本 / provider 切换 / 未审查的 cron 变更）；也不能让堆着不动（违反主公"派工后立即 review+commit 不堆"治理原则）。本 skill 给出一套 canonical 流程。

## 触发场景

- 主公说"让白虎跑一次所有未commit变动的review，pass都统一commit"（最常见）
- `git status --short | wc -l` 返回 ≥ 15
- 多 subagent 跨多次派工留下混合 tier 改动（config.yaml / cron / scripts / SKILL.md / untracked 混杂）
- 单条 review_gate 跑不动（paths 太多 + tier 判定不能靠自动检测）

## 端到端步骤（6 步）

### Step 1：工作树画像（自己做的，< 30 秒）

```bash
cd ~/.hermes
git status --short                                          # 总数
git diff --stat                                              # modified 体量
git ls-files --others --exclude-standard | wc -l             # untracked 数
git diff | grep -iE 'api[_-]?key|secret|token|password|provider:|model:' | head -20  # 是否有 provider/密钥变更
```

目的：判断有没有高风险点（provider 切换、密钥泄漏、cron 任务变更、新模块脚本）。这些是给白虎 Brief 时要重点标注的。

### Step 2：派白虎做手动整树审查（**不**跑 review_gate 46 次）

白虎 = `~/.hermes/profiles/baihu`（主模型 kimi-k2.7-code，本地 qwen27b fallback）。Brief 模板见 `references/whites-tiger-brief-template.md`。核心要点：

- 明确"手动审查，不跑任何脚本"，避免白虎触发副作用
- 要求白虎按文件类型判 tier（high/medium/low）而不是逐文件跑 review_gate
- 要求三分法报告：**PASS（可 commit） / FAIL（需拆分或拒绝） / 待主公确认（高后果）**
- 要求白虎给"拆分 commit 建议"清单（5–9 个 commit 粒度为宜）
- 边界：不 commit、不修改、不切换 default profile、不跑副作用脚本

派工命令：

```bash
PROMPT=$(cat /tmp/baihu_brief.md) && hermes --profile baihu chat -q "$PROMPT" -Q --max-turns 25
```

**必须 background + notify_on_complete=true**（审查 5–15 分钟）：

```bash
# background=true, notify_on_complete=true, timeout=1800
```

白虎跑完通知回来 → 用 `process(action='log', session_id=...)` 拉完整 stdout（首次通知会被截断）。

### Step 3：分批 review_gate + commit（按白虎拆分建议合并）

**核心：白虎的"拆分 commit 建议"是合理粒度。** 把 low 等级多文件合并为 1–2 个 batch；medium 拆 1–3 个 batch；high 单独。

对每个 batch：
1. 把路径写到 paths.txt（一行一个）
2. `PATHS=$(tr '\n' ' ' < batch_paths.txt) && git add $PATHS`
3. 跑 review_gate：
   ```bash
   REVIEW_TIER=low|medium|high \
     CODEX_REVIEW_PATHS="$PATHS" \
     CODEX_REVIEW_AUTO_COMMIT_PATHS="$PATHS" \
     bash scripts/review_gate.sh
   ```

review_gate 完成后会**自动 crystallize Rainevo atoms + 自动 commit**。每批一个 commit，不要把不同 tier 混批。

### Step 4：批间 fresh verification（**关键 pitfall**）

每跑完一个 batch 的 commit，立刻 `git status --short` 重核：

```bash
git status --short
```

**为什么**：subagent 在你跑 batch 的间隙（30–60 秒）可能会改动工作树（典型：另一个 subagent 跑 review_gate 前已经做了 review、改了文件、或新的批改又落下来）。这些改动：
- 不在白虎审查范围内
- 不在你的 PATHS 里
- 但 git status 会显示成 modified

漏掉这些 → 后续 batch commit 时被一起带走，破坏审计链。

**正确处理**：
- 如果冒出"白虎没审查过的新改动" → 单独跑一次 review_gate（按改动大小选 tier）+ commit
- 如果冒出"已经 staged 的改动被 reset" → 重新 stage + commit
- 期望的状态：每跑完一个 batch，`git status --short` 应该只剩剩余未 commit 项 + 处理过的项

### Step 5：FAIL 项处理 → 派朱雀评估（不直接拒绝，不直接 commit）

白虎报告 FAIL 项（如破坏性脚本）**不要**直接 `rm` 或直接 commit。按主公偏好"让朱雀处理"：

```bash
PROMPT=$(cat /tmp/zhuque_brief.md) && hermes --profile zhuque chat -q "$PROMPT" -Q --max-turns 20
```

朱雀 Brief 要明确：
- 只读评估 + 出方案（朱雀默认禁用 code_execution/delegation/cronjob/memory）
- 输出方案 A（删除） / B（改只读审计） / C（保留原样）三选一 + 推荐
- 不替主公做决定
- 阅读相关 SKILL.md / references/ 上下文（白虎报告里会列出）

朱雀跑完 → 把方案给主公拍板 → 大象按主公决策执行。

### Step 6：待主公确认项 → 单独问主公

白虎把"高后果"项单列出来（典型：config.yaml provider 切换、cron/jobs.json 运行时状态）。**不要替主公拍板**。一次问完所有待确认项，给朱雀建议 + 选项。

## 关键 Pitfalls

1. **白虎 Brief 里必须禁止"逐文件 review_gate"**：46 次 review_gate 太慢，白虎会 timeout。让白虎**手动审查一次**（读完所有 diff + untracked 文件），按文件类型分组判 tier，per-file 给 verdict。这是本 skill 区别于"直接 review_gate 跑 46 次"的核心。
2. **path file 用 `tr '\n' ' '` 转空格再传给 git add**：直接 `git add p1,p2,p3` 会被 shell 当成一个超长 path。一定要用 `tr` 转。
3. **批间必跑 fresh `git status --short`**：见 Step 4。这是本 skill 最容易踩的坑。**漏一次就破坏审计链**。
4. **白虎不切换 default profile**：白虎在 baihu profile 下工作，不动 default config.yaml（即使 default 有改动）。改 default 是主公权限。
5. **每个 batch 一个 commit message**：用白虎建议的 commit 标题（白虎报告末尾的"拆分 commit 建议"段）。不要把多个 batch 的 PATHS 合并到一个 commit，否则回滚粒度变粗。
6. **review_gate 的 --uncommitted flag 不要用**：本 skill 走"git add 显式 stage + CODEX_REVIEW_PATHS 限定"，不走"全工作树 uncommitted 自动 stage"。后者会误把别人的改动一起带走。
7. **PASS / FAIL / 待主公确认 三分不能合并**：FAIL 项不能塞进 PASS commit（即使白虎说"可考虑"）。待主公确认项也不能塞进 PASS commit（即使主公后续确认了，也要单独 commit 留痕）。
8. **白虎报告里 `--untracked` 的整目录要展开**：白虎报告写 `skills/finance/` 不算数，实际 git add 时要 `git add skills/finance/`（目录形式），不要 `git add skills/finance` 单文件。
9. **review_gate 跑完后立刻看 exit code + tail**：review_gate 在某些场景会 silently 跳过 commit（如果 RAINEVO_TASK 失败但 pass verdict）。tail 30 行检查 `Auto commit: done (<sha>)` 字符串存在。

## 验证（rollup 完成后）

```bash
# 1) git log 显示新增 N 个 commit（每个 batch 一个）
git log -10 --oneline

# 2) git status 只剩主公已确认保留 + FAIL 项等朱雀方案
git status --short

# 3) crystallize atom 数与 commit 数匹配
# 每 commit 4 atom（pass / tier / files / commit=pending）
# review_gate 跑 N 次 → Rainevo queue 应有 4N 条新 atom
ls -la ~/.hermes/state/rainevo/pending_fusion_write.jsonl
```

## 关联 Skills

- `hermes-multi-role-system` — 派工到 baihu / zhuque profile 的基础
- `hermes-review-gate` — review_gate.sh 的 tier/env-var 机制
- `hermes-routing-brain` — 是否需要派工的判断入口（本 skill 是 L1 直派白虎，不需要走 routing-brain 的全部分析）

## 关联 References

- `references/whites-tiger-brief-template.md` — Step 2 Brief 模板（可直接复用）