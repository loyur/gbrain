# 27B 越界 & Mixed Commit Pitfalls（AE-5/9/16/17）

> 汇总 AE-5、AE-9、AE-16、AE-17 — 27B 越权 fix、mixed commit、pre-existing working tree M 相关纪律。

## AE-5: 27B 越权 fix 超出 brief 字面范围 → 大象 2 件套 path 抽查

### 症状

派 27B 修 GLM 422 brief 写"只加 diagnostics"，但 27B 跑完发现真根因是 heredoc 多余 `)`（不是 transient），并主动 fix 根因。commit 改了 brief 范围外的"heredoc opener 删 `)`"——brief 字面没要改。

### 判断

- **如果改动在 allowed files 列表内** → **接受**（根因 fix 优于症状 fix）
- **如果改动跨出 allowed files** → 按越界 commit 处理

### 修法

**2 件套 path 抽查**（大象必跑）：
```bash
git show <sha> --stat --name-only
# 对账 allowed files: 应在 allowed list 内
# 越界: dispatch.sh / tests/ 不应在 commit 里
```

- 越界但内容正确：接受 + wiki 标注"超 brief 字面但 fix 根因"
- 越界 + 内容错误：revert + 重新派 brief

---

## AE-9: 27B mixed commit 含 pre-existing working tree M（commit 越界复发）

### 症状

派工 brief 不显式说明 working tree M（hermes 升级残留 / 第三方工具残留），27B 跑 `git add -A` / `git add .` 时把 pre-existing M 全部 stage + commit，污染 brief 范围外的文件。commit hash N 含的 file count 远超 brief allowed_files；commit message 只描述 brief 任务，但实际 diff 含无关改动。

### 根因

27B 用 `git add -A` 把全部 M 一起 stage，未遵守 `git diff --cached` 判 scope 原则。

### 修法

**brief 模板防御段**（新派工 brief 必加）：
1. **显式列 working tree M 数**
2. **显式禁 `git add -A` / `git add .`**——只用 `git add <allowed_files>` 或 `git add -u <tracked>`
3. **显式要求 2 件套 path 抽查**
4. **commit message 准确性**

---

## AE-16: 27B 主动 add brief 外文件做"根因 fix"（AE-5 应用实例）

### 症状

派 brief 限定 13 文件 4 commit，subagent 在跑 commit 1.4 之后主动 add 不在 allowed_files 列表的文件做根因 fix。

### 修法

**brief 必加段**：
```markdown
## 根因 fix 边界（AE-5 应用）
- 允许 fix 范围：与 commit 主题同一目录 / 同一函数 / 同一 config pin
- 不允许 fix 范围：跨模块、跨语言、跨 owner
- 改 allowed_files 外的文件 = 必须在 wiki record 标注"超 brief 字面"
- 同一模块的"顺手 fix"应拆独立 commit
```

---

## AE-17: 派工 brief 必含"working tree 必查"段（git status preflight）

### 症状

派工前 working tree 已有 17 M + 3 untracked。subagent 看到这些 M 容易困惑。

### 修法

**派工 brief 必加 4 段**：
```markdown
## Working Tree Preflight（必填）
1. `cd $HOME/.hermes && git status --short` → 列出所有 M + D + untracked
2. **按主题分组** M：每个 commit 一个主题
3. **明确 allowed_files** 列表 per commit
4. **明确禁 stage** 列表

## 2 件套 path 抽查（必填，AE-9 防御）
- `git diff --cached --stat` → 只看 staged 区域
- `git show --stat HEAD --name-only` → 改后验证
```
