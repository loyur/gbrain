---
name: external-technology-evaluation
description: Evaluate whether an external tool/framework/library is useful for the current system. Covers research dispatch, capability comparison, cost-benefit analysis, and extraction of adoptable ideas. Not for debugging (see systematic-debugging) or quick experiments (see spike).
triggers:
  - "研究 XXX 是否有用"
  - "评估 XXX"
  - "XXX 值得引入吗"
  - "外部工具评估"
  - "技术调研"
  - "新框架选型"
mutating: false
---

# External Technology Evaluation

Workflow for evaluating whether an external tool, framework, or library is worth adopting into the existing Hermes + finance infrastructure.

## Principles

1. **先结后决。** 不需要 LLM 亲自读完全部文档再翻来覆去。先快速建立认知（README/官网/Stars），再深挖关键差异点。
2. **对比现有能力，不空谈理论。** 每条 Pro/Con 必须对应到 Hermes/Finance 现有能力的实际对比。
3. **成本项逐一量化。** API Key 约束、学习成本、集成成本、维护成本——每条成本必须可验证。
4. **提取可迁移理念。** 即使决定不引入，也要问：这个工具的设计里有没有值得借鉴的局部理念？——见下文「理念提取」模板。

## Workflow

### Phase 1: 快速扫描（30min）
1. 读 README / 官网 / GitHub README → 一句话说清楚做什么
2. 看 Stars、融资额、团队规模 → 判断成熟度
3. 看安装方式 → 判断集成成本
4. 看核心差异点（与其他方案比，它解决了什么独特问题）
5. **出快速判据**：如果已经有明显不可接受项（如 API Key 独占、团队 1 人、Stars < 100），直接 pass，不进入 Phase 2

### Phase 2: 深度对比（2-4h）— 派朱雀执行
1. **功能重叠度分析**：逐一对比与 Hermes 现有能力的对应关系
   - delegate_task ↔ 编排
   - skills ↔ 声明式合约
   - cron ↔ Responsibility 调度
   - rules/*.md ↔ 路由声明
   - prompt caching ↔ 跳过不变输入
   - 工具按 `~/.hermes/skills/` 目录实际扫描
2. **成本评估**：学习/集成/API Key/维护/迁移 五项
3. **边际价值判断**：引入后，哪些事现在不能做 => 能做，或能大幅做得更好
4. **不成熟度风险**：Stars < 5k / 团队 < 5 人 / 融资 < $5M / 无生产案例 → 标记为 early adopter 风险
5. **理念提取**：即使不引入，有哪些局部设计值得借鉴？（见下文）

### Phase 3: 落地 — 按难度派工
朱雀输出方案后，按难度拆分落地：
- **L1 简单**（配置文件/文档/脚本类）→ 白虎直接执行
- **L2 中等**（改现有代码/脚本/业务逻辑）→ 青龙执行 + review gate + commit
- **L3-L4 复杂**（架构改动/多模块）→ 朱雀补方案 → 青龙执行

Split 原则：一个朱雀方案可能同时包含 L1 和 L2 的部分。分开派工，不混在一起。

### Phase 4: 结晶
1. 保存技能（本 skill）记录评估结论和方法
2. 设 todo/plan 跟踪后续扩展方向（P0-P5 分级）
3. 可设置 cron 定期 review（如每周五看运行数据再决策下一步）

## 理念提取模板

即使不引入外部工具，也问这三个问题：

| # | 问题 | 例子（OpenProse） |
|---|------|-------------------|
| 1 | 它的核心设计思想能否迁移到现有体系？ | 合约即接口（requires/ensures）→ skill frontmatter 标准化 |
| 2 | 它的某个局部机制能否用 100 行代码复现？ | 指纹跳过（输入不变就跳过）→ fingerprint.py |
| 3 | 是否值得 watch，等某个条件成熟再评估？ | Reactor 支持纯本地模型后再看 |

## Case Studies

### OpenProse (2026-06-29)
- **结论**：暂不引入（功能重叠 + API Key 约束 + 不成熟）
- **借鉴落地 A**：Skill frontmatter requires/ensures 接口契约（~3h 落地）
- **借鉴落地 B**：Cron wrapper 指纹 skip 跳过无变化 job（~5h 落地）
- **详情**：参见 `references/openprose-case-study.md`
- **后续**：P0-P5 在 `~/.hermes/plans/openprose-followup-plan.md`

## Recording

- skill 文件：本 skill（记录方法和已有案例）
- Plan 文件：`~/.hermes/plans/`（具体扩展路线）
- todo：当前 session 的待办项
