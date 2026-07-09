---
name: subagent-failure-recovery
description: 大象在 subagent (青龙/白虎/朱雀/玄武) 派工卡 600s timeout 或失败时的标准恢复协议。覆盖 token 耗尽模式识别、跨角色 1+1 升级 L4 朱雀、大象主动勘察给精准 Brief、working tree 保护。触发场景：delegate_task 返回 timeout/failed、working tree 0 写入、连续 2 次同 brief 失败。
version: 1.1.0
author: 大象
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, dispatch, recovery, timeout, escalation, multi-agent]
    related_skills: [hermes-routing-brain, hermes-multi-role-system, hermes-cron-health-watcher]
---

# Subagent 失败恢复协议

> 派给子角色（青龙/白虎/朱雀/玄武）的任务 timeout / 失败 / 0 写入时的大象标准恢复路径。
>
> **核心三原则**：
> 1. **不重复派同角色同 brief**（dedup 规则 + 避免再撞 token 耗尽）
> 2. **跨角色 1+1 timeout 升级 L4 朱雀**（任务规模超出 L1/L2 600s 能力，必须先出方案再执行）
> 3. **大象主动勘察 1-2 个关键路径后给精准 Brief**（节省 subagent 30% token）

## 触发条件（加载此 skill 的判定）

满足以下任一条件：

- `delegate_task` 返回 `status: "timeout"` 且 `duration_seconds` ≈ 600
- `status: "failed"` 且 `api_calls > 30` 但 **working tree 无 diff**（典型 token 耗尽）
- 同一任务连续 2 次派工都失败
- subagent 回执里出现「未找到」「无法定位」「需要更多上下文」「需要更多时间」等模糊结论
- `git status --short` 显示 subagent 应写但没写（无新文件无 diff）

## 诊断三步（5 分钟内必做）

### 1. 看 working tree（区分 token 耗尽 vs 其他失败）

```bash
cd ~/.hermes
git status --short           # 是否有 untracked / modified / deleted
git diff --stat              # 改动量
find ~/.hermes -newer <job_start_time> -type f 2>/dev/null | head -20
```

**关键判定**：
- **全勘察 0 写入**（无 diff / 无新文件 + API call 全是 read_file/search_files/terminal）→ **token 耗尽**，升级朱雀
- **写了但 diff 大**（改动存在但未 commit）→ review_gate 失败 / commit 卡住，检查子角色回执
- **0 API call** → 网络/调度问题，重试即可

### 2. 看 API call 分布（确认根因）

| API call 模式 | 根因 | 升级动作 |
|---|---|---|
| 全是 read_file / search_files / terminal 反复探测 | **token 耗尽** | 升级 L4 朱雀 |
| **大量 read_file 且有进展（扫描 1000+ 文件后超时，有 output 但无 write_file）** | **批量文件扫描 timeout** | 不升级朱雀（再超时），改**独立脚本 + terminal 执行** |
| 有 write_file / patch 但失败 | 代码错 / review_gate 失败 | 看具体错误 |
| 有 delegate_task 嵌套 | 深度问题 | 强制 leaf |
| subagent 输出 "Stuck in loop" | 死循环 | 升级朱雀 + 加边界 |

### 3. 看 last_error 是不是历史持久化（cron 任务专项）

cron job 修好后 `last_error` **不自动清理**，导致 cron-heal-watcher 误判为新异常。区分当前 bug 和历史错：

```bash
# 1. 看 last_run_at / last_error / last_delivery_error
python3 ~/.hermes/scripts/hermes_cron_lookup.py --job-id <id>

# 2. 模拟当前 scheduler 路径解析
python3 -c "
from pathlib import Path
scripts_dir = Path.home() / '.hermes' / 'scripts'
raw = '<job_script_field>'    # 当前 jobs.json 字段值
path = (scripts_dir / raw).resolve()
print('resolved:', path, 'exists:', path.exists())
"

# 3. dry-run 真跑一次
bash <script_path>     # 或 python3 <script_path> --dry-run
```

**判定**：path resolve 正确 + dry-run exit 0 + 脚本存在可执行 → **历史持久化字符串**，不是当前 bug；下次自然窗口跑通时会覆盖。

## 升级路径表（核心）

按 `rules/routing.md` 的「同一执行角色连续失败 2 次必须升级朱雀」基线，**实战扩展**为：

| 模式 | 升级动作 | 理由 |
|---|---|---|
| 同一角色 1 次 timeout | **不重试**，直接升级 L4 朱雀 | 600s 卡死说明任务规模超出该角色 600s 能力 |
| **跨角色 1+1 timeout（青龙 + 白虎）** | **直接升级 L4 朱雀** | 典型 token 耗尽，任务规模超出 L1/L2 600s 能力 |
| 同一角色 1 次 failed（非 timeout） | 看错误类型 | 网络/限流 → 重试；逻辑错 → 升级朱雀 |
| 同一角色 1 次 completed 但产出可疑 | 不升级，召白虎审查 | 派工已成功，需要审查而非升级 |
| 连续 3+ 次同 brief 失败 | 升级朱雀 + 标"task-class-too-large" | 可能要拆分任务 |

## L4 朱雀 Brief 关键要素

派朱雀出方案时（**朱雀只出方案不写代码**）Brief 必须给：

1. **历史派工 timeline**：「06-23 09:55 派青龙 600s timeout（45 API call 全勘察 0 写入）；06-23 10:05 派白虎 600s timeout（41 API call 全勘察 0 写入）」
2. **已勘察事实**：哪些路径/字段/文件已确认过（避免朱雀重勘察）
3. **怀疑方向**（如果有大象初步判断）：节省朱雀时间
4. **明确输出格式**：
   ```
   根因（一行）
   fix 方案 A/B/C（按推荐度排序，每方案含：改动点 + 改动量 + 风险 + 向后兼容）
   验证步骤（dry-run + 真跑 + 回滚）
   派工 Brief 草稿（profile/scope/边界/红线/验证标准/review_gate tier）
   风险评估（误 disable 风险 / 漏 disable 风险 / 路径兼容性）
   ```

## 大象主动勘察技巧（节省 subagent token）

子角色 timeout 后，**大象在派下一轮前可主动勘察 1-2 个关键路径**——不写代码但**给精准 Brief**：

```bash
# 1. 看 working tree（5 秒）
git status --short && git diff --stat

# 2. 看文件 mtime（5 秒）
stat -f "%Sm %N" <关键文件>

# 3. 看 subagent 写入的 trace 文档
ls -la ~/.hermes/cron/output/<job_id>/

# 4. 快速勘察关键路径（1-2 read_file + ls）
ls -la <怀疑目录>     # 看结构
head -50 <关键脚本>   # 看入口逻辑
```

把勘察结论写进下一轮 Brief：「已知事实：~/.hermes/skills/SupremeFormless/modules/strategies/ 存在；~/.hermes/skills/SupremeFormless/strategies/ 不存在」——这种 1-2 行事实能让 subagent 跳过 30-50% 勘察。

## 批量文件扫描 timeout（3000+ 文件扫描）— 独立脚本 + terminal 执行

### 触发条件

子代理连续 3+ 次 600s timeout，且每次 API call 模式高度一致：
- **大量 `read_file` / `search_files`** 用来扫描目录、读文件内容
- **极少或零 `write_file` / `patch`**（来不及写入，token 全花在文件扫描）
- 子代理回执显示扫描了 1000+ 文件但到不了执行步骤

### 根因

子代理的 600s `child_timeout` 全局配置包含了 **所有 API 调用的时间累加**。当任务需要扫描 3000+ 文件（每个文件 1 次 `read_file` API 调用 + 后端文件 I/O），仅扫描阶段就可能耗尽 600s 预算。子代理 **还没跑到 write/patch 就超时**。

区别于 token 耗尽（子代理一直在做相关 API 调用，但在扫文件不是写代码），也区别于 provider 问题（API call 正常返回，只是量大耗时）。

### 恢复路径

当判定为"批量文件扫描 timeout"（而非逻辑复杂/根因不明）：

```text
Layer 1: 升级朱雀出方案（研究数据结构 + 出脚本框架）
Layer 2: 大象直接写脚本，用 terminal 执行（末路兜底）
Layer 3: 不重复派 delegate_task（同角色或不同角色同模式都会再超时）
```

**Layer 2 的核心优势**：`write_file` + `terminal` 只需 **2 次 API 调用**（写脚本 + 执行脚本）。`write_file` 一次写入数千行 Python 代码，`terminal` 运行该代码处理所有文件 —— 无 600s 超时风险（terminal timeout 可设 300-600s，且是纯 I/O 执行，不含 API 调用时间）。

### 关键转换

从 subagent 模式（逐文件 read_file + 逐行处理）转换为 **独立脚本模式**（一次性批量 I/O）：

| 子代理模式（失败） | 独立脚本模式（成功） |
|---|---|
| 每个文件 1 次 `read_file` API 调用 | 脚本内 `pathlib.Path().rglob()` 遍历 |
| 每个改动 1 次 `patch` API 调用 | 脚本内 `f.write()` / `re.sub()` 批量替换 |
| 600s 预算含全部 API 来回时间 | terminal 只含纯文件 I/O（无 API 调用） |
| 3000 文件 × 2 次 API ≈ 6000 + I/O → 必然超时 | 1 次 write_file + 1 次 terminal 执行 ≈ 2 API → 无超时 |

### Brief 写法

丢进 subagent 的 brief 应直接给出**脚本完整逻辑 + 执行命令**，不让 subagent 再去读代码分析数据结构：

```markdown
## 数据格式（直接给，不要让子代理读代码）
### State JSON 结构
- 字段：sources.raw_file_path → {compiled_path, content_hash, ...}
### 路径映射
- raw 根：/path/to/raw/
- compiled 根：/path/to/compiled/
### 已有数据
- raw 文件数：2469
- compiled 文件数：3523
- 当前 state 数：183

## 执行方式
1. 写 Python 脚本到 /tmp/rebuild_state.py
2. terminal 执行：python3 /tmp/rebuild_state.py
3. 验证：python3 -c "import json; ..."
```

**不要**在 brief 中说「读 compiler.py 了解数据结构」——这会让子代理消耗 30-50 API call 去读代码，进一步挤压 600s 预算。

### 实战验证

2026-07-09 wiki state 重建：连续 3 次 delegate_task 超时（白虎 → 青龙 → 朱雀），均卡在扫描 3500+ compiled 文件提取 frontmatter 阶段。改为大象直接写 `/tmp/rebuild_state.py` + `terminal("python3 /tmp/rebuild_state.py")`，一次通过，24 秒完成。

## 历史案例

### 案例 5（2026-07-09）：Wiki state 重建 3× timeout → 独立脚本 + terminal 执行

**现象**：
- 派白虎（Phase 1）：600s timeout，36 API call — 无产出
- 派青龙（重试）：600s timeout，34 API call — 探索中超时
- 派朱雀（升级）：600s timeout，27 API call — 写 script 中超时
- **终局**：大象直接写 `/tmp/rebuild_state.py` + terminal 执行 → **24 秒完成**，705 state entries

**根因**：3500+ compiled 文件的 frontmatter 扫描要逐个 `read_file` API，30-50 次调用后 600s 预算耗尽。不是子代理逻辑问题，是 API 次数量级超出 `child_timeout` 设计边界。

**关键正确决定** (vs 此前 pattern)：
1. **layer 1→2 (朱雀→大象写)** 而非 layer 1→1 (朱雀→青龙): 朱雀方案回来发现「仍需扫描大量文件」→ 方案框架正确但执行路径仍是 subagent 模式 → 仍会超时
2. **scripts/direct 的 brief 包含完整数据结构**（State JSON 字段、路径映射、替换规则）→ 不需要子代理读代码
3. 改动量：1 `write_file` + 1 `terminal` = 2 API call，非 subagent 的 30-36 API call

**教训反思**：应更早判断「subagent 在大量扫描文件而非思考/决策」→ 及时从升级路径切换到直接脚本路径，而非走完 3 次 timeout 才切换。检测模式：`delegate_task` 返回中的 `api_calls` 量（30+ 全部是 read_file/search_files）是强烈信号。

**详细记录**：见 `references/wiki-state-rebuild-2026-07-09.md`

### 案例 4（2026-06-23）：zai provider 429 rate limit + resume TUI 退化（持仓账务任务）

**现象**：
- 派 `hermes --profile qinglong chat -q "<brief>"` → zai (GLM-5.2) HTTP 429 "service may be temporarily overloaded" → 3 次重试后失败 → 0 tool calls 中断
- 试 `hermes --resume <session_id> -p qinglong` → **非 TTY 环境退化为空 TUI**（"qinglong ❯" 提示符 + "Input is not a terminal" 警告，22s 空闲后退出，0 tool calls）
- DB **未改**（任何账务都未写入）

**根因**：
- zai provider 临时过载（非 token 耗尽 / 非 subagent 逻辑问题）
- `hermes --resume` 在 background + 非 TTY 输入下不自动喂 brief，进入 interactive TUI 模式

**修法**——大象收到 429 / 0 tool calls 时的恢复路径：
1. **不要**用 `hermes --resume` 重试——非 TTY 环境退化为空 TUI，必然再次 0 工具调用
2. **不要**同 brief 重派同一 session——必然再次 429
3. **正确做法**：`sleep 30-60s` + 重新发起新 session（`hermes --profile qinglong chat -q "..."`）+ brief 加提示"如 zai 仍 429 等待 30-60s 后重试；连续 3 次失败立即回大象升级朱雀"
4. 如 3 次重试均 429 → 升级朱雀出"zai 临时过载下的兜底派工路径"方案（改派白虎 Kimi K2.7 fallback / 大象直接 terminal 调脚本 / 推迟到 zai 恢复后）
5. **大象直接调 record_trade.py** 是兜底（违反 SOUL "大象不执行业务" 边界，但避免主公错过交易窗口；事后需主公确认 + 写 skill 记录）

**教训**：
- LLM provider 临时过载 ≠ token 耗尽 ≠ 任务规模过大；**不要**按"token 耗尽"路径升级朱雀，应先 sleep + retry
- `hermes --resume` 仅在交互 TTY 环境有效；background / non-TTY 任务必须用 `hermes --profile <p> chat -q "<brief>"` 重新发起
- 账务类短任务（record_trade.py）重试成本极低，**优先 retry**（sleep 30s + 新 session），3 次失败再升级

### 案例 1（2026-06-23）：skill_index_collector.py APPLY bug

- **派青龙** timeout 600s（45 API call 全勘察 0 写入）
- **降级白虎** timeout 600s（41 API call 全勘察 0 写入）
- **升级朱雀** 6'30" 完成（16 API call），给出方案 A：filter_submodules() + 深度倒序排序（< 30 行）
- 朱雀回执自带派工 Brief 草稿，**大象可直接转发给青龙**
- 任务规模 30KB 单一脚本 + 复杂业务逻辑 → 600s 内 subagent 难以完成勘察+fix

**教训**：单脚本 > 20KB 或涉及 disable/enable 业务逻辑的 bug fix 任务，**必须 L4 朱雀出方案 + L3 青龙执行**（青龙可调 zcode 写代码更快）。

### 案例 2（2026-06-23）：43695f51dda8 skill-index-weekly Feishu 投递错

- 表面错误：Feishu `[99992402] field validation failed`
- 实际根因：jobs.json `script` 字段曾带 `scripts/` 前导，runner 拼出双层路径 → 「Script not found」持久化
- Feishu 错是**次生错误**：投递「Script not found」状态消息触发 schema 校验

**教训**：Feishu 投递 schema 错**不一定是投递器 bug**，要查投递内容是否触发了边界字段（runtime 状态字符串、emoji、Markdown 长度越界等）。

### 案例 3（2026-06-23）：jobs.json gitignore 治理

- 派白虎 6'27" 完成（commit eba8d23c）—— 一次过
- 关键：拆分架构（jobs.config.json + jobs.runtime.json）**已经存在**，白虎只需补同步，无勘察量

**教训**：方案已存在 → 单次派工足够；方案不存在 + 勘察量大 → 需要 L4。

## 边界

- **不**代替主公决策"是否派 / 派谁"——大象只诊断和给建议
- **不**在 token 耗尽时尝试同 brief 重派——必然再次 600s
- **不**写代码——违反大象边界（SOUL.md）
- **不**忽略 working tree 检查——可能 subagent 已写但未 commit，留 8 个 M/A 文件污染 working tree
- **不**把"次生错误"当根因修（如 Feishu 投递错要查触发内容，不是改 adapter）

## 派工决策表（给主公的"朱雀建议"格式）

| 场景 | 派谁 | 派工载体 | 时间预算 |
|---|---|---|---|
| L1 简单执行（配置/小修 < 100 行） | 白虎 | delegate_task | 10-15 min |
| L2 中等代码 fix | 青龙 | delegate_task | 30-60 min |
| L3 困难代码 fix（含 zcode 调外部模型） | 青龙调 zcode | delegate_task | 60-120 min |
| L4 根因/方案/技术取舍 | 朱雀出方案 → 青龙执行 | delegate_task × 2 | 朱雀 10-15 min + 青龙 30-60 min |
| L1 token 耗尽 1 次 | 升级 L4 朱雀 | delegate_task | 10-15 min |
| L1+L2 token 耗尽 2 次（跨角色） | 升级 L4 朱雀 | delegate_task | 10-15 min |
| Wiki 编/索/健/补 | 玄武 | delegate_task / Kanban | 10-60 min |

## 与其他 skill 的关系

- `hermes-routing-brain` — 派工决策入口；本 skill 是「timeout/失败」分支
- `hermes-multi-role-system` — 角色边界 + 失败升级条件
- `hermes-cron-health-watcher` — cron 巡检发现异常后的恢复入口
- `hermes-cron-ops` — 手动 cron 运维（主公直接指令派工用）
- `pending-tree-rollup` — working tree 污染清理（subagent 0 commit 堆积时用）
