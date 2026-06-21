# Review Gate Auto-Commit Pathspec Fix

**日期**: 2026-06-16
**源码**: `scripts/review_gate.sh`
**Commit**: `d183ab1` + `8b7f064`

## 问题

`scripts/review_gate.sh` 的 `do_auto_commit()` 用 bash word-splitting 解析 pathspec：

```bash
commit_pathspec=($CODEX_REVIEW_AUTO_COMMIT_PATHS)  # line 520
```

大象的派工 Brief 使用**逗号分隔** pathspec（如 `"path1,path2"`），但 bash word-splitting 只按空格切分。逗号作为一个整体传给 `git add` → **`Auto commit: REFUSED — no review paths resolved`**。

同一问题也影响 review 范围 scoping：`_review_pathspec_lines()`（line 73）中的 `printf '%s\n' $CODEX_REVIEW_PATHS` 同样不识别逗号。

## 修复

两处各加一行 `"${VAR//,/ }"` 将逗号转为空格后再做 word-splitting：

### 修复 1：`do_auto_commit()`（line 518-523）

```bash
# 修复前
commit_pathspec=($CODEX_REVIEW_AUTO_COMMIT_PATHS)
# 修复后
local normalized="${CODEX_REVIEW_AUTO_COMMIT_PATHS//,/ }"
commit_pathspec=($normalized)
```

同样处理 `CODEX_REVIEW_PATHS` fallback 分支。

### 修复 2：`_review_pathspec_lines()`（line 72-73）

```bash
# 修复前
printf '%s\n' $CODEX_REVIEW_PATHS
# 修复后
local normalized="${CODEX_REVIEW_PATHS//,/ }"
printf '%s\n' $normalized
```

## 正确工作流

**旧模式**（auto-commit 损坏时）：执行角色先 `git add` + `git commit` → 再跑 `review_gate.sh` 做验证（结晶/Rainevo），auto-commit 永远报 REFUSED。

**新模式**（2026-06-16 后）：执行角色 `git add <files>` → 设置环境变量 → 跑 `scripts/review_gate.sh` → review PASS 后 **自动 commit**。

### 环境变量设置

```bash
# 1. stage 文件
git add path/to/file1.py path/to/file2.py

# 2. 设置 pathspec（逗号或空格均可）
export CODEX_REVIEW_PATHS="path/to/file1.py,path/to/file2.py"
export CODEX_REVIEW_AUTO_COMMIT_MESSAGE="feat(xxx): 改动说明"

# 3. auto-commit 默认已开启（CODEX_REVIEW_AUTO_COMMIT=1）
bash scripts/review_gate.sh --tier medium

# 输出中有 "Auto commit: done (SHA)" 即成功
```

### 验证信号

| 输出 | 含义 |
|---|---|
| `Auto commit: done (abc123)` | ✅ 自动提交成功 |
| `Auto commit: REFUSED — untracked files present` | 有 untracked 文件，需先 `git add` |
| `Auto commit: REFUSED — staged changes outside review paths present` | staged 了 pathspec 外的文件 |
| `Auto commit: nothing to commit` | 文件已提交或无 staged 改动 |

## Brief 模板中的使用

参考 `skills/devops/hermes-routing-brain/SKILL.md` 的 commit 段硬约束：

- `CODEX_REVIEW_PATHS` — 逗号分隔 pathspec
- `CODEX_REVIEW_AUTO_COMMIT_PATHS` — 默认同 `REVIEW_PATHS`
- `CODEX_REVIEW_AUTO_COMMIT=1` — 默认已开启
- `CODEX_REVIEW_AUTO_COMMIT_MESSAGE` — 自定义 commit message
