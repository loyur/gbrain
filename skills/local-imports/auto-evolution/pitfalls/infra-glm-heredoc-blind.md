# AE-2: GLM-5.2 heredoc 盲区 — bash heredoc-in-$() 误判（2026-06-19 实战）

## 症状

`glm_review.sh` 调 GLM-5.2 review 一段修改 Python heredoc opener line（去掉 spurious `)`）的 diff → GLM-5.2 报 FAIL，理由"bash 语法被破坏"或"heredoc quoting 变更"。**但客观证据全部反驳**：bash -n 通过 + VARIANT 实验证明 fix 有效 + GLM 自己 200 OK 才让 fix 生效。

## 根因

- GLM-5.2 对 bash heredoc 嵌在 `$(...)` 内的模式理解有盲区——它看到 `<<'PY' ... PY` 的 opener/closer 结构，但不会分析 opener line 末尾的 `)` 是否影响 command substitution 边界
- GLM 把 `)` 当作纯字符串而非语法边界
- 在复杂 bash 模式（heredoc + $() + escape）上 GLM 误报率高

## 修法/纪律

**3 步反驳证据**：

1. **bash -n 验证**：`bash -n scripts/<file>.sh` → exit 0
2. **VARIANT 实验**：保留 `)`（capture heredoc body 作为字符串）vs 去掉 `)`（capture Python 脚本输出）→ 对比输出
3. **GLM 自己 200 OK = 修复有效**（最关键）：如果 GLM 改前 422、改后 200 → fix 必然正确

**结果处理**：
- **接受 commit + 标注 GLM false positive**（不强行要 GLM PASS）
- wiki entry 写：
  ```markdown
  - review_gate: skipped
  - review_gate_reason: GLM-5.2 false positive on bash heredoc-in-$(...) diff
  - rebuttal: bash -n pass + VARIANT experiment + GLM 200 OK after fix
  - independent_review: Codex (GPT-5.5) PASS
  ```
- 下次同类 diff **同时取 Codex 第二意见**（不仅 GLM）

## 涉及文件（已修复）

- `scripts/glm_review.sh` — 加 diagnostics 后捕获 422 真根因
- 详见 `references/glm-5.2-heredoc-blindspot.md`
