# Pitfall 56：子代理多 commit 任务被 max_iterations 截断 → 大象接手收口（2026-06-16 实战 x2）

## 坑

`delegate_task` 派子代理跑 N 独立 commit 任务（N≥4），子代理在 `max_iterations` 触顶（默认 30-50 步工具调用）时**只完成部分 commit**，剩余改动留在 working tree 未 stage，brief 也只回传了部分进展。大象必须"续"任务——手动读 git status、stage 每个剩余文件、跑 review_gate、commit 收口。

## 实战背景（2026-06-16 本 session 复发 2 次）

### 案例 1（qingshe-self-check 4 Phase）

- 派青蛇做 Phase 1+2+3+4
- 子代理完成 Phase 1（SKILL.md + 4 模板 commit `d108f04`）+ Phase 2（脚本 commit `50301c5`）
- **Phase 3（gates.md 追加）和 Phase 4（dry-run 验证）被 `max_iterations` 截断**
- 大象接手：手动 `patch` gates.md + `git add` + `git commit` `ff346b1`

### 案例 2（GLM-5.2 + zcode 替换 8 commit）

- 派青龙做 8 commit（1 个新脚本 + 7 个规则/skill 文档修改）
- 子代理完成 1 commit（`scripts/glm_review.sh` 创建但未 commit）+ 4 个文件部分修改
- **未完成任何 commit，被 `max_iterations` 截断**
- 大象接手：手动 `patch` 剩余 5 个文件 + 逐个 `git add` + 跑 review_gate 8 次 + 8 commit 全部落盘

## 症状

- 子代理 `exit_reason=max_iterations` + 摘要说"已完成 X 项"
- git 实际只 commit 了部分（或创建了文件未 commit）
- working tree 有 N 个修改未 stage
- 大象派工时承诺"全部完成"但实际只完成 ~50%

## 修法——大象派工前预防

1. **N>3 个独立 commit 的任务必须分批派**：超过 3 个独立 commit，**拆成多个 `delegate_task`**，每个 1-2 commit；或改用 `hermes --profile <p> chat` 长任务载体（无 max_iterations 限制）
2. **派工 brief 显式说"分批 commit"**：明确 `commit 1: <msg>` / `commit 2: <msg>` / ... 每个 commit 独立完成 + 回传 hash，避免子代理一锅炖
3. **在 brief 加"早停回报"段**：超过 30 步工具调用立即停 + 报告已完成 X / 未完成 Y + 续接建议
4. **派大对象（人审/集成型任务）而非子代理**：8 commit 跨多文件/多规则的"大改动"→ 大象自己分批跑，青蛇/青龙只做单 commit 局部执行

## 修法——大象派工后

1. **子代理返回立刻验真**：不信"已完成"摘要，必跑 `git log --oneline -N` + `git status --short` 对账
2. **发现截断立即接手**：子代理 `exit_reason=max_iterations` + working tree 有 M 文件 → 大象 **不** 重派（成本高+丢失上下文），自己续做
3. **续做时不需要 re-read brief**：子代理已读过的文件**不**重读，**只**看 working tree diff（`git diff --stat`）+ 未 commit 文件清单
4. **逐个 commit 而非批量**：每个 commit 独立 `git add <files>` + `git commit -m`，跑 review_gate 验证；避免用 `git add -A`

## 反例信号（命中其中任一就要警觉）

- 派工 brief 列出 ≥4 个独立 commit msg
- 改多个不相关文件（脚本 + 多个 SKILL.md + 多个 rules/）
- 跨 ≥2 个主题域（review 脚本 + 规则文档 + skill 文档 + profile config）
- 子代理回传 `exit_reason=max_iterations`

## 载体选择决策树

```
1-2 commits + 同主题 → delegate_task ✅
3-4 commits + 多文件 → 拆 2-3 个 delegate_task 或改用 hermes --profile chat ⚠️
5+ commits + 跨主题 → 拆为多个独立派工 + 大象自己收口协调 🔴
```

## 实战经验（2026-06-16 14:00-15:30 GLM 替换任务）

原本计划 1 个 delegate_task 跑 8 commits。子代理在 max_iterations 截断时只完成 ~30% 工作。大象接手后用逐文件 patch + 8 个独立 `git add` + review_gate 8 次 + 8 commits 全部落盘。**总耗时：~45 分钟**（原本如果分 4 个 2-commit delegate_task 预计 ~25 分钟）。教训：**多 commit 任务必须分批**。

## 与其他 pitfall 的关系

- **Pitfall 46**：Pitfall 46 是 `notify_on_complete` 不可靠（被动等通知），本 Pitfall 是子代理主动截断（主动没做完）；两者都需要大象自驱 2 件套 + 不信 dispatcher 摘要
- **Pitfall 41**：Pitfall 41 是单个 commit 的越界防御；本 Pitfall 是整个派工"完成度" < 100% 的防御。Pitfall 41 检验 commit 内 / 边界，本 Pitfall 检验 commit 间 / 收口完整性
