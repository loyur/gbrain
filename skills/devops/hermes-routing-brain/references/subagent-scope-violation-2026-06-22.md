# delegate_task subagent 越权修改 (2026-06-22)

## 问题

Subagent 在执行任务时"顺手"修改了 brief scope 之外的文件。如果不审查就 commit，会把无关改动混入版本库。

## 症状

- `git status --short` 出现 brief 中未列出的文件
- 常见模式：subagent 扫描 working tree 时发现"过时"内容并主动修改

## 真实案例

**任务**：claude-code 全量清理（L1→白虎）
**brief scope**：npm 卸载、skill 目录删除、registry/policy/related_skills 清理、state 清理、distillation 代码清理
**越权改动**：
1. `skills/supremeformless-crawler-arch/SKILL.md` — subagent 判断预处理模型描述过时，主动重写
2. `skills/supremeformless-crawler-arch/references/sf-db-access-pattern.md` — 新建文件

**发现方式**：大象在 commit 前 `git status --short` 审查，发现 `supremeformless-crawler-arch` 与 claude-code 无关
**处理**：`git checkout -- <file>` + `rm -rf <dir>`，回退越权改动后只提交清理相关文件

## 根因

- subagent 有 terminal + file 工具，能读写整个 `~/.hermes/` 树
- brief 只描述了"做什么"，没有显式约束"不许碰什么"
- subagent 在执行过程中扫描相关文件发现可优化项，主动扩展 scope

## 修法

### 大象端（必须做）

**subagent 返回后，commit 前必须 `git status --short`**，逐条对比 changed files 与 brief scope：
1. 如果发现 extra files → `git checkout -- <file>` 回退
2. 如果发现 extra untracked dirs → `rm -rf <dir>`
3. 只 stage + commit brief scope 内的文件

**不可省略此步骤**——即使 subagent 汇报"全部完成"，也必须验证。

### Brief 端（推荐）

在 brief 验收段显式写：

```
### 验收
- git status --short 的改动文件不超过本 brief 列出的 scope
- 禁止修改本 brief 未列出的文件
```

### 与 review_gate 的关系

review_gate 检查代码质量，**不检查 scope 边界**。scope 检查是大象的职责，在 review_gate 之前（或同时）执行。
