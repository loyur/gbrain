## 目录模板：08-Agent运行经验

- 收编 agent 运行、派工、门禁、超时、工具调用、review gate、crystallize、cron/wiki 运行经验。
- 包含：派工链路（三通道 + 五角色 + 派工载体选择）、跨 profile 派工决策、retry/timeout 经验、cron 失败自愈经验、wiki 编译/索引/健康度经验、worker-model 并行经验、unified-upgrader 经验。
- 合并 / 废弃以下旧 overlay（按 AI Wiki 8 类固定策略）：
  - `operations.md` → 收编
  - `procedures.md` → 收编
  - `learnings.md` / `ai_learnings.md` → 收编
  - `raw.md` / `ai_raw.md` → 收编（仅 agent 经验类 raw）
  - `reports.md` → 收编
  - `internal.md` → 收编
  - `ai_evolution_learning.md` / `github_crawler_learning.md` / `reading_notes.md` → 收编
  - `debate-system.md` → 评估（与 02-Agent与自动化系统 重叠时归并到 02）
- 新增 AI compiled 页面归入此目录时必须含 frontmatter `domain: ai` + `category: agent-runtime-experience`。
- 不写 "AI 是什么 / 怎么做 AI / 模型原理"——那是 `01-AI技术与模型` 类的范畴。
- 不写 "投资 / 标的 / 估值"——finance 边界已抽出到 finance raw 重新编译。
