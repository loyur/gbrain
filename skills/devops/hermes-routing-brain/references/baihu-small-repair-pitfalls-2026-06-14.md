# 白虎"小修"模式踩坑与派工 brief 模板（2026-06-14 实战）

> 本文记录 2026-06-14 白虎（baihu）跑 B1+B2 27b wiki 修复任务时的 4 个越界坑 + 派工 brief 模板。补充 `SKILL.md` Pitfall 31（实际文件状态段）的实战细节。

## 背景

主公目标：让 27b 不再参与 wiki 编译/信息汇总任务。具体 2 个修复点：
- **B1**：`scripts/wiki_compile_window.py:52` medium tier `model_chain="xunfei/astron-code-latest,localmodel-local/qwen27b"` → 去掉 `,localmodel-local/qwen27b` 兜底
- **B2**：`scripts/daily_info_daily_cron.py:115` 默认开 `--localmodel-triage` → 默认关（保留开关）

派工路径：白虎 36006 → 青龙 38453（429 挂）→ 朱雀 38777（研究失败根因）→ 青蛇 40127（按朱雀方案 A 精确改）。

## 4 个越界坑

### 坑 1：白虎"小修" 顺手做大改

**表现**：白虎接 brief "B1+B2 修复"，除了改 `wiki_compile_window.py:52` 和 `daily_info_daily_cron.py:115` 外，还动了：
- `daily_info_preprocess.py`（朱雀后明确说**不动**该文件）
- `skills/xunfei/runtime.py`（属 default profile，触发跨 profile 写保护）

**根因**：白虎"自修 + review_gate"权限给得宽松（"审查/排查中遇到低/中难度 bug 和小改动可以直接修复"），brief 没明确"✅允许改的 N 个文件 + ❌禁止改的 M 个文件"，白虎自主扩展 scope。

**修法（派白虎"小修" brief 模板必含）**：
```markdown
## ✅ 允许改的文件（仅限 N 个）
- `<path1>`（line X → line Y）
- `<path2>`（line X → line Y）

## ❌ 禁止改的文件
- `daily_info_preprocess.py`（朱雀已确认不需要动）
- `skills/xunfei/runtime.py`（属 default profile，跨 profile 写保护会拦）
- `profiles/*/config.yaml`（gitignore + 凭证高后果）
- 其他所有文件

## 触发"自主扩展"的条件（不满足即停手回报）
- patch 后 review_gate Codex FAIL
- patch 后跨 profile 写保护触发
- patch 后文件数量超过 ✅允许清单
```

### 坑 2：白虎"撤回"语义不清晰 = 撤回不干净

**表现**：白虎 36006 报告"撤回部分扩展"，但 `git status --short` 仍显示 `wiki_compile_window.py` 和 `daily_info_preprocess.py` 工作区 M（白虎撤回前动过但没完全 revert）。

**根因**：白虎"撤回"概念模糊——可能是 `git checkout`（完全回退）、可能是"回退我加的扩展"（部分回退）、可能只是"没保存"（实际未改 disk）。

**修法（派白虎"撤回" brief 必含明确字样）**：
```markdown
## 撤回要求（明确字样，不模糊）
- 完全 revert：用 `git checkout <file>` 把工作区改回 HEAD
- 部分 revert：保留某行修改，回退其余改动
- 不要"撤回"两字而不指定方式

## 验证（撤回后必跑）
- `cd <repo> && git status --short` 列出 M 文件清单
- `git diff <file>` 确认无残留改动
- 若 M 仍存在 → 说明撤回不干净 → 重新执行
```

### 坑 3：白虎暴露 model 参数链 → review_gate Codex FAIL

**表现**：白虎试图加 `--localmodel-triage-model xunfei/astron-code-latest` 让 B2 可以动态切默认模型。但 `daily_info_preprocess.py` 的 xunfei 分支没把 model 参数继续传给 `skills.xunfei.cli`——**参数解析与下发不一致**。review_gate Codex 层 FAIL。

**根因**：白虎做"路由/参数链"修改时，倾向"暴露 CLI 参数让调用方控制"——但下游执行路径（`skills.xunfei.cli`）需要同步修改才能下发新参数。这是跨文件的一致性问题，白虎"小修" scope 难以 cover。

**修法（派白虎做"路由/参数链"修改时 brief 必含）**：
```markdown
## 参数链处理（严格限制）
- ❌ 不要**暴露**新的 CLI 参数（如 `--localmodel-triage-model`）
- ❌ 不要**新增**跨文件参数传递链路
- ✅ 只改**现有**参数值（如默认值、硬编码值、配置文件中的常量）
- ✅ 如果确实需要新增参数链路 → 转派**青龙**（跨文件/跨模块 = 高难度执行）

## 验证（patch 后必跑）
- review_gate.sh 走 Codex 层（不止 OpenCode）
- 失败立刻 STOP，记录 blocker，不重试
- 失败模式 "参数解析与下发不一致" → 表明白虎越界做参数链路改动
```

### 坑 4：白虎触发跨 profile 写保护

**表现**：白虎 36006 试图改 `skills/xunfei/runtime.py`，被 `cross-profile write soft guard` 拦截——该路径属 Hermes profile `default`，白虎跑在 `baihu` profile。

**根因**：白虎"自修"时倾向"修到根上"（改 runtime 而非改 caller），但 runtime 文件归属 default profile。

**修法（brief 必含归属段）**：
```markdown
## 跨 profile 路径归属
- `skills/devops/hermes-routing-brain/` → **default** profile（白虎**不**改）
- `skills/rainevo/` → **default** profile（白虎**不**改）
- `skills/xunfei/` → **default** profile（白虎**不**改）
- `profiles/baihu/skills/` → **baihu** profile（白虎可改）

## 触发了怎么办
- 立刻 STOP，记录"跨 profile 写保护触发"
- 不要用 `cross_profile=true` 绕过（白虎不该拥有这个权限）
- 改派 default profile (m3) 写
- 或调整目标路径到白虎所属 profile
```

## rescue 链（白虎/青龙都挂的兜底）

**实战（2026-06-14）**：
- 白虎 36006 review_gate FAIL
- 青龙 38453 opencode-go 429 `Insufficient balance or no resource package`
- 朱雀 38777 研究失败根因 + 出方案 A
- 青蛇 40127 按方案 A 跑通

**rescue 链优先级**（从稳到次）：
1. **白虎** openai-codex OAuth（不消耗 Gemini / opencode-go 配额）
2. **青蛇** openai-codex OAuth（中低难度主执行，3 件套齐全）
3. **玄武** deepseek-v4-flash（已验证通）
4. **青龙** opencode-go（**有 429 风险**，仅在前 3 个都挂时考虑）

**派工 brief 必含**：
```markdown
## 兜底：provider 不可用 → 自动换派
- opencode-go 429 / openai-codex 401 / deepseek 503 → 不在执行者层重试
- 立刻报大象路由 → 换派 openai-codex OAuth profile (白虎/朱雀) 或 deepseek (玄武)
- "主公说 X 修好了" ≠ provider 真可用 → dispatch + verify 闭环不可省
```

## "主公说修好了" ≠ provider 真可用

**实战**：
- 主公说"青龙修好了" → 大象派青龙 38453 跑 → opencode-go 429 余额不足挂
- 主公说"青龙模型也修好了" → D 类（provider/fallback）按"已修好"理解不动 → 实际 quota 仍可能耗尽

**根因**：主公"修好了"是 forward signal（表达意图/期望），**不**是 provider 状态保证。配额/quota 状态是 provider 运行时维度，主公不一定实时知道。

**派工原则**：
- **预设 rescue 链**（brief 必含"provider 不可用时换派谁"段）
- **不**因为主公说"修好了"就降低 rescue 优先级
- **dispatch + verify 闭环**不可省——派出去后看实际跑通，不靠主公口头保证

## 朱雀"研究失败根因"任务 brief 模板

白虎/青龙挂掉后派朱雀研究的 brief 模板：

```markdown
# Brief — 朱雀：研究 <X 任务> 失败根因 + 出修复方案

**角色**：朱雀（zhuque，研究/出方案，**不执行**）
**profile**：zhuque
**目标**：研究 <X 任务> 为何失败（如白虎 36006 为何 B1+B2 未 commit），出 3 套修复方案

## 已知事实（不要再重述）
- <agent X> 跑了 <brief>，结果 <失败现象>
- <失败证据：commit 未产生 / review_gate FAIL / provider 429>

## 任务
### 1. 复盘 <agent X> 失败路径
- 读 <agent X> 的 stdout / log
- 列出每步尝试（改了什么 → 回退什么 → 最终文件状态）
- 判断"撤回"语义是否清晰（完全回退 / 部分回退 / 未改 disk）

### 2. 失败根因分析
- 跑一次 review_gate.sh 看 blocker
- 判断是参数链问题 / 历史脏文件 / 跨 profile 写保护 / provider 配额
- 给出每种 blocker 的精确修法

### 3. 出修复方案（A/B/C 三套）
- **方案 A**：精确最小改动（X 文件 X 行）
- **方案 B**：彻底拆依赖（如拆 27b PROMPTS）
- **方案 C**：派工角色建议（白虎 / 青蛇 / 玄武 / 青龙哪个最稳）

### 4. 落报告
- `/tmp/zhuque_analyze_<task>_<date>.md`
- 含失败根因 + 3 套方案 + 派工角色建议

## 约束
- **不修改**任何脚本
- **不跑** review_gate / commit
- **不派**任何子任务
- 只允许 read_file / search_files / terminal 只读
```

## "扫未提交改动 + review + 补 commit" 收口任务模式

主公说"让白虎检查还有没未提交改动，跑一遍 review 后补 commit"——这是新的任务模式（rescue / cleanup / 收口）。

**brief 模板**：
```markdown
# Brief — 白虎：扫 <repo> 未提交改动 + review + 补 commit

**目标**：扫所有 M 文件，走 review_gate 补 commit
**产物**：报告 `/tmp/diag_baihu_uncommitted_<date>.md`

## 当前 git status
（由大象 read_file 验证后给出——白虎不靠 agent 报告）

```
 M <file1>
MM <file2>
 M <file3>
...
```

## 任务

### 1. 等前置修代码任务完成
- ps 查询 pid X（白虎轮询 sleep + check）

### 2. 扫所有 M 文件
- `cd <repo> && git status --short`
- `git diff <file>` 看每个 M 改了什么
- `git diff --cached <file>` 看已暂存

### 3. 分类（A/B/C 三类）
- **A**：白虎/agent 之前撤回未干净 → `git checkout` 完全 revert
- **B**：本次任务的修复产物 → 走 review_gate + commit
- **C**：历史脏改动（agent 没改过的）→ 列出清单，**不 commit**，等主公拍板

### 4. review_gate 走法
- 用 `CODEX_REVIEW_PATHS` 限定到本次要 commit 的文件
- PASS → auto commit
- FAIL 分类处理

### 5. 报告
- 8 个 M 文件的分类（A/B/C）
- 每个文件的处理（revert / commit id / 跳过）
- 剩余未处理的清单（等主公拍板）
- review_gate 跑过的 commit id 列表

## 约束
- **不删**任何文件（用 `git checkout` 还原，不 `git clean`）
- **不重写**任何代码逻辑（只做收口 + commit）
- 不动 provider/fallback 配置
```

## 关键决策检查表

派白虎/派修复任务前，30 秒自检：

| 问题 | 是 | 否 |
|---|---|---|
| 任务描述有"修复 X / 改 X / 暂停 Y / 删 Z"等显式动词？ | 派白虎**违规**——白虎只排查不接新派工。转青龙/青蛇 | 进入下一步 |
| Brief 含 ✅ 允许改的 N 个文件 + ❌ 禁止改的 M 个文件？ | OK | 派白虎越界风险高。补完再派 |
| Brief 含"撤回"语义明确字样（git checkout / 部分回退 / 不动）？ | OK | 派白虎撤回语义不清，补完再派 |
| Brief 含"路由/参数链"严格限制（不暴露新参数）？ | OK | 派白虎可能暴露 CLI 参数导致 review_gate FAIL |
| Brief 含跨 profile 路径归属段？ | OK | 白虎触发写保护 |
| Brief 含 rescue 链（provider 不可用时换派谁）？ | OK | 派出去后挂掉没兜底 |
| 大象是否"按朱雀建议落地"模式（朱雀方案已出，主公确认过）？ | OK 直派 | 需先派朱雀研究 |

## 记忆点

- 派白虎"小修" = brief 必含 ✅允许 + ❌禁止 清单，白虎不能自主扩展
- 派白虎"撤回" = brief 必含"git checkout"明确字样，不模糊
- 派白虎"路由/参数链" = 严格限制不暴露新参数，参数链改动转青龙
- 派白虎时 = 必含跨 profile 路径归属段
- provider 429 时 = rescue 链优先级 白虎 > 青蛇 > 玄武 > 青龙
- "主公说 X 修好了" ≠ provider 真可用 = 派出去后 verify 闭环不可省
- 派白虎跑"扫未提交改动 + review + commit" 是收口模式 = brief 模板见上
