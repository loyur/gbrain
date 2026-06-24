# 朱雀策略研究 Brief 模板

> 向朱雀（zhuque profile）派发**策略/评分/回望闭环优化研究**任务时使用。与 `templates/zhuque_research_brief.md`（SIGKILL/cron 根因复盘）互补。
>
> 派工命令（固定，写入 temp file + `cat` 读取，避免 bash heredoc 解析错误）：
>
> ```bash
> cat > /tmp/zhuque_<scope>_brief.md << 'BRIEF_EOF'
> # ... brief content ...
> BRIEF_EOF
> hermes --profile zhuque chat -q "$(cat /tmp/zhuque_<scope>_brief.md)" -Q --max-turns 30
> ```
>
> 配合 `terminal(background=true) + notify_on_complete=true` 运行。
> 朱雀 config 已 `disabled_toolsets: [code_execution, delegation, cronjob, messaging, computer_use]`——只 research + 写文件，**不执行、不 commit、不外发**。

---

## Brief 骨架

```markdown
# 朱雀策略研究 Brief — <scope> <topic>（YYYY-MM-DD）

## 1. 问题背景

<cron 结果 / 数据报告 / 异常现象，包含关键数据表格。不用展开全部历史，但要给出足够的量化证据让朱雀可以独立推理。>

### 关键数据点

| 维度 | 数值 | 附注 |
|------|------|------|
| <指标1> | <数值> | <变化/对比> |
| <指标2> | <数值> | <变化/对比> |

## 2. 当前系统状态

<现有基础设施、DB schema、配置文件路径、cron 任务列表。朱雀需要知道读什么文件、看什么表。>

### 核心文件索引

| 文件 | 职责 |
|------|------|
| `<绝对路径1>` | <一句话> |
| `<绝对路径2>` | <一句话> |

### 相关 cron

| 名称 | 时机 | 职责 |
|------|------|------|
| <cron名> | <schedule> | <职责> |

### 相关 DB schema

<表名 / View / 关键字段，给朱雀足够线索可以 psql 查询>

## 3. 研究目标

### 3.1 根因诊断
- <问题1：为什么 X 现象发生>
- <问题2：为什么 Y 从 A 退步到 B>
- <问题3：架构/权重/数据层面的根因>

### 3.2 优化方案
- <需要朱雀推演的具体方向>
- <权重调整、维度拆分、新增/废弃模块等>

### 3.3 回望闭环评估（如涉及）
- 现有回望设施是否真正构成闭环
- 哪段断裂 / 缺失
- 需要什么才能让策略自动从回望中学习

## 4. 约束与边界

- **朱雀输出为研究报告 + 方案，不修改任何代码/配置**（无执行权限）
- 不运行 DDL 或修改 DB schema
- 不引入新外部依赖
- 后续由大象按 routing.md 派青龙/玄武落地

## 5. 需要查阅的资料清单

- `<绝对路径>`（用途说明）
- `<绝对路径>`（用途说明）
- 对应 skill 名称（`skill_view` 加载）

## 6. 输出格式

研究报告写到 `/tmp/zhuque_<scope>_report.md`，包含：

1. **根因分析**（附证据链）
2. **回望闭环状态评估**（如适用）
3. **优化方案**（2-3 个，含风险/工作量/预期收益）
4. **推荐方案**与**不推荐方案**
5. **实施路径**（逐步骤，含执行角色建议）

## 7. 失败信号

- 10min 未出根因 → 写 INCONCLUSIVE + 列出已有证据
- 数据不足无法下结论 → 说明缺什么数据、如何补采
```

---

## 填写示例：评分效果验证优化

```markdown
# 朱雀策略研究 Brief — scoring 评分系统优化（2026-06-24）

## 1. 问题背景

评分效果验证-闭环 cron 2026-06-24 结果：

| 窗口 | total | tech | fund | data |
|------|-------|------|------|------|
| 1日 | +0.074 | +0.121 | +0.097 | -0.065 |
| 2日 | +0.055 | +0.090 | +0.037 | -0.039 |
| 4日 | +0.072 | +0.151 | +0.035 | -0.076 |

基准对比：1日 total 从 -0.004 → +0.074（改善）但 4日 从 0.355 → 0.072（大幅退步）。data 维度全线负相关（权重 0.35，最高）。

## 2. 当前系统状态

### 权重配置
tech=0.20, fund=0.25, data=0.35, factor=0.20
公式：base_score = normalize(tech*0.20 + fund*0.25 + data*0.35 [+ factor*0.20])

### 核心文件
- scoring/three_dimension/parallel_score.py — 三维评分引擎
- scoring/backtest_feedback.py — IC 验证 + 分档胜率
- core/hindsight.py — HindsightStore（hindsight schema 9 表）
- analysis/hindsight/ — outcome_tracker / gap_analyzer / strategy_evaluator
- scripts/hindsight_cron.py — 回望日报
- scripts/hindsight_s73_cron.py — S7→S3 闭环

### 相关 cron
- 评分效果验证-闭环（交易日 21:30）
- 回望-S7到S3自动闭环
- 回望-三策略自动监控

### DB
- hindsight 表：claim/evidence/artifact/score/decision/validation/trade_link/task/migration_map
- v_hindsight_latest_score, v_hindsight_trade_gate 等 view

## 3. 研究目标

### 3.1 根因诊断
- data 维度为什么全线负相关
- 4日 total_corr 为什么从 0.355 跌到 0.072
- 评分是否只对短期有效、对中期无效或反指

### 3.2 优化方案
- 权重重新分配
- data 子项拆分（估值流动性 vs 财务质量）
- 短/中评分分离可能性
- factor 维度空间

### 3.3 回望闭环
- 现有闭环是否真正构成闭环
- 验证结果→反馈→调参→再验证链路有断裂吗
- data 负相关是否已自动进入调整流程

## 4. 约束
- 只出方案不落地
- 不修改代码/配置/DB schema
```

---

## 派工前自检

- [ ] brief 已 write_file 到 `/tmp/zhuque_<scope>_brief.md`
- [ ] 启动命令用文件 + `cat`（**不用** heredoc 嵌 `$(...)`，防 bash parse error）
- [ ] 含 -Q（quiet 模式）和 --max-turns 30（过长的研究跑不完）
- [ ] `terminal(background=true) + notify_on_complete=true`
- [ ] 关键数据已附表格，朱雀可独立推理
- [ ] 文件索引已写绝对路径，朱雀可 read_file/psql 查询
- [ ] 方案输出路径已指定（`/tmp/`）
- [ ] 约束 / 边界已写明（不执行、不改代码等）
