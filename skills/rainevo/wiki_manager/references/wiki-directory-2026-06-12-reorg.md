# Wiki 目录重组：2026-06-12

## 变更摘要

### 1. 系统运维：finance → AI
- **源**: `finance/compiled/系统运维/`
- **目标**: `ai/compiled/系统运维/`
- **文件**: 16 个运维/技术文档从 finance 移到 AI 域
- **Prompt**: `prompts/finance/系统运维.md` 删除 → `prompts/ai/系统运维.md` 新建
- **原因**: 系统运维内容属于 AI 域（技术基础设施），不属于金融域

### 2. QMT实盘：删除并重归类

**→ ai/compiled/系统运维/**（自动化运维/风控类）:
- qmt-automation-loop.md, qmt-sidecar.md, qmt-xtquant-autopilot.md
- qmt-xtquant-direct-connection.md, QMT边车.md
- qmttrailingstop循环监控.md, 风控.md, 风控-qmttrailingstop循环监控.md
- 风控-止盈止损条件单.md, 止盈止损条件单.md
- wiki-dayinxisheng-2026-04-23.md, zhangjuzheng-role-session-archive-20260520.md
- README.md (QMT实盘索引)

**→ finance/compiled/交易规则/**（交易策略/规则类）:
- 交易策略.md, 午盘交易.md, 盘前交易.md, 盘后交易.md
- qmt实盘交易.md, qmt-实盘完整指南.md
- 实盘股票池基础设施.md, 实盘股票池基础设施建成.md
- F02-QMT实盘经验集.md, knowledge-f02-qmt实盘经验集.md

### 3. 行业基本面研究：删除并重归类

**→ ai/compiled/（AI 域行业研究）:**
| 目标目录 | 文件 |
|----------|------|
| AI产业 | AI产业-投资分析.md, AI产业.md, AI产业投资分析.md, note-突发-rubin-cpx.md |
| AI端侧 | AI端侧-行业分析.md |
| AI算力 | AI算力-行业分析.md |
| 机器人 | 机器人-行业分析.md |
| 通信 | 通信-行业分析.md, 通信.md, mpo-fiber-connector-guide.md |

**→ finance/compiled/（金融域行业研究）:**
| 目标目录 | 文件 |
|----------|------|
| 新能源 | 储能/光伏/复合集流体/钠电池/锂电行业分析 + 新能源.md(覆盖) |
| 消费医药 | 医药/消费研报 + 医药/消费/食品饮料行业分析 |
| 周期行业 | 化工/有色黄金/船舶行业分析 + 周期研报 + 周期.md(覆盖) |
| 金融地产 | 金融/地产研报 + 地产/金融/证券行业分析 |
| 高端制造 | 半导体研报+分析×2 + 汽车研报+分析 + 商业航天/太空光伏 |
| 宏观研究 | 券商研报(汇总) + 互联网/科技研报 |
