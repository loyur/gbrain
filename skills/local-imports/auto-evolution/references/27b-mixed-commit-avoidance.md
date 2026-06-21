# 27B Mixed Commit Avoidance + Reconcile Best Practice（2026-06-20 实战）

## Case Study: E1 commit ef99ef16 mixed commit

### 现象

- brief：`docs(auto-evolution+routing-brain): add brief guard for N>=5 manual_multi_round`
- brief 预期：~35 行 Brief Guard 段
- 实际 commit：
  ```
   skills/devops/hermes-routing-brain/SKILL.md        | 319 ++++++++++++++++++++-
   skills/local-imports/auto-evolution/SKILL.md       |   3 +
   .../auto-evolution/references/dispatch-strategy.md |  88 ++++++
   3 files changed, 407 insertions(+), 3 deletions(-)
  ```
- routing-brain SKILL.md 净增 +316 -3（**+281 行 v1.16 update 残留混入**）

### 根因

- hermes 0.17 update 后 working tree 有 ~282 行 M 残留（v1.14.0 → v1.16.0 + Brief 模板段）
- E1 brief 让 27B 加 Brief Guard 段（~35 行）
- 27B commit 时把 working tree M（v1.16） + 自己加的 Brief Guard 一起 stage + commit
- 27B 用 `git status` 判 scope 而非 `git diff --cached --stat`（违反 §Pitfall AE-5）

### 治理决策（主公 2026-06-20）

主公选 A：接受 ef99ef16 commit 不动（v1.16 + Brief Guard 合并 commit）
- 优点：v1.16 改动**终于进 git history**（之前是 uncommitted working tree 噪声）
- 缺点：commit message 不完美（没提 v1.16 update），git history 混合

### 后续 O2 commit cd11b4af（**守规矩**）

- 1 file changed, 60 +/1 -（**只动 routing-brain SKILL.md**）
- working tree 残留（除 routing-brain）未被 stage
- 27B 没复发 mixed commit = 27B 学到了 brief 范围约束

## 修法（大象 + 27B 两层）

### 大象层面：派工前

1. **stash working tree 噪声**：
   ```bash
   cd /Users/loyuruan/.hermes && \
     git stash push -m "pre-dispatch-noise" -- <files>
   ```
2. **brief 显式列 allowed_files + forbidden_files + "commit 只 stage allowed_files"**
3. **brief 写明 working tree 状态摘要**：让 27B 知哪些 M 是 pre-existing（不要 stage）

### 27B 层面：派工时

1. **用 `git diff --cached --stat` 判 scope**（不是 `git status`）
2. **stage 后看 diff 内容**：确认只动 allowed_files
3. **如发现 brief premise 错**（如文件数不对）：主动 reconcile + 报告 brief premise 错
4. **如发现 working tree M 不在 brief 范围**：untracked，保持不 stage

### 派工后验证（2 件套 path 抽查）

```bash
cd /Users/loyuruan/.hermes
git show --stat <commit> | head -30  # 看实际文件 + 行数
git status --short                  # 验证 working tree 干净
```

## 反例信号

- commit 含 `+N/-M` 远超 brief 预期 → mixed commit 嫌疑
- commit message 描述与 git show --stat 不符 → 治理风险
- working tree 派工后仍有大量 untracked → 27B 漏 stage 或误 stage

## 实战教训（主公 + 大象）

1. **主公 2026-06-20 pivot**："hremes 更新的都需要 commit"——19 git-tracked commit 2602e31d 落地，121 untracked 保持 untracked（runtime + bundled）
2. **派工后立即 review+commit 新规**——6 commits 平均 <2 min 延迟，无堆
3. **brief premise 错时 27B 应主动 reconcile**——004d2ca0 commit 27B 报告"58 → 33 reconciliation" 是 best practice
4. **E1 commit 选 A 接受**——commit 留 + 后续 O2 守规矩没复发 = 净收益