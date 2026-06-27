# Auto-Evolution Candidate Pool Workflow

> 2026-06-27 实战记录。当 朱雀 完成研究发现多个可优化/需修复项时，正确流程是注册到 auto-evolution candidate pool，由 skill 自行拣选执行，而非大象手动派工给各角色。

## 背景

主公指令："朱雀研究近一周有哪些可优化和需要修复的地方，出方案调用自动进化 skill 优化"

**错误做法**（本日初犯）：
1. 朱雀出方案
2. 大象逐项手动拆派给 青龙/白虎/玄武
3. 各角色逐一落地
4. auto-evolution 沦为可选项

**正确做法**（主公纠正后）：
1. 朱雀出方案
2. 大象将研究发现的候选写入 auto-evolution candidate pool
3. 大象触发 auto-evolution manual_single 从池中拣选目标
4. 自动进化 skill 自行执行、验证、commit、结晶
5. 大象仅做汇总和下一轮触发，不做中间派工

## 候选池格式

每个候选是一个结构化的 target 描述，包含以下字段：

```yaml
candidate:
  id: kebab-case-id          # 唯一标识
  mode: bugfix|optimization|verification
  priority: P0|P1|P2|P3
  risk_tier: low|medium-low|medium-high
  description: 一句话描述
  allowed_paths: [path1, path2]    # 允许改动的文件路径
  forbidden_paths: [path3, path4]  # 禁止改动的文件路径
  quick_validate: 描述或命令       # 第1轮评测——技能触发了吗？
  grader: 描述或命令              # 第2轮评测——输出符合规则吗？
  comparator: 描述或命令           # 第3轮评测——比基线更好吗？
  score: 数字                     # 优先级分数（用于排序）
```

## 池排名依据

| 优先级 | 分值 | 触发条件 |
|--------|------|----------|
| P0 enabled cron failure + no trace/commit | +100 | 阻断主链路 |
| P1 false-green gate | +80 | 假绿风险 |
| P1 evidence source unavailable | +60 | 数据源不可用 |
| P1 delivery-only failure | +30 | 投递失败但任务成功 |
| P2 disabled paused error | +10 | 噪声需要人工确认 |
| P2 代码质量 | +10 | 非阻断 |
| P3 清理 | +5 | 美观性 |

## 执行规则

1. 每次 manual_single 只落地 1 个 target（从池中选最高分）
2. 执行步骤：三轮评测（quick_validate → grader → comparator）
3. 任何一轮失败 → discard candidate + 写入 trace（fail_stage 记录）
4. 三轮通过 → fresh verification + review_gate → commit → trace + wiki
5. 即使 blocked 也写 minimal trace（failure_type 记录原因）
6. 连续 2 次同一 target BLOCKED → 大象升级为朱雀方案重审

## 与 dispatcher cron 的关系

- daily_cron（05:00 自动跑）：自己从 cron 失败/日志中选目标
- manual_single（主公/大象触发）：从 candidate pool 选目标
- 两者不冲突：manual_single 可与 daily_cron 同日运行（只需做 trace namespace preflight）

## 候选池生命周期

1. 朱雀研究 → 产出候选池
2. 大象 write_file 候选池 + 触发 manual_single
3. auto-evolution skill 从池中选最高分 target
4. 执行 → pass/discard → 从池中移除或标记
5. 每日 cron 只看到剩余候选
6. 池清空 → 结束本轮进化周期
