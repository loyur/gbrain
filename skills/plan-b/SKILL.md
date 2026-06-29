---
name: plan-b
description: 日常优化工作链——先跑数据再推进，达标自动执行下一阶段。需要优化效率/成本/质量时，先设 Pilot 跑 5 天，周五分析达标即自动派工，无需主公决策。
triggers:
  - "逐步优化"
  - "先跑数据再决定"
  - "plan b"
  - "plan-b"
  - "周五分析"
  - "测量分析决策"
  - "先试点看看效果"
  - "优化替换"
  - "渐进式推行"
  - "planB"
mutating: true
---

# plan-b — 日常优化工作链（自动执行）

> 任何优化都先跑数据验证，达标即自动推进，无需主公决策。
> 仅数据不足或否定假设时才上报。

## 自动决策规则

```
周五分析后:
  ✅ 达标 → 自动派青龙/白虎执行下一阶段（无需主公确认）
  ⏳ 数据不足 → 微信报告"数据不足，建议继续积累"
  ❌ 否定假设 → 微信报告"方案无效，建议归档"，附经验沉淀
```

## 工作流

```
周一  →  设 Pilot 测量（最小范围，no_agent 脚本）
周二~四 →  自然积累运行数据
周五 09:00 →  agent cron 自动执行:
             1. 运行分析脚本采集数据
             2. 按预设阈值判断
             3. 达标 → delegate_task 派青龙执行下一阶段
             4. 不达标/否定 → 微信报告说明原因
```

## 模板

### 第 1 步：定义测量

```yaml
优化对象: "如：cron 指纹跳过"
Pilot 范围: "10 个 job"
核心指标: "跳过率 >20% → 推扩大覆盖"
决策日: "周五"
自动执行: true
Plan 路径: "plans/xxx-followup-plan.md"
```

### 第 2 步：设 Pilot + 分析 cron

```bash
# 创建分析脚本
# 创建 agent-driven cron job，带 plan-b skill
cronjob action=create \
  name="项目名-weekly-review" \
  schedule="0 9 * * 5" \
  prompt="# 按 plan-b 技能执行每周分析并自动决策\n...\n## 决策规则\n..." \
  skills=["plan-b"] \
  toolsets=["terminal","file","delegation"]
```

### 第 3 步：自动执行

| 数据 | 行为 |
|------|------|
| ✅ 达标 | delegate_task 派青龙执行，附带 Brief |
| ⏳ 数据不足 | 微信报告状态，继续积累 |
| ❌ 否定假设 | 微信报告，归档方案 |

## 本次实例

| 项目 | 详情 |
|------|------|
| **优化** | Cron 指纹跳过 |
| **Pilot** | 10 个高频 cron job（crawl + postcrawl） |
| **决策阈值** | 跳过率 >20% → 自动派青龙执行 P0（扩大全量 31+ job） |
| **分析 cron** | `openprose-fingerprint-weekly-review`（job e212d3454e11） |
| **调度** | 每周五 09:00 |
| **Plan** | `~/.hermes/plans/openprose-followup-plan.md` |
| **扩展链** | P0 扩大全量 → P1 粒度升级 → P2 监控看板 |

## 设计原则

1. **最小 Pilot**：每次只改 10 个，验证有效才全量。
2. **数据驱动**：不做主观判断，只看跳过率/节省量等指标。
3. **自动推进**：达标即执行，不等待确认。
4. **低风险**：Pilot 范围小，即使出问题影响有限。
5. **逐步替换**：每次优化是下个优化的基础——P0 才有 P1。
