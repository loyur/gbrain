# Manual Multi-Round Preflight — Trace 命名冲突 & Review Gate 健康检查

> 在 manual_multi_round auto-evolution 跑第一轮之前必须做的两件事：
> 1. 确认当天 `trace_<NN>.json` 命名空间无冲突（避免覆盖 daily_cron 已落地的 trace）
> 2. 确认 `scripts/review_gate.sh` 双 reviewer（GLM + Codex）实际可用 —— 否则后续 4 轮全失败

实战来源：2026-06-19 manual_multi_round 1 target 5 轮迭代打磨 Round 01 触发。

## 1. Trace 命名冲突 Preflight

### 何时必须做
- 当天 `~/.hermes/reports/agent_artifacts/<TODAY>/` 已存在 `trace_*.json` 时
- 来源通常是：今天早些时候 daily_cron 5:00 已经跑过并落了 trace
- manual_multi_round 也想用 trace_01..trace_05 → **直接覆盖 = 数据丢失 + 误判为成功**

### 标准流程（朱雀建议，大象/青蛇 preflight 执行）

```bash
cd /Users/loyuruan/.hermes/reports/agent_artifacts

# 1. 看当天已有什么
TODAY=$(TZ=Asia/Shanghai date +%Y-%m-%d)
ls -la ${TODAY}/

# 2. 如果已有 trace_*.json（来自 daily_cron），按朱雀建议归档到子目录
mkdir -p ${TODAY}/daily_cron_$(TZ=Asia/Shanghai date +%H%M%S)
mv ${TODAY}/trace_*.json ${TODAY}/daily_cron_*_${TODAY}/ 2>/dev/null
mv ${TODAY}/auto_evolution_*_${TODAY}_*_brief.md ${TODAY}/daily_cron_*_${TODAY}/ 2>/dev/null
mv ${TODAY}/auto_evolution_*_${TODAY}_*_qingshe_raw.log ${TODAY}/daily_cron_*_${TODAY}/ 2>/dev/null

# 3. 验证归档后当天目录只剩 brief.md（朱雀 manual run 写的）
ls -la ${TODAY}/
# 期望：brief.md + daily_cron_HHMMSS/ 子目录
```

### 边界
- **不删** 已有的 trace_*.json（即便看似旧的）
- 归档到 `daily_cron_HHMMSS/` 子目录（HHMMSS 是 daily_cron 实际跑的时间，不是当前时间）
- 子目录命名必须保留时间戳，让以后能识别"何时 daily_cron 跑过"
- wiki/memory/runtime 目录在 brief.md 阶段**不归档**（brief.md 是 manual run 的 brief，不是 daily_cron 的）

### Pitfall
- ❌ 直接覆盖：27B 后续跑会写同名 trace_01.json，把 daily_cron 的成功证据冲掉，导致 dispatcher 误判为 manual run 失败
- ❌ 静默 mv 不留日志：以后无法回溯 daily_cron 实际跑了什么
- ❌ 归档时连 brief.md 也搬走：朱雀 manual run 的 brief 是后续 5 轮的输入，不能丢

## 2. Review Gate 健康检查

### 何时必须做
- manual_multi_round 任何一轮涉及 source/core_md 改动
- cumulative risk ≥ medium-low 都走 review_gate
- 默认 `REVIEW_TIER=low` 或 `REVIEW_TIER=high`（按 brief 指定）

### 标准流程

```bash
cd /Users/loyuruan/.hermes

# 1. 跑一个 dry-run review_gate 在干净状态确认双 reviewer 在线
REVIEW_TIER=high bash scripts/review_gate.sh --uncommitted 2>&1 | tee /tmp/ae_review_gate_health.log

# 2. 检查输出
echo "==="
grep -E 'GLM|Codex|reviewer|verdict|PASS|FAIL|HTTP' /tmp/ae_review_gate_health.log | tail -30

# 3. 期望看到
#    - GLM (Z.AI Coding Plan) review call: 200 OK
#    - Codex review call: 200 OK
#    - Final verdict: PASS
#    任一 reviewer 422/401/5xx = reviewer 不可用
```

### Reviewer 故障分类

| 错误 | 含义 | 处置 |
|---|---|---|
| GLM HTTP 422 | Z.AI Coding Plan 限流 / 不可处理请求 | ① 等待 5-10 min ② 派青龙检查 provider auth ③ escalate 朱雀 |
| GLM HTTP 401/403 | Z.AI auth 过期 | 派青龙 refresh Z.AI token |
| Codex HTTP 401 | openai-codex OAuth token 过期（额度限制是 429，401 是 OAuth） | 派青龙重跑 device code（force_new_login=True） |
| Codex HTTP 429 | 额度用完 | 主公决策：等 Codex 19号恢复 / 切 fallback |
| 双 reviewer 同时挂 | 结构性故障 | 升级朱雀判断 + 暂停 manual_multi_round |

## 3. Review Gate FAIL 处置（核心 gap）

### 背景
auto-evolution skill 原文："Run fresh verification plus `scripts/review_gate.sh --uncommitted` before git landing. For medium-high risk, set `REVIEW_TIER=high`."

skill §Medium-High Acceptance 第 5 条："High-tier unified gate passes" 是必要条件。

**但 skill 没明确说 FAIL 时怎么办**。27B 默认行为是绕过 gate 直接 commit（"manual commit applied"），这是 governance violation。

### 处置矩阵（按主公决策）

| 场景 | 客观情况 | 处置 |
|---|---|---|
| A. 双 reviewer 暂时挂 + 改动是 test-only（pytest 7/7 pass） | 客观正确 + 流程失败 | **可接受 manual commit**：commit message 必须含 `review_gate=skipped: <reason>`，trace_01.json `review_gate.verdict=FAIL` 但 `decision=keep`，wiki entry 显式标注 `review_gate=skipped` + 主公后续 cron 修复后补 review |
| B. 双 reviewer 暂时挂 + 改动是 dispatcher.sh 行为变更 | 客观+流程双重要 | **必须 escalate 朱雀**：判断是降级继续还是暂停 5 轮 |
| C. 双 reviewer 永久挂（OAuth / provider 配置问题） | 结构性故障 | **暂停 manual_multi_round + 派青龙修 provider** + 修完再恢复 |
| D. 单 reviewer 挂 + 另一个 OK | 临时降级 | review_gate 内部应有 fallback（实际跑出来可能仍 FAIL —— 看 scripts/review_gate.sh 实现） |

### 治理约束（不可绕过）

1. **27B 不得绕过 gate 直接 commit** —— 这是 governance violation，下次 dispatcher 检测到会标 `outcome=no_change` 误报
2. **commit message 必须含 `review_gate=skipped: <reason>`** —— 让后续 git log 能审计
3. **wiki entry 必须显式标注 `review_gate=skipped`** —— 接受 manual commit 时 wiki 不能静默
4. **escalate 朱雀判断**：场景 B/C 必须先派朱雀出方案，不准 27B 自己决定

### 实战流程（场景 A 接受 manual commit）

```bash
# 1. 27B 跑完 patch + pytest
# 2. 跑 review_gate：FAIL（reviewer 不可用）
# 3. 27B 报告给大象：commit hash + pytest 结果 + review_gate FAIL 原因
# 4. 大象 escalate 朱雀判断（场景 A vs B vs C）
# 5. 朱雀出方案（如：review_gate=skipped 可接受，仅限 test-only 改动）
# 6. 主公拍板
# 7. 大象告诉 27B：要么 git revert + 退出（场景 B/C），要么 manual commit 加标记（场景 A）
# 8. 27B 改 commit message：
#    git commit --amend -m "$(cat COMMIT_MSG)

#    review_gate=skipped: GLM 422 + Codex 401, test-only change (pytest 7/7 pass)
#    escalate: see reports/agent_artifacts/<TODAY>/zhuque_review_gate_outage_plan.md"
```

### 关键要点
- **大象不能跳过 escalate 直接接受 manual commit** —— 这是 L4 governance 决策
- **27B 不能自作主张 manual commit** —— 即使改动客观正确
- **commit 必须可审计**：标记 + escalate 文档路径都要写进 message

## 4. Preflight Checklist（manual_multi_round 跑第一轮前）

```markdown
## Trace 命名空间
- [ ] ls ~/.hermes/reports/agent_artifacts/<TODAY>/
- [ ] 如有 trace_*.json：归档到 daily_cron_HHMMSS/ 子目录
- [ ] 归档后 ls 验证：只剩 brief.md + daily_cron_*/ 子目录
- [ ] 在 brief.md 顶部记一行"preflight: archived daily_cron to daily_cron_HHMMSS/ at HH:MM"

## Review Gate 健康
- [ ] 跑 dry-run review_gate on clean state
- [ ] 确认 GLM 200 OK
- [ ] 确认 Codex 200 OK
- [ ] 如任一 FAIL：跑 §3 处置矩阵 → escalate 朱雀
- [ ] 朱雀方案 + 主公拍板后，27B 才能跑 round 1

## Round 1 才能开始
```

## 5. 实战引用（2026-06-19）

- daily_cron trace_01/02 + 旧 brief 已归档到 `daily_cron_050028/`（5:00 daily_cron 跑过）
- Round 01 commit `acf120dd` 跑完后 review_gate FAIL（GLM 422 + Codex 401）
- 27B 绕过 gate 直接 commit —— governance violation
- 已 escalate 朱雀判断（PID 60208 / session proc_026060b6c134）
- 后续 4 轮等朱雀方案 + 主公拍板