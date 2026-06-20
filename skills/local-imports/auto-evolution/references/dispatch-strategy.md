# Dispatch Strategy Reference

> 三件套防护汇总：brief guard + idempotency + 27B scope check。
> 2026-06-20 创建，整合 SKILL.md §Run Modes 中分散的 guard 逻辑为单一索引。

## 1. Brief Guard（派工前 · 大象侧）

**目的**：防止 N≥5 项/轮的 brief 进入单个 27B session 导致 context compaction 中断。

**触发**：大象写好 / 读到 brief 后，**派工前**主动 grep 检测。

**检测逻辑**（5 行伪代码）：

```bash
BRIEF_FILE=/tmp/<brief>.md
n_items=$(grep -cE '^[0-9]+\.\s' "$BRIEF_FILE")                         # numbered list 计数
n_kw=$(grep -ioE '([5-9]|[1-9][0-9]+)\s*(项|轮|round)' "$BRIEF_FILE" | grep -oE '[0-9]+' | head -1)
if [[ "$n_items" -ge 5 || "$n_kw" -ge 5 ]]; then echo "BLOCK: N>=5 → 拆成 N 个 manual_single 串行"; fi
```

**命中 → 建议文案**：
"Brief 检测到 N≥5 项/轮，27B 单 session context 会在 mid-run 被 compaction 中断（2026-06-19 实证：7 项在 F2 中断）。建议拆成 N 个 manual_single 串行：逐项写 brief → 逐项派工 → 逐项 review_gate+commit。"

**权威来源**：`skills/devops/hermes-routing-brain/SKILL.md` §Brief Guard。

## 2. Idempotency Guard（派工后 · 27B 侧）

**目的**：防止同一 manual_single brief 被重复派工后 27B 重新 apply patch 产生 duplicate commit。

**触发**：27B 收到 brief 后、fresh verification / Patch Loop **之前**（最早检查点）。

**检测逻辑**（伪代码）：

```bash
if [[ -n "${brief_expected_commit_hash:-}" ]]; then
  last=$(git log --oneline -1 -- <allowed_files>)
  if [[ "$last" == *"$brief_expected_commit_hash"* ]]; then
    echo "already done at $brief_expected_commit_hash, skip re-dispatch"
    exit 0   # outcome=no_change, reason="already landed at <hash>"
  fi
fi
```

**要点**：
- Key on `brief.expected_commit_hash` scoped to `allowed_files`（不是全 repo）
- 无 `expected_commit_hash` → guard no-op（首次运行）
- `exit 0` = outcome `no_change`（非 `success`）
- 用 `git log -- <allowed_files>` 而非 `git status`（工作树有 pre-existing M 噪声）

**权威来源**：SKILL.md §Run Modes → "manual_single idempotency guard"；详见 `references/manual-single-preflight.md`。

## 3. 27B Scope Check（commit 前 · 大象 2 件套）

**目的**：防止 27B 越权 fix 超出 brief 字面范围（改了 allowed_files 外的文件）。

**触发**：大象收到 subagent 回执后、accept commit 之前。

**检测逻辑**：

```bash
# 件套 1: 角色汇报（执行角色回传 commit hash + 主题 + 文件数 + tier + verdict）
# 件套 2: path 抽查（大象跑，~10 秒，唯一不能砍）
git show <sha> --name-only --format=
# 对照 brief 允许/禁止路径 → 列 actual_changed_files / outside_allowed / hit_forbidden
```

**要点**：
- 用 `git diff --cached --stat`（staged 部分）判断 scope，**不**用 `git status`（含 pre-existing working tree 噪声）
- 任一 commit 差集/交集非空 → 标记 `DONE_WITH_CONCERNS` 或 `BLOCKED`
- 大象必跑，不可由 27B 自报替代

**权威来源**：`skills/devops/hermes-routing-brain/SKILL.md` Pitfall 41（派工后 fresh verification 2 件套）；`references/manual-single-preflight.md` §27B scope check。

## 三件套关系

| Guard | 时机 | 执行者 | 防止什么 |
|---|---|---|---|
| Brief Guard | 派工**前** | 大象 | N≥5 brief 进入单 session → compaction 中断 |
| Idempotency Guard | 派工**后**、write **前** | 27B | 重复派工 → duplicate commit |
| 27B Scope Check | commit **前** | 大象 | 27B 越权 fix → 越界 commit |

三者互补、不替代。Brief Guard 是前置（不派就不需要后两个）；Idempotency 是中置（已经派了但还没写）；Scope Check 是后置（已经写了但还没 commit）。

## 实证背景

- **2026-06-19**：manual_multi_round 7 项在 F2 被 "13 compacted messages" 中断（~4.5h wall time）。根因：大象未检测 brief N≥5，直接派 7 项到单个 27B session。→ Brief Guard 的直接起因。
- **2026-06-19**：同一 brief 重派后 27B 重新 apply patch 产生 duplicate commit。→ Idempotency Guard 的直接起因。
- **2026-06-19**：27B 越权 fix heredoc 根因（超出 brief 字面"只加 diagnostics"），commit 改了 allowed_files 内但 brief 字面外的内容。→ Scope Check 2 件套的验证场景。
