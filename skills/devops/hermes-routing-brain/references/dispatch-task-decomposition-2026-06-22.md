# 派工任务拆解 + Subagent Self-Report 核实（2026-06-22 反思）

> 场景：finance compiled 各行业 wiki 补强（朱雀 L4 方案 → 青龙 5-step 执行 → 600s timeout → 拆分重派 → 9.5min 完成 Step 1 + commit c61bbcc8）
> 作者：大象 / 日期：2026-06-22
> 用途：未来大象派工 L4 复杂任务时参考

## 核心教训

### 1. L4 复杂任务（≥4 step）必须拆小步

- 单次派工 5 个 step（脚本改造 + sweep + cron + commit + 飞书回报）= 600s timeout 高风险
- 青龙 600s 跑 37 API calls = 平均 16s/call，主要卡在脚本设计阶段反复 read/write
- **拆法**：每个 step 配套 review_gate + commit 收口，单 step ≤15min
  - Step 0: 修订方案文档（~5min）
  - Step 1: 写脚本 + 配置（~10-15min）
  - Step 2: 一次性跑数据（~20-30min，可再拆 2A dry-run + 2B 实跑）
  - Step 3: 挂 cron（~5min）
  - Step 4: 飞书回报

### 2. 派工后立即核实 subagent self-report

涉及 commit / 文件产物 / 配置正确性的回执，必须 verify：

- **commit SHA**：`git log --oneline -3` + `git show <sha> --stat` 双重确认
- **文件行数**：`wc -l` 跟回执对账
- **配置正确性**：python `yaml.safe_load` 解析 + 关键字段数对账（如 11 家券商白名单）
- **现有模块未动**：`git diff <sha>~1 <sha> --stat -- <其它模块路径>` 看是否 0 改动
- **盲信 self-report = governance violation**：commit 不真实 / 行数虚报 / 现有模块被改都可能发生

### 3. 方案文档 vs brief 不一致时 brief 为权威

- 朱雀 v2 方案 §3.1 列的 11 家券商（天风/中泰/东吴结尾）与主公 brief（广发/申万宏源/中信建投结尾）2 家差异
- 青龙按 brief 落地（正确），但 v2 方案文档未同步修订（governance drift）
- **执行优先级**：brief > 方案文档；brief 是主公裁决的最终载体
- **但**：方案文档必须事后同步修订，否则下次任务会按错的方案走

### 4. 派工 brief 必须显式标注 MEMORY 红线

本次 brief 显式标注：

- "派工后汇报 X 建议时，X 必须 = 实际执行角色"——避免青龙回报里贴"朱雀建议"
- "只 append 不覆盖"——主公 Q2 裁决后无人工 gate，必须代码级保护
- "不要写死硬代码（端口/路径走 env var 三层解析）"——MEMORY 红线
- "用 paragraph summary 不抓 PDF 全文"——主公 2026-06-22 决策

## 派工 Brief 模板改进（建议）

原 9 字段 brief：必读 / 任务 / 步骤 / 边界 / 期望产出 / 工具 / 时效

**新增字段**（针对 L4 长任务）：

- **任务步骤范围**（明确 Step 0/1/2/3/4/5，超出范围严禁）
- **commit 收口要求**（每 step 完成后立即 review_gate + commit，不堆 working tree）
- **MEMORY 红线专项标注**（从主公偏好/MEMORY 提取关键红线，brief 里重申）
- **核实清单**（subagent 回执时附：commit SHA / 文件路径 / 行数 / 关键配置数）

## 派工决策 check-list（新增）

**派工前大象自问**：

1. 任务是否 ≥4 step？→ 是：拆小步；→ 否：单派
2. 是否涉及外部 API 调用？→ 是：先 dry-run 验证脚本，再实跑
3. 是否涉及 commit？→ 是：brief 必含"每 step 配套 commit"
4. 是否有方案文档？→ 是：brief 必含"按 brief 优先，方案文档事后同步"
5. 是否 600s timeout 高风险？→ 是：拆到 ≤15min/step

**派工后大象核实**：

1. commit SHA 真实？`git show`
2. 文件行数与回执对账？`wc -l`
3. 配置正确性？`yaml.safe_load` + 关键字段数
4. 现有模块未动？`git diff` 限定路径
5. 飞书回报已发？（用 hermes cron 框架时，回执即最终响应，无需额外 send）

## 关联历史

- 2026-06-20 主公质问"为何不 commit"教训 → review_gate 收口必须
- 2026-06-21 主公明确"青龙直派 = 青龙自收口"→ 大象不复核
- 2026-06-22 finance industry wiki supplement 本次派工 → 拆任务 + 核实