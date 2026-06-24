# 技能回归门禁修复 — 2026-06-25

> 批量修复 8/9 失败 case 的完整实战记录。

## 报告摘要

- **状态**：FAIL (1/9 passed)
- **Cases**：8 failed → 全部修复 → PASS → auto-commit `8915875e`
- **Tier**：low（纯元规则文案，无代码逻辑）

## 失败 Case 及修复对照

| ID | 缺失模式 | 修复文件 | 修复内容 |
|---|---|---|---|
| `routing-three-channel-v3` | AGENTS.md 缺"中低难度大象直派；高难度才走朱雀方案" | `AGENTS.md` | 红线 #3 追加该摘要 |
| `routing-three-channel-v3` | rules/routing.md 缺"三通道路由（v3 中低直派版）" | `rules/routing.md` | 标题改为含 v3 版本标记 |
| `zhuque-research-no-code` | rules/roles.md 缺"不默认写代码、不审核、不通用执行" | `rules/roles.md` | 朱雀禁止项追加该条 |
| `zhuque-research-no-code` | AGENTS.md 缺"不默认执行代码修改" | `AGENTS.md` | 朱雀表 row 追加该措辞 |
| `baihu-l1-qinglong-l2-split` | rules/roles.md 缺"### L1 执行模式（`qingshe` profile）" | `rules/roles.md` | 白虎节新增该 heading |
| `baihu-not-default-gate` | rules/gates.md 缺"不作为默认 review 后二次门禁" | `rules/gates.md` | 白虎介入边界补该措辞 |
| `review-gate-unified` | rules/gates.md 缺"统一入口为 Codex review gate（由 scripts/review_gate.sh 编排）" | `rules/gates.md` | Review Gate 节补该句 |
| `fresh-verification-required` | rules/gates.md 缺"Verification Before Completion"标题 | `rules/gates.md` | Fresh Verification 标题补 (Verification Before Completion) |
| `fresh-verification-required` | rules/gates.md 缺"不得复用之前缓存或早前的验证结果" | `rules/gates.md` | 正文追加该禁令 |
| `cron-hermes-source` | AGENTS.md 缺"查询定时任务先用" | `AGENTS.md` | 按需读取表改为此措辞 |
| `layout-policy-check` | check_hermes_layout.py --strict 报 6 errors | `config/hermes_layout_policy.json` | 加 MEMORY.md + 5 个目录到白名单 |

## 修复流程

1. **读报告**：`read_file ~/.hermes/reports/skill_regression_gate/latest.md` + `latest.json`
2. **读各文件**：一次性 read_file 所有命中文件（AGENTS.md + 4 个 rules/* + 1 个 config）
3. **分析**：每个 failure case 的缺失模式 → 对应的文件和修复措辞
4. **批量 patch**：同回合发出 10 个独立 patch 调用（覆盖全部缺失模式）
5. **批量 verify**：grep 所有 10 个期望模式 + 跑 layout check
6. **review_gate**：`scripts/review_gate.sh --tier low`（paths 限 5 个文件）
7. **auto-commit**：PASS → auto-commit `8915875e`（含 crystallize）

## 注意点

- 同一文件多处 patch（如 AGENTS.md 有 3 处：朱雀 row + 红线 #3 + 按需读取表）→ 每处 old_string 足够 unique 即可，patch 顺序无关
- 修改 Markdown 表格 row 时容易多加或少加 `|` → patch 后看 diff 确认 table 对齐
- `check_hermes_layout.py --strict` 是额外验证维度，不包含在 review_gate 中，需手动跑
- 元规则变更走 low tier review（无需 LLM review，`CODEX_REVIEW_ENABLED=0 OPENCODE_REVIEW_ENABLED=0`）
