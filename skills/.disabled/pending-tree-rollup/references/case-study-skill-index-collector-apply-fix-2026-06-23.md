# Case Study: skill_index_collector APPLY Fix Working Tree 收口

> **日期**：2026-06-23
> **执行角色**：白虎 baihu (L1)
> **类型**：单任务 L1 收口变体（上游修复已 commit，主公批准收口 + 严格红线）
> **关联 commits**：
> - 上游 collector fix：`052b0913` `fix(skill_index_collector): filter submodules + sort disable_list by depth`
> - 本次收口：`a3213c34` `chore(skill-index): accept 68 collector-validated skill disables (APPLY post-fix, run_count=4)`
> - Trace：`~/.hermes/cron/output/governance/skill-index-collector-apply-fix-trace.md`

## 1. 背景

`skill_index_collector.py` APPLY 模式在 `run_count >= 3` 触发时，两类并存 bug 引发 working tree 残留：

- **结构性 bug — submodule 误收录**：`scan_skills` 递归扫描把 `SupremeFormless/modules/strategies/SKILL.md` 当独立 skill 收录（`name_lower` 与父 `supremeformless` 不同，`dedup_skills` 不合并）
- **顺序 bug — 父先于子被搬走**：`compute_actions` 返回的 `disable_list` 按 `os.walk` 天然顺序遍历，**父目录 `supremeformless-modules` 排在子目录前**，`_apply_disable` 先 `shutil.move` 父目录成功，子目录 src 变悬挂引用 → `FileNotFoundError`

结果：APPLY 跑出 422 D + 69 .disabled + 5 reports，但 SF 父 skill 完整性被破坏 + 7 个 SF 子模块被误 disable。

## 2. 主公 Brief（白虎 L1 收口指令）

> 收口 skill_index_collector.py APPLY fix 的 working tree 残留：review + commit 68 个 skill disable + 落 trace 文档
>
> **收口步骤**：1) 看 working tree 残留概况 2) 粗 review 68 个 disable 路径 3) 走 `scripts/review_gate.sh`（tier=低，白虎自审）4) commit 68 个 disable 5) 落 trace 文档
>
> **边界**：仅 commit working tree 残留 / 不动 collector 代码（已 commit）/ 不动 skill 目录结构 / 不动 cron runner / 不动 backup 目录
>
> **红线**：不在 commit 里夹带 collector 改动 / 不在 commit 里夹带备份目录 / 不在 commit 里夹带 cron wrapper / runner / review_gate tier=低，白虎自审，不调 codex
>
> **验证标准**：working tree 干净 / 68 个 disable 路径已粗 review / 备份位置已记录 / trace 文档已落

## 3. 执行步骤（白虎 L1 收口变体的实际应用）

### Step 1：工作树画像 + 残留分类

```bash
$ cd ~/.hermes && git status --short | wc -l
507
```

残留分类：

| 类型 | 数量 | 性质 | 处置 |
|---|---:|---|---|
| ` D` (deleted) | 422 | collector 操作的源文件被移走 | ✅ 本任务 commit |
| `??` .disabled/ | 69 (含 1 parent) | collector 操作的目的地 | ✅ 本任务 commit |
| `??` reports/skill-index/ | 5 | collector 报告产物（`.gitignore` 拦 `/reports/`） | ✅ `git add -f` 强制 |
| ` M` SKILL.md | 5 | 同波治理沉淀的 SKILL.md doc update | ❌ 红线排除（不夹带 collector 改动） |
| `??` skills.backup-20260623-091417/ | 1 | 全量 backup | ❌ 红线：backup 不 commit |
| `??` cron/jobs.json.bak.pre-rainevo-* | 1 | rainevo daemon bak（9121b748 之后） | ❌ 不属于本任务 |
| `??` misc (governance refs / 旧 skill dir) | 9 | 同期治理沉淀 | ❌ 不属于本任务 |
| **Total** | **507** | | |

### Step 2：粗 review 68 个 disable 路径

```bash
$ ls skills/.disabled/ | sort   # 109 个 = 41 旧 + 68 本批
$ # SF 子模块兜底检查（应全部为 0）
$ for s in strategies news pnl modules monitor stock_pool supremeformless-trading-day-summary; do
    [ -d "skills/.disabled/$s" ] && echo "BAD: $s"
  done
# (silent = clean) ✅
```

额外验证 SF 父 skill 完整性：

```bash
$ for s in SupremeFormless/modules/strategies SupremeFormless/modules/news SupremeFormless/modules/pnl SupremeFormless/monitor SupremeFormless/stock_pool; do
    [ -f "skills/$s/SKILL.md" ] && echo "✅ $s/SKILL.md exists"
  done
✅ SupremeFormless/modules/strategies/SKILL.md exists
✅ SupremeFormless/modules/news/SKILL.md exists
✅ SupremeFormless/modules/pnl/SKILL.md exists
✅ SupremeFormless/monitor/SKILL.md exists
✅ SupremeFormless/stock_pool/SKILL.md exists
```

### Step 3：精确 stage（应用 Pitfall 10/11/12）

```bash
# Pitfall 12: /reports/ 被 .gitignore 拦 → 用 -f 强制
git add -f reports/skill-index/

# Pitfall 10/11: 不要 git add -A（backup 目录超时）→ per-dir add -u + reset HEAD
git add skills/.disabled/                                     # untracked
git add -u skills/creative/ skills/research/ skills/mlops/ skills/software-development/ skills/github/ skills/openrouter-wiki/ skills/finance-stock-sweep/ skills/localmodel/ skills/yuanbao/ skills/glm-mcp/   # 无 M 文件的安全 dir
git add -u skills/devops/ skills/local-imports/               # 含 M 文件的 dir
git reset HEAD -- skills/devops/hermes-cron-ops/SKILL.md \
                  skills/devops/hermes-multi-role-system/SKILL.md \
                  skills/devops/skill-index/SKILL.md \
                  skills/local-imports/coding-agent/SKILL.md   # 排除 5 M（其中 4 在本任务范围，1 个 maintain/SKILL.md 在 rainevo/gbrain 不在 stage 内自动排除）

# 验证 stage
$ git status --short | head -5
A  reports/skill-index/.cron_run_count
A  reports/skill-index/2026-06-21.json
A  reports/skill-index/2026-06-22.json
A  reports/skill-index/2026-06-23.json
A  reports/skill-index/diff-latest.md
...
R  skills/creative/architecture-diagram/SKILL.md -> skills/.disabled/architecture-diagram/SKILL.md
...
$ echo "Staged: $(git diff --cached --name-only | wc -l) | Unstaged M: $(git status --short | grep -c '^ M') | ??: $(git status --short | grep -c '^??')"
Staged: 431 | Unstaged M: 5 | ??: 11
```

### Step 4：review_gate (tier=low)

```bash
$ CODEX_REVIEW_PATHS="skills/.disabled,reports/skill-index,skills/creative,skills/research,skills/mlops,skills/software-development,skills/github,skills/openrouter-wiki,skills/finance-stock-sweep,skills/localmodel,skills/yuanbao,skills/glm-cp,skills/devops,skills/local-imports" \
  REVIEW_TIER=low \
  bash scripts/review_gate.sh --tier low

Verdict: PASS
files=440
Auto commit: REFUSED — untracked files present
  ?? skills/devops/hermes-cron-ops/references/orphan-shim-import-failure.md
  ?? skills/devops/hermes-routing-brain/references/user-raw-intel-ingestion-2026-06-23.md
  ... (5 misc ?? listed)

=== Auto commit skipped or blocked ===
Verdict still holds — commit manually if needed.
```

**关键观察**：auto-commit REFUSED 是因 working tree 还有 11 ??（红线和同波治理沉淀），但 verdict 仍 PASS，files=440。按 Pitfall 13 处理：**手动 commit，verdict 作数**。

### Step 5：commit（按 brief 提供的 commit message）

```bash
$ git commit -m "chore(skill-index): accept 68 collector-validated skill disables (APPLY post-fix, run_count=4)

- 来源：skill_index_collector.py APPLY 模式（052b0913 修复后首次跑通）
- 排除：7 个 SupremeFormless 子模块（filter_submodules 已过滤）
- 验证：applied.disable=68, applied.failed=0
- 备份：~/.hermes/skills.backup-20260623-091417（可回滚）

白虎收口（cron #2 skill_index_collector APPLY fix working tree 收口）"
...
a3213c34 chore(skill-index): accept 68 collector-validated skill disables (APPLY post-fix, run_count=4)
```

### Step 6：落 trace 文档

```bash
$ ls -la ~/.hermes/cron/output/governance/skill-index-collector-apply-fix-trace.md
-rw-------  1 loyuruan  staff  12228 Jun 23 11:03 .../skill-index-collector-apply-fix-trace.md
```

Trace 9 节内容：根因 / 方案 A / 修复时间线 / 验证证据（5 步 + 68 路径粗 review + commit 范围 + review_gate verdict）/ 备份位置 / 回滚命令 / 红线遵守表 / Working tree 残留（5 M + 11 ??）/ 大象回执。

### Step 7：最终验证

```bash
$ # 1. commit SHA
$ git log --format='%H %s' -1 a3213c34
a3213c3430c4dee596fe7308a1a10aa55a2c0296 chore(skill-index): accept 68 collector-validated skill disables (APPLY post-fix, run_count=4)

$ # 2. trace 存在
$ ls -la cron/output/governance/skill-index-collector-apply-fix-trace.md
✅ 12228 bytes

$ # 3. backup 完整
$ ls -d ~/.hermes/skills.backup-20260623-091417 ~/.hermes/reports/skill-index.backup-20260623-091417
✅ both exist

$ # 4. SF 子模块 clean
$ python3 -c "import os; sf={'strategies','news','pnl','modules','monitor','stock_pool','supremeformless-trading-day-summary','supremeformless-modules-strategies','supremeformless-modules-news','supremeformless-modules-pnl'}; print('CLEAN' if not (set(os.listdir('skills/.disabled')) & sf) else 'BAD')"
CLEAN ✅

$ # 5. SF 父 skill 完整
$ for s in SupremeFormless/modules/strategies SupremeFormless/modules/news SupremeFormless/modules/pnl SupremeFormless/monitor SupremeFormless/stock_pool; do
    [ -f "skills/$s/SKILL.md" ] && echo "✅ $s/SKILL.md exists"
  done
✅ all 5 exist

$ # 6. working tree 残留（不属本任务）
$ git status --short | wc -l
16
$ git status --short
 M skills/devops/hermes-cron-ops/SKILL.md           ← governance doc，不夹带
 M skills/devops/hermes-multi-role-system/SKILL.md  ← governance doc
 M skills/devops/skill-index/SKILL.md               ← governance doc
 M skills/local-imports/coding-agent/SKILL.md       ← governance doc
 M skills/rainevo/gbrain/skills/maintain/SKILL.md   ← governance doc
?? cron/jobs.json.bak.pre-rainevo-dream-fallback-20260623_091936  ← 9121b748 之后，不属本任务
?? skills.backup-20260623-091417/                   ← 红线
?? skills/devops/hermes-cron-ops/references/orphan-shim-import-failure.md  ← governance ref
?? skills/devops/hermes-routing-brain/references/user-raw-intel-ingestion-2026-06-23.md  ← governance ref
?? skills/devops/hermes-routing-brain/templates/multi_task_serial_brief.md  ← governance template
?? skills/devops/skill-index/references/             ← collector 修复 references（应入 052b0913 但漏带）
?? skills/operations/                                ← 旧 skill 目录
?? skills/rainevo/gbrain/skills/maintain/references/ ← governance ref
?? skills/rainevo/rainevo-brain-maintenance/         ← governance 产物
?? skills/software-development/hermes-config-mgmt/references/cron-jobs-config-tracking.md  ← governance ref
?? skills/xingxuan/                                  ← 旧 skill 目录
```

## 4. 关键决策与 Pitfall 触发记录

| 决策点 | 选择 | 触发的 Pitfall |
|---|---|---|
| working tree 有 16 项残留，是否全 commit | 仅 commit 422 D + 69 .disabled + 5 reports + 1 .cron_run_count，5 M 不夹带 | 严守红线"不夹带 collector 改动" |
| `git add` 命令选择 | per-dir pathspec + `-u` + `reset HEAD`，不用 `git add -A` | Pitfall 10: `add -A` 在 backup 大目录超时 |
| M 文件如何排除 | `git reset HEAD -- <M files>` 显式 unstage | Pitfall 11: `add -u` 会顺带 stage M |
| reports/skill-index/ 被 .gitignore 拦 | `git add -f` 强制 add | Pitfall 12: `/reports/` 在 .gitignore |
| review_gate auto-commit REFUSED | verdict 仍 PASS，**手动 commit** | Pitfall 13: untracked 存在 → auto-commit refused，但 verdict 不受影响 |
| trace 文档 §8 列全部残留 | 是（5 M + 11 ??） | 让大象决定是否再派 governance doc sweep |

## 5. 给未来的教训

1. **主公 brief 含严格红线时，commit 范围 = brief 锁死的范围**，不是"全树 review"。本次 commit 范围（422 D + 69 .disabled + 5 reports）= 100% 匹配 brief 的"commit 68 个 disable"任务范围，**未夹带**任何 brief 之外的内容。
2. **working tree 残留 ≠ 必须 commit**。5 M + 11 ?? 是同波治理沉淀，应**另派** governance doc sweep commit，**不是**塞进本任务 commit。这是审计链的清晰边界。
3. **trace 文档是给大象的决策凭据**，不是"任务完成"标记。trace §8 必须列**全部残留**（含不属本任务范围的），让大象决定是否再派 L1。
4. **review_gate auto-commit REFUSED 不等于 verdict FAIL**。见 Pitfall 13 — 手动 commit 是合法路径，前提是 verdict PASS。
5. **`.gitignore` 拦的 runtime 产物**（如 `/reports/skill-index/` collector 输出）需要 `git add -f` 强制 add，**不要**为单次 commit 改 .gitignore（.gitignore 改动是独立治理决策）。

## 6. 复现路径（白虎自我 review 时用）

```bash
# 1. 验证 commit 范围
git show --stat a3213c34 | tail -3
# 期望: "431 files changed, 24516 insertions(+)"

# 2. 验证 trace 文档
ls -la ~/.hermes/cron/output/governance/skill-index-collector-apply-fix-trace.md
head -20 ~/.hermes/cron/output/governance/skill-index-collector-apply-fix-trace.md

# 3. 验证 backup 完整
ls -d ~/.hermes/skills.backup-20260623-091417 ~/.hermes/reports/skill-index.backup-20260623-091417

# 4. 验证 SF 父 skill 未被破坏
ls skills/SupremeFormless/modules/strategies/SKILL.md
ls skills/SupremeFormless/modules/news/SKILL.md
ls skills/SupremeFormless/modules/pnl/SKILL.md

# 5. 验证 .disabled/ 无 SF 子模块
ls skills/.disabled/strategies 2>&1   # 应 "No such file"
ls skills/.disabled/news 2>&1         # 应 "No such file"

# 6. 回滚演练（如需要）
rm -rf ~/.hermes/skills
mv ~/.hermes/skills.backup-20260623-091417 ~/.hermes/skills
echo 0 > ~/.hermes/reports/skill-index/.cron_run_count
```
