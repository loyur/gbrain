# SkillOpt Benchmark Inventory（2026-06-21 创建）

12 个 skill 的 benchmark 文件已生成，均含 `# BOOTSTRAP_PENDING_REVIEW` sentinel，待 review + strengthen 后才可跑 optimizer。

## Round 1（核心验证）

| Skill | Benchmark 路径 | 任务数 |
|---|---|---|
| supremeformless-scoring | `~/.hermes/skills/SupremeFormless/scoring/skillopt-benchmark.jsonl` | 15 |
| hermes-routing-brain | `~/.hermes/skills/devops/hermes-routing-brain/skillopt-benchmark.jsonl` | 15 |
| query | `~/.hermes/skills/rainevo/gbrain/skills/query/skillopt-benchmark.jsonl` | 15 |

## Round 2（金融闭环）

| Skill | Benchmark 路径 | 任务数 |
|---|---|---|
| supremeformless-trading-day-summary | `~/.hermes/skills/SupremeFormless/supremeformless-trading-day-summary/skillopt-benchmark.jsonl` | 15 |
| stock_report | `~/.hermes/skills/SupremeFormless/analysis/stock_report/skillopt-benchmark.jsonl` | 15 |
| supremeformless-sentiment | `~/.hermes/skills/SupremeFormless/sentiment/skillopt-benchmark.jsonl` | 15 |
| supremeformless-portfolio | `~/.hermes/skills/SupremeFormless/portfolio/skillopt-benchmark.jsonl` | 15 |

## Round 3（开发/治理）

| Skill | Benchmark 路径 | 任务数 |
|---|---|---|
| systematic-debugging | `~/.hermes/skills/software-development/systematic-debugging/skillopt-benchmark.jsonl` | 15 |
| plan | `~/.hermes/skills/software-development/plan/skillopt-benchmark.jsonl` | 25 |
| hermes-review-gate | `~/.hermes/skills/software-development/hermes-review-gate/skillopt-benchmark.jsonl` | 15 |
| trade_audit | `~/.hermes/skills/SupremeFormless/analysis/trade_audit/skillopt-benchmark.jsonl` | 15 |
| technical_forecast | `~/.hermes/skills/SupremeFormless/analysis/technical_forecast/skillopt-benchmark.jsonl` | 15 |

## 额外文件（可选清理）

| 文件 | 说明 |
|---|---|
| `~/.hermes/skills/SupremeFormless/skillopt-benchmark.jsonl` | 根级 SupremeFormless 的 benchmark（与 scoring 模块级重复，建议删除） |
| `~/.hermes/skills/rainevo/gbrain/skills/` 下的 symlink | R3 代理创建，指向各 skill 原始路径。不影响功能，可保留。 |

## 优化命令备忘

对每个 skill 跑优化前：
1. review + strengthen 评判规则
2. 删除 `# BOOTSTRAP_PENDING_REVIEW`
3. 确认 provider 兼容（优先 Anthropic）
4. 跑：`gbrain skillopt <name> --skills-dir <dir> --bootstrap-reviewed --split 1:1:1 --optimizer-model deepseek:deepseek-chat [--dry-run]`

## 实际运行记录

### 2026-06-21: supremeformless-scoring — errored（$0 成本）

触发方式：`gbrain skillopt supremeformless-scoring --benchmark <path> --epochs 4 --batch-size 8 --bootstrap-reviewed --split 1:1:1 --max-cost-usd 5.00`

前置步骤：
- ✅ 创建符号链接 `~/.hermes/skills/rainevo/gbrain/skills/supremeformless-scoring/` → `~/.hermes/skills/SupremeFormless/scoring/`
- ✅ 删除 `# BOOTSTRAP_PENDING_REVIEW` sentinel
- ✅ 清理 benchmark 至 15 tasks
- ✅ split `1:1:1` 满足 D_sel ≥ 5

现象：
- 7 次尝试，均在 <10ms 内完成，$0 成本
- `last_completed_epoch: 0, last_completed_step: 0`
- `outcome: errored`（exit code 2）
- dry-run 正常输出成本预估（~$3.42 / ~$0.81）

结论：target model 为 `openai/gpt-4o-mini`，gbrain toolLoop 无法用 OpenAI provider 初始化 agent 会话。应在 Anthropic 模型下重试。
4. 跑：`gbrain skillopt <name> --skills-dir <dir> --bootstrap-reviewed --split 1:1:1 --optimizer-model deepseek:deepseek-chat [--dry-run]`
   - 如果是 gbrain 自带 skill（如 `query`），省略 `--skills-dir` — gbrain 自动定位
   - 但 model tier 仍需手动配置

**Model tier 配置备忘**（如果尚未设置）：
```bash
gbrain config set models.tier.openai/gpt-4o     # optimizer
gbrain config set models.tier.subagent openai/gpt-4o-mini  # target
gbrain config set models.tier.reasoning openai/o3-mini     # judge
```
