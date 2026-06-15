# 门禁与闭环

> 自动 review、问题审查、经验结晶、commit 的权威定义。

## 证据包
目录 `execution_receipt/`；必需 codex.log、exit_code、before.sha256、after.sha256、changed_files.txt、execution_receipt.json。缺件或 exit_code != 0 → 门禁 fail，退回执行角色补齐。

## Review 门禁（三档自动审查 + 自动 commit）

任务完成后执行自动审查，统一入口为 Codex review gate（由 `scripts/review_gate.sh` 编排），按风险等级自动选择审查方式，通过后自动 commit。

**关键规则：review gate 是执行的最后一步，不是单独派工。** 谁执行任务，谁在任务完成后自动跑 review gate → auto commit。执行角色的派工 Brief 必须包含此收口指令。不需要等大象再派「现在去跑 review」。

```bash
scripts/review_gate.sh [--tier low|medium|high] [--uncommitted] [--single-review]
```

默认 review/auto commit 只针对本次任务路径：若设置 `CODEX_REVIEW_PATHS`，仅审查这些 pathspec；否则只使用已暂存文件作为本次任务范围。无关未跟踪/未暂存文件不再触发全局门禁失败，也不会被自动提交。未暂存任务文件和新增文件必须先暂存，或显式放入 `CODEX_REVIEW_PATHS`。`CODEX_REVIEW_AUTO_COMMIT_PATHS` 未设置时跟随 `CODEX_REVIEW_PATHS`，禁止回退到全仓 `git add -A`。

### Brief 路径对账（allowlist / forbidden list）

执行角色在跑 review gate 前和最终回传中，必须把实际 changed files 与派工 brief 的路径边界对账：

1. brief 必须提供"允许改动路径"和"禁止改动路径"（可为文件或目录 pathspec）。
2. 执行角色必须列出：
   - `actual_changed_files`：`git status --short` / `git diff --name-only HEAD` / 新 commit 的 `git show --name-only` 汇总；
   - `allowed_paths`：brief 允许路径；
   - `forbidden_paths`：brief 禁止路径；
   - `outside_allowed`：实际 changed files 减 allowed_paths；
   - `hit_forbidden`：实际 changed files 与 forbidden_paths 的交集。
3. `outside_allowed` 或 `hit_forbidden` 非空时，不得报普通 DONE：
   - 若改动已提交但内容可能可接受：回传 `DONE_WITH_CONCERNS`，明确标记"过程越界"，交大象按规则派朱雀/白虎判断；
   - 若改动未提交或存在高后果风险：回传 `BLOCKED`，停止继续扩大修改。
4. `CODEX_REVIEW_PATHS` 与 `CODEX_REVIEW_AUTO_COMMIT_PATHS` 必须逐路径列出本轮 allowed paths；不得用 `.`、`:/`、`git add -A` 或未解释的大范围目录掩盖路径越界。

执行角色在执行任务后，**必须使用 `scripts/review_gate.sh` 执行审查**，不再单独调用 `codex_review_gate.sh` 或 `opencode_review_gate.sh`。

### 三档划分

| 风险等级 | 审查方式 | 覆盖场景 |
|---|---|---|
| **低风险** (low) | 单次 opencode review（`scripts/opencode_review_gate.sh`） | 纯文本/文档/README、纯数据配置值修正、注释/日志/格式修改、新增独立轻量小工具（≤3 文件、≤50 行 diff） |
| **中风险** (medium) | 单次 opencode review（`scripts/opencode_review_gate.sh`） | 常规功能代码修改、测试补充、脚本修复、低后果 cron 变更、非高风险模块的规则/配置逻辑变更；≤7 文件、≤350 行 diff 或跨文件逻辑变更 |
| **高风险** (high) | 单次 codex review（`scripts/codex_review_gate.sh`） | SQL/迁移/回填、权限/密钥/provider 配置、删除/清理/重启、实盘/交易参数、高后果 cron、跨模块重构、对外发送逻辑 |

### 风险等级自动检测

`scripts/review_gate.sh` 会根据变更文件自动检测风险等级，也接受 `REVIEW_TIER` 环境变量或 `--tier` 参数显式指定。

自动检测规则：
- **低风险**：所有文件为文档/纯配置/注释类修改，且 ≤3 文件、≤50 行 diff
- **高风险**：命中以下任意模式 → 自动升级为 high
  - `.sql` 文件、`migrations/`、`migrate_*`
  - `.env`、`secrets`、`credentials`、`provider` 相关文件
  - `cron/jobs.json`、定时任务配置
  - 交易/实盘/订单/持仓相关文件
  - `delete`、`remove`、`cleanup`、`purge` 相关路径
  - `restart`、`reboot` 相关路径
  - Diff 中包含 DROP TABLE/TRUNCATE/DELETE FROM 等 SQL 破坏操作
  - Diff 中包含硬编码凭据（api_key/private_key/secret/password/token）
  - Diff 中包含 provider 交易/兑换/券商相关配置
- **中风险**：不满足低风险条件，且未命中高风险模式；多文件逻辑变更默认 medium

### 审查流程

执行角色完成修改 → fresh verification → `scripts/review_gate.sh`

审查方式分级：
- **low** → opencode review 一次
- **medium** → codex review 一次
- **high** → opencode review + codex review 两次，均通过才放行

全部通过 → **自动 commit**；有阻断 → 退回修复。

### 自动 commit

review 通过后**自动执行 `git add` + `git commit`**，不再需要执行角色手动分步提交。

- 三个等级均支持自动 commit（`CODEX_REVIEW_AUTO_COMMIT=1` 默认开启）
- 仅在 `--uncommitted` 模式下生效
- 存在 untracked 文件时拒绝自动提交（review diff 不覆盖 untracked 内容）
- 存在已 staged 变更时拒绝自动提交（不混入预存变更）
- 可用 `CODEX_REVIEW_AUTO_COMMIT_MESSAGE="..."` 指定提交信息
- 可用 `CODEX_REVIEW_AUTO_COMMIT_PATHS="path1 path2"` 限定 staged pathspec
- 自动 commit 失败（如 untracked/已 staged 阻断）不改变 review 通过 verdict，需手动 commit

### 审查重点

- Codex 审查重点：bug、行为回归、配置误伤、脏改动、遗漏测试和高后果风险
- Opencode 审查重点：语法错误、安全红线（硬编码凭据、SQL 注入、eval/exec、路径穿越、命令注入）、基本代码质量

### Review 失败处理

| 情况 | 后续动作 |
|---|---|
| low/medium review 有阻断 findings | 退回执行角色修复；重新 `scripts/review_gate.sh` |
| high codex review 有阻断 findings | 退回修复；修复后重新 `scripts/review_gate.sh` |
| codex review 命令失败/输出不清/无法覆盖风险 | 大象派白虎做问题审查/风险排查，或退回补齐门禁证据 |
| 发现 bug、行为回归、安全/数据/权限风险、遗漏关键测试、无关脏改动 | 大象派白虎做问题审查/风险排查，白虎给出 blocker、风险和建议处置路径 |
| 只有非阻断说明项 | 执行角色在回传中说明取舍；不阻断 commit |

### 绕过机制

- `--single-review`：兼容旧调用；当前高风险默认已只用一次 codex review
- `REVIEW_TIER=low` 或 `--tier low`：显式指定降级（高风险场景不应降级）
- `OPENCODE_REVIEW_ENABLED=0`：跳过 opencode review
- `CODEX_REVIEW_ENABLED=0`：跳过 codex review（仅低风险场景用 opencode 足矣）

## 白虎问题审查 / 风险排查

以下情况才派白虎：`scripts/review_gate.sh` 发现 bug/风险/行为回归/脏改动/测试缺口（见上表失败处理），破坏性或不可逆操作，权限/凭据/provider，实盘，对外发送，用户显式要求白虎审查，或自动 review 结论不清。

白虎以问题审查为主，不作为默认 review 后二次门禁，不负责默认 commit；但审查/排查结论 clear 且满足本节 commit 条件时，可直接提交，避免无意义回派青龙。

| 结论 | 含义 | 后续动作 |
|---|---|---|
| `clear` | 问题不成立或风险已可接受 | 若未发生新改动，白虎可基于 `clear` 和既有 fresh verification 按原提交范围直接 commit；若发生新改动，则白虎需重新 fresh verification + `scripts/review_gate.sh`，通过后可直接 commit |
| `note` | 有非阻断改进或说明 | 执行角色说明取舍；必要时修正后重新 review |
| `risk` | 存在需方案判断的风险 | 大象派朱雀研究/出方案，确认方案后由青龙执行 |
| `block` / `fail` | 存在阻断问题 | 退回对应执行角色修复；修复后重新 fresh verification + `scripts/review_gate.sh` |

## Verification Before Completion（子会话回传前必须 fresh verification）

子会话在回传完成状态前，必须在**最后一次文件改动之后**执行至少一次 fresh verification：

- **适用场景**：任何对源代码、测试、配置、规则、脚本、SQL、数据文件的修改
- **verification 形式**（至少其一）：
  - `py_compile`：`python3 -m py_compile <modified_file>` 检查语法
  - `pytest`：运行受影响模块的单测
  - `smoke test`：`python3 -c "..."` 快速验证核心逻辑
  - `layout check`：`python3 scripts/check_hermes_layout.py --strict`（当修改涉及目录结构或规则文件时）
  - 项目的原生 build/lint 命令
- **关键约束**：
  - verification 必须在最后一个代码改动**之后**执行，不得复用之前缓存或早前的验证结果
  - 如果 verification 失败，必须修复后再回传，不得回传失败的验证结果
  - 简单的纯文本注释/README 修改可跳过，但需在回传中注明
- 回传时必须包含：执行的 verification 命令 + 执行结果（成功/失败 + 关键输出）

## Review 接收规则（review / 白虎审查后修复角色的行为规范）

收到 review 阻断 findings，或白虎审查结论后，负责处理的角色必须遵守以下行为规范：

1. **逐条理解**：先完整阅读每条 review/审查修复项或风险项，理解问题本质，不跳过任何一条。
2. **精准处理**：只处理 review/审查指出的问题，不做无关优化、重构、风格调整；必要连带修复须单独说明。
3. **fresh verification**：修复完成后执行至少一次 fresh verification（见上节规则），确认修复本身正确且不破坏现有功能。
4. **异议处理**：对某项反馈有技术性异议时，在回传中明确说明理由（为什么不同意、有什么风险、建议替代方案），**不得忽略或绕过** review/审查反馈。需要技术取舍时派朱雀研究/出方案；需要风险判断时派白虎审查。
5. **回传格式**：修复角色回传时必须明确列出：
   - 修复了哪些项（按 review/审查编号或描述）
   - 如何验证的（命令 + 结果）
   - 使用的是 `scripts/review_gate.sh`
   - 是否有异议（如有，附理由和替代建议）
   - 路径边界对账：`actual_changed_files`、`allowed_paths`、`forbidden_paths`、`outside_allowed`、`hit_forbidden`；若差集/交集非空，状态必须为 `DONE_WITH_CONCERNS` 或 `BLOCKED`，不得报普通 `DONE`。

修复完成后重新执行 fresh verification 和 `scripts/review_gate.sh`；通过后自动 commit。白虎不作为默认二次审查门禁。

## 结晶与 Commit
- **任务收口强制结晶**：凡进入派工/执行闭环的任务，无论成功、失败、阻塞、取消，只要产生任务结论，收口前必须执行 Rainevo crystallize；失败任务使用 `--verdict fail`。
- **commit 前强制结晶**：凡产生 commit 的任务，必须在 commit 前完成结晶。标准顺序为：最后一次改动 → fresh verification → `scripts/review_gate.sh` review → review pass 后执行 Rainevo crystallize → auto commit。
- **结晶命令**：`python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict <pass|fail> --conclusions "<结论1;结论2;证据/边界>" --domain <domain>`。
- **必填内容**：task / verdict / conclusions / domain；有 commit 时 conclusions 必须包含 commit hash（若 commit 尚未生成则写 pending，并在 commit 后 receipt 关联）、verification/review 证据、执行角色/载体。
- **失败/阻塞结晶**：必须写清失败阶段、错误证据、已尝试路径、停止重试原因和下一步建议；长日志或外部素材先写 raw，再 crystallize 指向 raw。
- **默认 commit**：`scripts/review_gate.sh` 审查通过后自动执行 `git add && git commit`，不再需要手动分步执行。具体流程：
  - `scripts/review_gate.sh` 内自动检测风险等级 → 执行对应审查 → 通过后先 crystallize → 再 `git add` + `git commit`
  - 自动 commit 使用 `CODEX_REVIEW_AUTO_COMMIT_MESSAGE` 或默认信息 `chore: apply reviewed changes`
  - 存在 untracked 文件或预 staged 变更时自动拒绝，但 verdict 仍标记为 pass
- **白虎 commit**：白虎审查/排查后结论为 `clear`，且提交范围明确、无阻断风险、fresh verification 有效（若白虎改过文件则必须重新执行）、必要 `scripts/review_gate.sh` 通过时，白虎可按提交范围直接 `git add && git commit`。白虎不得提交无关 tracked dirty files；高后果/权限/实盘/对外发送只给风险和处置路径，落地回朱雀方案或青龙执行。
- **提交范围**：源码、测试、规则、核心文档/配置、迁移、技能代码/SKILL。
|- **排除**：运行态、数据、报告、记忆、训练/模型产物、agent 缓存、个人状态文件。
  - **字段级运行态排除**：`cron/jobs.json` 如作为 legacy merged view 或兼容文件仍存在，只有配置字段可随明确配置变更提交；以下字段属于运行态，不应提交：`next_run_at` / `last_run_at` / `last_status` / `last_error` / `last_delivery_error` / `updated_at` / `paused_at` / `paused_reason` / `state`。这些字段应由 runtime 文件（如 `cron/jobs.runtime.json`）或调度器运行时状态承载，不得作为"同步状态"混入 source/config commit。
- **豁免/聚合**：纯聊天、即时问答、澄清、无派工且无长期价值的只读查询可跳过；只读调查/方案/审查/复盘只要形成可复用结论就必须结晶；高频 cron/watcher 的 no-op 成功心跳可按日/周聚合结晶，失败/异常/修复/策略变化必须逐次结晶。
- **结晶失败处理**：commit 任务若 crystallize 失败，先降级写 raw 或 `rainevo write`；降级也失败则阻塞 commit 并回报。高频 no-op cron 可 fail-open，但必须写漏结晶审计日志，后续由玄武聚合补录。

## 输出/高后果
白虎审查先给人可读摘要，再给问题结论、证据、风险和建议处置路径。破坏性、对外发送、实盘参数、凭据/provider、不可逆数据操作不作为白虎落地主路径；需要落地时回朱雀方案或青龙执行，并明确对象、范围、可恢复性、窗口。
