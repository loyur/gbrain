# 修复任务 Brief 模板

> 派工给执行角色（青蛇 / 青龙 / 玄武）做 bug 修复 / cron 错误修复时使用。Brief 写到 `~/.hermes/cron/fix_briefs/<name>.md`，启动命令：
>
> ```bash
> HERMES_PROFILE=<p> hermes chat -Q -q "$(cat ~/.hermes/cron/fix_briefs/<name>.md)"
> ```
>
> 配合 `terminal(background=true) + notify_on_complete=true` 跑。

---

## Brief 骨架

```markdown
# Fix Brief: <短标题>

你是 <青蛇 qingshe / 玄武 xuanwu / 青龙 qinglong> profile 的执行角色。请修复 <一句话描述>，并**单独 commit**。

## 问题
- Job ID: `<id>`（如适用）
- 包装脚本: `<绝对路径>`
- 入口命令: `<实际跑的命令>`
- 工作目录: `<cd 进去的位置>`
- 报错原文: `<Traceback 关键行 / exit code / 错误信号>`
- 历史失败日志: `~/.hermes/cron/output/<job_id>/<timestamp>.md`
- 详细运行日志: `<绝对路径到 stack trace>`

## 根因（已确认时填，未确认则标"待定位"）
- <1-3 行说明根因>
- <关键代码位置 / 配置 / 数据异常>

## 任务步骤
1. <定位 / 排查 / grep / 读代码>
2. <修复方案 A/B/C — 列出选项让执行角色自己判断>
3. 验证（fresh verification）：
   - <手动跑的命令 1>，确认 <期望结果>
   - <手动跑的命令 2>，确认 <期望结果>
4. 走门禁：跑 `~/.hermes/scripts/review_gate.sh`，无阻断 findings 才继续。
5. **单独 commit**：
   - commit message: `fix(<scope>): <root cause summary>`
   - 必须单独一个 commit，不要混入其他变更。

## 边界与约束
- 不要改 cron schedule、不要动 jobs.json。
- 不要新增 env var（按 `rules/gates.md` 行为配置走 config，不走 env）。
- 只动必要文件，最小改动面。
- <其他任务特定的禁止项>
- 中文回复。

## 产出（精简回报，**默认静默**）

> 主公偏好：执行角色 commit 成功后**不主动展开汇报**。**只在出错/阻塞/需决策时回报**。如下清单是"必报元素"，但**精简单列，不展开**。

1. commit SHA（一行）
2. 状态关键词：`DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`（一个词）
3. 如 BLOCKED：阻塞原因 + 所需确认（精简）
4. 如 DONE_WITH_CONCERNS：concerns 1-3 行
5. 如需主公进一步验证：明确说"需要验证 X"

**不要回报**：完整 diff、log 尾巴、命令输出、manually-run 详细结果——这些落地在 commit / 终端历史里，主公 ask 时再调。

如果遇到不显然根因 / 跨模块副作用，升级朱雀方案，不要硬猜。
```

---

## 填写示例

### 编码错误（GBK / decode / encoding）

```markdown
## 根因（已确认）
- 已设 `PYTHONIOENCODING=gbk:replace`（stdout 已处理），但 Python 内部 `open(..., encoding='utf-8')` 硬编码读 GBK 字节流，触发 `'utf-8' codec can't decode byte 0xbc`。
- 修复方向：编码 fallback 链（utf-8 → gbk → gb18030 → errors='replace'），封装成 helper 避免散落。
```

### Wiki compile 失败

```markdown
## 根因（已确认）
- tier=parallel, domain=finance 的编译任务对 `<path>.md` 反复注入相同段落 X 次。
- 注入路径上有 AUTO-GENERATED:WIKI-MANAGER 标记，是 wiki_manager 增量编译管线产物，但去重逻辑失效或被跳过。
- 处置三选一（按实际情况）：
  - A) 修复 raw source 去重（推荐，最稳）
  - B) 修复 wiki_compile_router / wiki_manager 去重逻辑
  - C) 清掉 compiled/.md 中 X 个重复段，让 quality gate 通过
```

---

## 必带元素自检

派工前确认 brief 包含：

- [ ] 错误原文（不是只描述）
- [ ] 包装脚本 / 入口命令的**绝对路径**
- [ ] 工作目录
- [ ] 详细日志路径（区分 caller-side 摘要 vs 详细 stack）
- [ ] 根因（已知时）/ 排查方向（未知时）
- [ ] 验证命令 + 期望结果
- [ ] review_gate.sh 通过要求
- [ ] commit message 草拟
- [ ] "单独 commit" 约束
- [ ] 中文回复要求
- [ ] 边界 / 禁止项（最小改动面、不改 cron schedule、不动 jobs.json）
- [ ] **精简回包格式**：commit SHA + DONE/状态词，不强制详细 diff/log
- [ ] **默认静默**：无回报 = 默认完成；只有出错/阻塞/需决策时回报
