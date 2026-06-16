# agent_ops 接口契约

> 本表定义 `agent_ops` 编排时可调用的 canonical 入口。`agent_ops` 只依赖这些入口，不复制领域实现。

## 稳定接口表

| 能力 | canonical 入口 | 调用方式 | 所属 skill / 模块 | 备注 |
|------|----------------|----------|-------------------|------|
| Rainevo 召回 | `skills/rainevo/cli.py recall` | `python3 -m skills.rainevo.cli recall "<query>" --limit 5` | `rainevo` | Recall Gate L3 统一入口。 |
| 记忆写入 | `skills/rainevo/cli.py write` | `python3 -m skills.rainevo.cli write "<text>" --source-memory-id <id> [--dry-run]` | `rainevo` | 走 Rainevo fusion path。 |
| 收口结晶 | `skills/rainevo/cli.py crystallize` | `python3 -m skills.rainevo.cli crystallize --task <task> --verdict pass --conclusions "<a;b>" --domain infra` | `rainevo` | 卧龙收口结晶入口。 |
| Wiki 编译 | `skills/rainevo/cli.py wiki` | `python3 -m skills.rainevo.cli wiki compile --domain <ai|finance|reading|all> [--limit N] [--context-seed templates/dispatch-seed-rainevo.md]` | `rainevo` | raw → compiled。 |
| Wiki 门禁 | `skills/rainevo/cli.py quality` | `python3 -m skills.rainevo.cli quality gate --domain <domain> --threshold 5 --post-check --auto-heal --json` | `rainevo` | 串联 pending 计数、compile、check、heal、recheck。 |
| Wiki 一致性 | `skills/rainevo/cli.py quality` | `python3 -m skills.rainevo.cli quality check --domain <domain> --json` | `rainevo` | 检查 raw / compiled / state / frontmatter。 |
| Wiki 自动修复 | `skills/rainevo/cli.py heal wiki` | `python3 -m skills.rainevo.cli heal wiki --domain <domain> [--dry-run] [--from-report <report.json>]` | `rainevo` | 保守修复入口。 |
| cron 自愈 | `skills/rainevo/cli.py heal cron` | `python3 -m skills.rainevo.cli heal cron` | `rainevo` | 扫描 cron 失败并执行保守 retry / suspension 策略。 |
| 系统自愈 | `skills/rainevo/cli.py heal system` | `python3 -m skills.rainevo.cli heal system` | `rainevo` | 系统级自愈入口；使用前确认副作用与权限。 |
| 知识索引 | `skills/rainevo/cli.py index` | `python3 -m skills.rainevo.cli index --domain <domain> [--incremental] [--dry-run]` | `rainevo` | compiled → Rainevo memory。 |
| 进化审计 | `skills/rainevo/cli.py evolve audit` | `python3 -m skills.rainevo.cli evolve audit --domain <domain|all> --json` | `rainevo` | 输出 freshness / coverage / actions。 |
| 派工 seed | `skills/rainevo/cli.py evolve seed` | `python3 -m skills.rainevo.cli evolve seed --task <task> [--output <path>]` | `rainevo` | 召回 + 审计行动项的 bounded seed。 |
| Rainevo doctor | `skills/rainevo/cli.py doctor` | `python3 -m skills.rainevo.cli doctor` | `rainevo` | 聚合记忆、索引、队列、配置一致性健康状态。 |
| Agent 一致性 | `scripts/agents_consistency_check.py` | `python3 scripts/agents_consistency_check.py [--quiet] [--json]` | workspace scripts | 对齐 `AGENTS.md`、运行时 agent 配置、cron agentId。 |
| cron 健康 | `scripts/cron_health_report.py` | `python3 scripts/cron_health_report.py` | workspace scripts | 生成 cron 健康报告。 |
| Skill 追踪 | `skills/rainevo/scripts/memory_consolidation/skill_card_tracker.py` | `python3 skills/rainevo/scripts/memory_consolidation/skill_card_tracker.py <args>` | workspace scripts | Skill card 命中记录与统计入口。 |

## 旧路径替换规则

| 旧入口 | canonical 入口 |
|--------|----------------|
| 旧 Wiki 编译脚本 | `python3 -m skills.rainevo.cli wiki compile ...` |
| 旧 Wiki 门禁 / 一致性 / 模板 / 巡检脚本 | `python3 -m skills.rainevo.cli quality ...` |
| 旧 Wiki 自动修复 / cron 自愈 / 系统自愈脚本 | `python3 -m skills.rainevo.cli heal ...` |
| 旧知识索引脚本 | `python3 -m skills.rainevo.cli index ...` |
| 旧进化审计 / 派工 seed 脚本 | `python3 -m skills.rainevo.cli evolve ...` |
| 旧收口结晶脚本 | `python3 -m skills.rainevo.cli crystallize ...` |

## 编排原则

1. 先查本接口表，再生成命令或派工 brief。
2. 若 canonical 入口不存在，停止执行并记录为路径漂移；不要在 `agent_ops` 中补实现。
3. 涉及写入、修复、系统操作时优先 dry-run；敏感动作先确认。
4. 修复后必须重跑对应 check / gate / health report。
