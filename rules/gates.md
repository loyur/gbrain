# 门禁与闭环

> fresh verification、自动 review、问题审查、经验结晶和 commit 的唯一规则源。

## 证据包

执行角色回传完成状态前，必须留下可复核证据：

- `execution_receipt/`：需要 codex.log、exit_code、before.sha256、after.sha256、changed_files.txt、execution_receipt.json。
- 缺件、exit_code != 0、验证命令未执行或证据无法对应最终 diff，门禁视为 fail，退回执行角色补齐。
- 大象只调度门禁和汇总证据，不做二次 review、不直接 commit。

## Fresh Verification

任何源代码、测试、配置、规则、脚本、SQL 或数据文件修改后，执行角色必须在最后一次文件改动之后至少跑一次 fresh verification。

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

tier 路由（低中→opencode，高→codex）、auto-commit env var 配置和受阻排查全部见 `hermes-review-gate` skill。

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

实际分档与 `scripts/review_gate.sh` 保持一致：

| 风险等级 | Review | 典型场景 |
|---|---|---|
| low | Codex internal review / review_gate | 文档、README、注释、日志、纯格式或纯低风险配置；≤3 文件且 ≤50 行 diff |
| medium | Codex internal review / review_gate | 常规功能代码、脚本修复、测试补充、低后果 cron、非高风险规则/配置逻辑；未命中 low/high 时默认 medium |
| high | codex review | SQL/迁移/回填、权限/密钥/provider、删除/清理/重启、实盘/交易参数、高后果 cron、跨模块重构、对外发送逻辑 |

自动检测规则：

- low：所有变更都属于文档/纯配置/注释类，文件数和 diff 行数在 low 限制内。
- high：命中 `.sql`、`migrations/`、`migrate_*`、`.env`、`secrets`、`credentials`、`provider`、`cron/jobs.json`、交易/实盘/订单/持仓、删除清理、重启、破坏性 SQL、硬编码凭据等任一模式。
- medium：不满足 low，且未命中 high。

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
| opencode/codex 有阻断 findings | 执行角色修复；需要风险判断时派白虎；需要技术取舍时派朱雀出方案 |
| 发现 bug、行为回归、安全/数据/权限风险、关键测试缺口、无关脏改动 | 大象派白虎做问题审查/风险排查；白虎给出 blocker、证据、风险和处置路径 |
| 只有非阻断说明项 | 执行角色可记录原因后继续收口 |

修复完成后必须重新跑 fresh verification 和 `scripts/review_gate.sh`。

## 白虎介入边界

白虎不是默认二次门禁，只在以下情况介入：

- 用户显式要求白虎审查。
- review gate 发现 bug、风险、回归、脏改动、测试缺口或结论不清。
- 破坏性/不可逆操作、权限/凭据/provider、实盘、对外发送等高后果场景需要风险排查。

白虎可以修复其审查过程中发现的局部、低风险问题，并在满足本文件门禁后 commit。独立“修某个 bug”任务仍派青龙/青蛇；SQL、删除、凭据、对外发送、实盘等高后果落地不由白虎承接，需回朱雀方案或青龙执行。

## Commit

满足以下条件才 commit：

1. 最终 diff 只包含本任务范围。
2. fresh verification 已在最后一次改动后执行并通过。
3. Codex 内部 review + fresh verification 已通过；非 Codex 载体则 `scripts/review_gate.sh` 已通过，或有明确、合规的绕过记录。
4. 需要结晶的经验已写入 Rainevo，或已记录无法结晶原因。

提交主体：

- 执行角色默认负责自身改动的 commit。
- 青龙负责中等任务、困难任务和 Claude CLI 结果的复验、review gate、修正与 commit。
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

以下每个 profile 任务回传 DONE 前必须跑 `qingshe_self_critique.py` 并附 verdict。所有 profile 共享同一个脚本（profile-agnostic 调用），避免技能冗余。

### qingshe

qingshe profile 完整门禁（含独立 skill + 4 件套模板）。具体流程：

1. 填写 4 件套（`profiles/qingshe/skills/qingshe-self-check/templates/` 下的 baseline/intent/candidate/harness）。
2. 跑 `python3 profiles/qingshe/skills/qingshe-self-check/scripts/qingshe_self_critique.py --work-dir <task_dir>`。
3. 输出 verdict（PASS / PASS_WITH_NOTE / FAIL）附在回传中。
4. 若 verdict=FAIL，必须回派 qingshe 重做一次（最多重试 1 次）；再次 FAIL 则升级青龙/朱雀。
5. self-check 不替代 review_gate，两者独立运行。

### qinglong

qinglong profile 任务回传 DONE 前必须跑 self-critique。复用 qingshe 脚本，无独立 4 件套拷贝（参考 qingshe 模板填写）。具体流程：

1. 在任务工作目录下创建 `baseline.md`、`intent.md`、`candidate.md`、`harness.md`（参考 `profiles/qingshe/skills/qingshe-self-check/templates/` 下的模板格式）。
2. 跑 `python3 profiles/qingshe/skills/qingshe-self-check/scripts/qingshe_self_critique.py --work-dir <task_dir> --output <task_dir>/self_critique_verdict.json`。
3. 输出 verdict（PASS / PASS_WITH_NOTE / FAIL）附在 DONE 回传中。
4. 若 verdict=FAIL，回派 qinglong 重做一次（最多重试 1 次）；再次 FAIL 则升级朱雀出方案。
5. self-check 不替代 review_gate，两者独立运行。

### baihu

baihu profile 任务回传 DONE 前必须跑 self-critique。复用 qingshe 脚本，无独立 4 件套拷贝。具体流程：

1. 在任务工作目录下创建 `baseline.md`、`intent.md`、`candidate.md`、`harness.md`（参考 `profiles/qingshe/skills/qingshe-self-check/templates/` 下的模板格式）。
2. 跑 `python3 profiles/qingshe/skills/qingshe-self-check/scripts/qingshe_self_critique.py --work-dir <task_dir> --output <task_dir>/self_critique_verdict.json`。
3. 输出 verdict（PASS / PASS_WITH_NOTE / FAIL）附在 DONE 回传中。
4. 若 verdict=FAIL，回派 baihu 重做一次（最多重试 1 次）；再次 FAIL 则升级朱雀出方案。
5. self-check 不替代 review_gate，两者独立运行。
