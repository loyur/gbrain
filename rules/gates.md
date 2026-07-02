# 门禁与闭环

> fresh verification、自动 review、问题审查、经验结晶和 commit 的唯一规则源。

## 证据包

执行角色回传完成状态前，必须留下可复核证据：

- `execution_receipt/`：需要 codex.log、exit_code、before.sha256、after.sha256、changed_files.txt、execution_receipt.json。
- 缺件、exit_code != 0、验证命令未执行或证据无法对应最终 diff，门禁视为 fail，退回执行角色补齐。
- 大象只调度门禁和汇总证据，不做二次 review、不直接 commit。

### 验证标准声明（Completion Contract 补充，2026-07-02）

> 借鉴 Hermes v0.18.0 官方 Completion Contract 5 字段思路，鼓励在 Brief 中显式声明验证标准，提升可审计性。
> 本段**不替代** execution_receipt 6 件套，仅作为补充描述层。

鼓励（非强制）在执行类 Brief 中包含以下声明：

| 字段 | 含义 | 示例 |
|---|---|---|
| **outcome** | 预期交付物 | "修改 `cron/no_agent/X.sh`，添加静默逻辑" |
| **verification** | 验证方式 | "脚本成功时 stdout 为空，失败时输出 【ERROR】 前缀" |
| **constraints** | 约束条件 | "不修改 cron job schedule" |
| **boundaries** | scope 内外分界 | "仅改 wrapper 脚本，不改 Python 主逻辑" |
| **stop_when** | 停止条件 | "review_gate verdict=PASS 且 path 抽查无越界" |

有声明时执行角色逐项对照回传；无声明时按原有 evidence-only 模式执行。

## Fresh Verification (Verification Before Completion)

任何源代码、测试、配置、规则、脚本、SQL 或数据文件修改后，执行角色必须在最后一次文件改动之后至少跑一次 fresh verification，不得复用之前缓存或早前的验证结果。

常用验证：

- `py_compile`：`python3 -m py_compile <modified_file>`
- `pytest`：运行受影响模块的单测或最小相关测试集
- `smoke test`：`python3 -c "..."` 验证核心路径
- `layout check`：修改目录结构、规则或入口文档时跑 `python3 scripts/check_hermes_layout.py --strict`
- `manual check`：无法自动化时说明检查对象、输入、预期和实际结果

没有 fresh verification 的完成回传不合格。

## Review Gate

> 详细工作流指南见 `skills/software-development/hermes-review-gate/SKILL.md`。以下为规则汇总。

**"review" 语义**：主公或系统说"review"、门禁通过后提交"，走 hermes-review-gate 工作流：
`git add <files>` → 设置 `CODEX_REVIEW_PATHS` / `CODEX_REVIEW_AUTO_COMMIT_MESSAGE` → 跑 `scripts/review_gate.sh` → PASS → **auto-commit**。

**高风险→codex，其余一律 opencode**。详细规则见 `hermes-review-gate` skill。统一入口为 Codex review gate（由 `scripts/review_gate.sh` 编排）。

统一入口：

```bash
scripts/review_gate.sh [--tier low|medium|high] [--uncommitted]
```

Auto-commit 前置条件（必须满足才能 auto-commit）：
1. 改动已 stage（`git add <files>`）
2. `CODEX_REVIEW_PATHS` 已设置（逗号分隔的 pathspec）
3. `CODEX_REVIEW_AUTO_COMMIT_MESSAGE` 已设置（不设则 fallback 默认 msg）
4. 无超出 pathspec 范围的 staged 文件
5. 无 untracked 文件（或已被 .gitignore 排除）
6. review verdict = PASS

若不满足 auto-commit 条件（如 PYTHONPATH 问题阻塞 crystallize），review verdict 仍有效，可手动 `git commit`。

Corex 会话内的本地代码操作，默认用 Corex 内部 diff review + fresh verification 收口；不再额外跑外部 reviewer。非 Corex 载体仍可按 `scripts/review_gate.sh` 执行。

详细 tier 路由、env var 配置、auto-commit 和受阻排查全部由 `hermes-review-gate` skill 定义，执行前加载该 skill。

## 路径边界

执行角色跑 review/commit 前，必须让本轮任务范围可被 Git pathspec 复核：

- Brief 必须给出允许改动路径；有高风险或易越界文件时同时给出禁止路径。
- `CODEX_REVIEW_PATHS` 必须逐路径列出本轮允许 review 的文件/目录；`CODEX_REVIEW_AUTO_COMMIT_PATHS` 默认应与其一致。
- 禁止用 `.`、`:/`、`git add -A`、`git add --all` 或未解释的大范围目录掩盖路径越界。
- 若实际改动超出允许路径或命中禁止路径，不得报普通 DONE；未提交时回 `BLOCKED`，已提交但可能可接受时回 `DONE_WITH_CONCERNS`。
- `cron/jobs.json` 若作为 legacy merged view 存在，只允许明确配置字段进入 git；`next_run_at`、`last_run_at`、`last_status`、`last_error`、`last_delivery_error`、`updated_at`、`paused_at`、`paused_reason`、`state` 属运行态，不应提交。

## Review 失败处理

| 情况 | 后续动作 |
|---|---|
| review 命令失败、输出不清、证据缺失 | 退回执行角色补齐门禁证据；连续不清再派白虎排查 |
| review 命令失败、输出不清、证据缺失 | 退回执行角色补齐门禁证据；连续不清再派朱雀排查 |
| opencode/codex 有阻断 findings | 执行角色修复；需要风险判断时派朱雀；需要技术取舍时派朱雀出方案 |
| 发现 bug、行为回归、安全/数据/权限风险、关键测试缺口、无关脏改动 | 大象派朱雀做问题审查/风险排查；朱雀给出 blocker、证据、风险和处置路径 |
| 只有非阻断说明项 | 执行角色可记录原因后继续收口 |

修复完成后必须重新跑 fresh verification 和 `scripts/review_gate.sh`。

## 审查介入边界

朱雀不作为默认 review 后二次门禁，只在以下情况介入审查：

- 用户显式要求审查。
- review gate 发现 bug、风险、回归、脏改动、测试缺口或结论不清。
- 破坏性/不可逆操作、权限/凭据/provider、实盘、对外发送等高后果场景需要风险排查。

朱雀给出审查结论和处置路径；需要修复时由青龙或白虎执行。

## Commit

满足以下条件才 commit：

1. 最终 diff 只包含本任务范围。
2. fresh verification 已在最后一次改动后执行并通过。
3. Codex 内部 review + fresh verification 已通过；非 Codex 载体则 `scripts/review_gate.sh` 已通过，或有明确、合规的绕过记录。
4. 需要结晶的经验已写入 Rainevo，或已记录无法结晶原因。

提交主体：

- 执行角色默认负责自身改动的 commit。
- 青龙负责中等任务、困难任务和 zcode 结果的复验、review gate、修正与 commit。
- 白虎只在其审查/排查范围内满足条件时可 commit。
- 大象不提交业务改动；仅在自身 rules/AGENTS/SOUL/skills 元规则变更且门禁通过时可收口提交。

commit message 保持短句，说明任务结果，不写门禁流水账。

## 结晶

以下任务收口前必须尝试 Rainevo crystallize：

- 跨会话可复用经验、稳定修复模式、运行踩坑、调度规则、权限/路径/provider 决策。
- 失败复盘、重要技术取舍、高后果操作边界。
- 规则/AGENTS/SOUL/skills 元规则变更。

命令：

```bash
python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict <pass|pass-with-note> --conclusions "<最多5条原子结论>" --domain <supremeformless|process|infra>
```

- `--verdict` 当前只接受 `pass` 或 `pass-with-note`；失败、阻塞和未完全闭环的任务用 `pass-with-note`，并在 conclusions 写清失败阶段、证据和下一步。
- `--domain` 当前只接受 `supremeformless`、`process`、`infra`。
- 有 commit 时 conclusions 必须包含 commit hash、verification/review 证据、执行角色/载体。
- Rainevo 临时不可用时可 fail-open，但必须在回传中说明未结晶原因；高频 no-op cron 可记录漏结晶审计，后续由玄武聚合补录。

## 高后果输出

破坏性、对外发送、实盘参数、凭据/provider、不可逆数据操作必须明确对象、范围、可恢复性和窗口。方案歧义、元规则冲突或风险边界不清时先澄清；否则按朱雀方案由青龙落地。

## 自检门禁（Self-Check）

所有 profile 任务回传 `DONE` 前必须跑 `profiles/baihu/skills/baihu-self-check-impl/scripts/baihu_self_critique.py` 并附 verdict。
所有 profile 共享同一脚本及模板（原 qingshe-self-check 已物理合并至 baihu-self-check-impl），避免技能冗余。

### 通用流程

1. **准备 4 件套**：在 `<task_dir>` 下创建 `baseline.md`、`intent.md`、`candidate.md`、`harness.md`（模板参考 `profiles/baihu/skills/baihu-self-check-impl/templates/`）。
2. **执行脚本**：
   ```bash
   python3 profiles/baihu/skills/baihu-self-check-impl/scripts/baihu_self_critique.py \
     --work-dir <task_dir> \
     --output <task_dir>/self_critique_verdict.json
   ```
3. **回传 verdict**：将 `PASS` / `PASS_WITH_NOTE` / `FAIL` 附在 `DONE` 回传中。
4. **失败重试**：若 `verdict=FAIL`，按角色表重试或升级（最多重试 1 次）。
5. **独立性**：self-check 不替代 `review_gate`，两者独立运行。

### 角色差异

| Profile | 模板来源 | 二次 FAIL 升级对象 |
| :--- | :--- | :--- |
| **baihu** | baihu-self-check-impl（原 qingshe-self-check 迁入） | 朱雀出方案 |
| **qinglong** | 复用 baihu-self-check-impl 模板 | 朱雀出方案 |
