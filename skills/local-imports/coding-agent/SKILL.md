---
name: coding-agent
automation_role: on-demand-tool
version: 1.0.0
author: openclaw
compatibility: openclaw >= 1.0
description: >-
  当青龙（qinglong）需要执行编程代码任务时激活：源代码逻辑修改、多文件实现、
  重构、代码级 bug 修复、与代码直接相关的测试验证、CI 修复、接口变更。
  本 Skill 是青龙的代码执行技能入口，定义代码任务的执行规范、证据包要求、验证标准和 Spark review 门禁。
triggers:
  - "coding task"
  - "代码实现"
  - "修复测试"
---

# coding-agent（青龙代码执行技能）

## 系统定位

coding-agent 是青龙（`agentId="qinglong"`）的代码执行技能。

- 青龙承接复杂/高风险代码、配置、SQL、cron、文件和批处理等执行任务；中低难度受限执行优先交白虎（SmallCode CLI）
- 朱雀只负责研究、根因分析和技术方案；代码执行不默认派朱雀
- 所有源代码修改必须通过本 Skill 的规范执行
- 编码前先用 **CodeBase Memory MCP** 查调用链/影响范围（`trace_path`、`detect_changes`），减少 LLM 幻觉
- 完成后必须 fresh verification，再运行 `~/.hermes/scripts/review_gate.sh`；无阻断 findings 时由青龙提交

## 何时激活

- 以下语义自动激活本 Skill（由大象路由）：
  - 修改源代码逻辑（函数、类、模块、接口）
  - 修复代码 bug / 测试失败 / CI 失败
  - 多文件实现 / 重构 / patch / diff / PR 修改
  - 新功能实现（源码级别）
  - 与代码修改直接相关的测试编写与验证
  - 代码性能优化 / 代码审查后的修正

## 不承接（边界铁律）

| 类型 | 正确路由 | 原因 |
|------|---------|------|
| 中低难度单文件/少量文件代码或配置小改 | 白虎（baihu） | SmallCode CLI + CodeBase Memory 受限执行，青龙负责后续集成验证和 commit |
| 复杂配置 / cron / SQL / 迁移 | 青龙 | 高后果或需要完整验证设计 |
| 自动化脚本 / 文件操作 / 数据处理 | 白虎或青龙 | 中低难度先白虎（SmallCode CLI）；跨模块、长链或高风险交青龙 |
| 批处理 / 巡检 / 回填 / 周期性流水线 | 青龙 | 长链闭环和验证责任 |
| 问题审查 / 风险排查 / 疑难验证 | 白虎（baihu） | 审查类任务 |
| 研究 / 调研 / 方案对比 / 根因分析 | 朱雀（zhuque） | 研究类任务 |

> 若任务需要先研究方案或根因，不自行硬做，先回流朱雀。

## Recall Gate（与 `AGENTS.md §6A` 对齐）

当本 Skill 被激活后，在动手改代码前，先产出 Recall Brief。

**默认只查 2 层：**
1. `MEMORY.md`
2. 本 `SKILL.md`

**仅当满足任一条件时，扩展到第 3 层（只补查 1 个最相关来源）：**
- 涉及跨模块/跨系统联动修改（如 dxwx → dayinxisheng 数据流）
- 涉及数据库 schema、migration、API 接口变更
- 近期有相关失败归因（`.learnings/*`）或 fusion recall 记录
- 代码目标与现有架构/规范出现冲突，需要确认约束

**第 3 层优先源：**
- 涉及 dxwx 数据流 → `skills/dxwx/SKILL.md`
- 涉及 dayinxisheng 账务/交易 → `skills/dayinxisheng/SKILL.md`
- 涉及记忆/知识编译 → `skills/rainevo/SKILL.md`
- 历史坑点 / 失败归因 → `.learnings/*`
- 文件落点不明 → fusion recall

## 执行规范

### 1. 任务理解

收到任务后，先明确：
- **改动范围**：哪些文件、哪些函数/类
- **验收标准**：任务描述中的明确验收条件
- **边界约束**：不能碰什么、不能改什么
- **回归风险**：改动可能影响哪些下游消费者

复杂执行任务若 Dispatch Brief 未提供本地预处理结果，且任务涉及多文件、
大 diff/日志、跨模块、迁移/配置风险或门禁不确定性，动手前先按需运行 CodeBase Memory：

```bash
# 查调用链/依赖关系
codebase-memory-mcp cli trace_path '{"project":"Users-loyuruan-.hermes","function_name":"target_fn","depth":3}'

# 查影响范围
codebase-memory-mcp cli detect_changes '{"project":"Users-loyuruan-.hermes"}'

# 搜引用处
codebase-memory-mcp cli search_code '{"project":"Users-loyuruan-.hermes","pattern":"symbol_name"}'
```

这些操作 <1s，0 LLM token 消耗，减少 LLM 幻觉。
该输出只作为候选计划和风险清单；青龙仍需自行读取代码、验证事实。

### 2. 编码执行

- 角色模型、runtime、fallback、thinking 等路由配置只以 `~/.hermes/config.yaml` 为准
- 工作目录：`/Users/loyuruan/.hermes`

### 2A. Edit 工具纪律

- 优先用 `rg` / `sed -n` / `nl -ba` 精确定位，再做小块 edit。
- `edit.oldText` 必须尽量短，目标控制在 5-40 行；不得把整文件或大段函数塞进一次精确替换。
- 一次 exact-match 失败后，必须重新读取目标片段确认当前内容；不得用更大的 `oldText` 盲目重试。
- 大段重写或结构性改动，改用分块 edit、脚本化 AST/格式化工具，或先生成临时 patch 再验证；不要依赖整文件文本匹配。
- 工具输出被截断时，只补读必要片段，不要反复读取整文件。
- 连续 2 次 edit 失败、出现 `Context overflow`、`EmbeddedAttemptSessionTakeoverError` 或 `lost active execution context` 时，停止当前尝试并回传阻塞原因，等待主会话重新开干净子会话或切换执行模型。

### 3. 验证要求

改动完成后，**必须**运行与本次修改直接相关的验证：

| 验证类型 | 适用场景 | 示例 |
|---------|---------|------|
| 语法检查 | 所有 Python 文件 | `python3 -m py_compile <file>` |
| 单元测试 | 有对应测试时 | `pytest tests/test_xxx.py -v` |
| 集成验证 | 涉及数据流 / 接口 | `python3 scripts/xxx.py --dry-run` |
| Import 检查 | 新增模块 / 重命名 | `python3 -c "import xxx"` |

> 验证只覆盖与本次代码修改直接相关的行为，不替代 `~/.hermes/scripts/codex_review_gate.sh`。

### 4. 禁止事项

- ❌ 不越权修改与当前代码目标无关的系统配置
- ❌ 不自行决定跳过验证步骤
- ❌ 不跳过 fresh verification 和 `~/.hermes/scripts/codex_review_gate.sh`
- ❌ 不承接非代码任务

## 证据包（`execution_receipt/`）

每次代码任务完成后，**必须**写入以下证据文件：

| 文件 | 内容 | 生成方式 |
|------|------|---------|
| `codex.log` | 执行命令与输出 | 自动记录 |
| `exit_code` | 最终退出码（`0` 表示成功） | 自动记录 |
| `before.sha256` | 改动前文件 SHA256（`NEW` 表示新增） | `git diff --name-only` + `shasum` |
| `after.sha256` | 改动后文件 SHA256 | `shasum` |
| `changed_files.txt` | 变更文件列表（每行一个） | `git diff --name-only` |
| `execution_receipt.json` | 结构化 receipt（status / changedFiles / verification / artifacts） | 手动组装 |

### execution_receipt.json 结构

```json
{
  "status": "ok | error",
  "changedFiles": ["path/to/file1.py", "path/to/file2.py"],
  "verification": [
    {
      "command": "验证命令",
      "exitCode": 0
    }
  ],
  "artifacts": {
    "description": "本次任务产出说明",
    "receiptDir": "execution_receipt"
  }
}
```

### 证据包门禁

- 缺件或 `exit_code != 0` → 门禁失败，退回青龙补齐
- 验证命令失败 → 不得提交
- `~/.hermes/scripts/review_gate.sh` 发现 bug、行为回归、风险、脏改动或测试缺口 → 不得提交，回传问题并由大象派白虎审查排查

## 任务输出模板

完成代码任务后，青龙应输出：

```
## 完成报告

### 改动文件
- `path/to/file1.py`：改动说明
- `path/to/file2.py`：改动说明

### 验证结果
| 命令 | 退出码 |
|------|--------|
| `python3 -m py_compile ...` | 0 |
| `pytest ...` | 0 |

### 证据包
- 路径：`execution_receipt/`
- 状态：`ok`
```

## Review 闭环

| review/审查结果 | 青龙后续动作 |
|-------------|------------|
| `~/.hermes/scripts/review_gate.sh` 无阻断 findings | 按任务范围提交并回传证据 |
| `~/.hermes/scripts/review_gate.sh` 有 bug/risk/回归/脏改动/测试缺口 | 不提交，回传问题，等待白虎（baihu）问题审查/风险排查 |
| 白虎 `note` | 说明取舍；必要时修正后重新 review |
| 白虎 `risk` / `block` / `fail` | 按结论修正或等待朱雀方案 → fresh verification → 重新 review |

---

## ⚠️ Avoid（反模式 / 常见陷阱）

> 从历史失败中提炼的"不要做"清单。

- 越权修改无关系统配置（只改任务目标范围内的文件，不动其他模块配置）
- 跳过验证直接宣告完成（必须通过 py_compile / pytest / import 检查至少一项）
- 修改非任务目标的文件（git diff 范围必须与任务描述一致，不"顺手"改其他文件）
- **不查 working tree 状态直接 `git add`**：working tree 里若已堆了未 commit 改动（旧 subagent 残留 / cron 跑出 / 派工落下的 disable），`git add .` 或 `git add <target>` 后 commit 会污染本次 commit 范围。修复前**必须** `git status -s | wc -l` 查变更总数；> 5 项时**逐文件 stage** (`git add scripts/xxx.py`) 并 `git show --stat` 复核本次 commit 的 `changed files` 是否严格等于任务范围。\n- **CLI 调试用裸命令+短路径**：`~/.local/bin/` 不在默认 PATH，CodeBase Memory 的 CLI 命令必须用全路径 `/Users/loyuruan/.local/bin/codebase-memory-mcp`，或用临时 `export PATH="$HOME/.local/bin:$PATH"` 再调。写 brief 或 skill 引用时直接写全路径，避免运行时 \"command not found\"。
- **shell 测试用 `[ -f "~/path/..." ]`**：`~` 在双引号里不会被 tilde expand，永远返回 false，导致"文件不存在"假阴性。正确写法：`[ -f "$HOME/path/..." ]` 或裸 `test -f ~/path/...`。Hermes 派工脚本里常踩，写备份验证、目标文件存在性检查时尤其要警惕。

## ✅ Check（验证清单）

> 任务完成前必须逐项确认的检查点。

- [ ] `py_compile` 所有改动文件（`python3 -m py_compile <file>` 通过）
- [ ] `git diff` 确认改动范围（只包含任务相关文件，无意外变更）
- [ ] 证据包完整性（`execution_receipt/` 下 6 个必需文件全部存在）
- [ ] **commit 前 `git status -s | wc -l` ≤ 5**（working tree 干净），或显式逐文件 stage 后 `git show --stat HEAD` 复核本次 commit 仅含目标文件
- [ ] **编码前用 CodeBase Memory MCP 做了代码理解**（`trace_path` / `search_code` / `detect_changes`，至少一项）

## 🔴 Risk（边界风险）

> 已知的边界条件和风险场景。

- 跨模块联动回归（改动 dxwx 数据格式后 dayinxisheng 消费端未同步适配）
- 测试覆盖不足（改动路径未被现有测试覆盖，需手动补充验证）
- 超时（复杂重构或跨文件联动时，默认 1200s 可能不够，需提前申请上浮）
- **Import 路径陷阱**：`~/.hermes/skills/` 下的 Python 代码依赖 `skills` 包路径，详见 `references/hermes-skills-import-paths.md`

- 安全移除遗留代码路径：见 `references/remove-legacy-code-path.md`（保持名称为薄包装器 + 测试更新 + 自引入陷阱）
- 内联删除委托包装器（整块删除包装器、调用点直调底层函数）：见 `references/inline-delegation-wrapper.md`（与 remove-legacy-code-path.md 互补的策略）
- Python：遵循 PEP 8，使用 f-string，类型注解推荐
- 数据库：模块内部可用 SQL，但对外入口必须通过 record_trade.py 等封装
- 配置文件：YAML/JSON 格式，不得硬编码环境相关值
- 日志：使用标准 logging，关键操作必须有日志
- 错误处理：不得静默吞异常，必须有明确的错误信息或日志
