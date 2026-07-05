---
title: "Wiki - dayinxisheng (大音希声) - 2026-04-23"
type: "compiled"
domain: "ai"
category: "Agent运行经验"
sources:
  - "skills/dayinxisheng/SKILL.md"
  - "skills/dayinxisheng/references/trade_ops.md"
  - "skills/dayinxisheng/references/accounting_rules.md"
  - "skills/dayinxisheng/scripts/record_trade.py"
provenance: {"compiled_at": "2026-06-30T05:33:39+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: HTTP 429: {\"error\"\
          : \"HTTP 429\", \"detail\": \"{\\\"type\\\":\\\"error\\\",\\\"error\\\"\
          :{\\\"type\\\":\\\"rate_limit_error\\\",\\\"code\\\":\\\"1302\\\",\\\"message\\\
          \":\\\"[1302][您的账户已达到速率限制，请您控制请求频率][20260630133330d2659ba905064a1b]\\\"\
          },\\\"request_id\\\":\\\"20260630133330d2659ba905064a1b\\\"}\"}", "latency_ms": 
          912.3, "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "",
        "latency_ms": 9703.93, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/ai-trends-info/wiki-dayinxisheng-2026-04-23.md",
  "workflow": "wiki_manager.compile_batch"}
created: "2026-04-23"
updated: "2026-06-30"
status: "archive"
confidence: high
generated_by: "baiqi"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# dayinxisheng (大音希声)

## 摘要

`dayinxisheng` 是持仓分析、风险监控与交易执行层的核心系统，依赖 `dxwx` 数据源，通过 `record_trade.py` 唯一账务入口、`Carry` 状态机处理日内回补、`QMT` 实盘闭环执行止盈止损，实现交易流程的完整闭环。系统严格区分持仓股票池（手动操作）与实盘股票池（AI 全自动）两套隔离体系，并遵循多层次风控规则。

## 关键信息

### 系统定位与架构

- **定位**：持仓分析、风险监控与交易执行层，负责“怎么拿住、何时卖出、如何执行”
- **依赖系统**：`dxwx` 提供实时行情数据
- **核心脚本**：`scripts/record_trade.py` 是唯一权威账务入口

### 两套股票体系（严禁混淆）

- **持仓股票池 (Portfolio)**：`public` schema，主公手动操作，我方辅助分析
- **实盘股票池 (Live/QMT)**：`dayinxisheng` schema，AI 全自动执行，QMT 数据全量同步
- 两套体系完全隔离，禁止跨体系数据污染

### 风控参数体系（10万账户铁律）

- **单笔止损**：成本价 -7%（优先认错）
- **追踪止盈**：浮盈 +10% 激活，回撤峰值 -6% 全量卖出
- **账户红线**：最大回撤 -8% 停手保护
- **集中度规则**：单股上限 20%，最大仓位 80%，最低现金 20%

### QMT 全自动闭环流程

| 时间点 | 执行内容 |
|--------|----------|
| 09:15 | 预览次日买卖指令 |
| 11:31 / 15:01 | 同步 QMT 持仓与资金 |
| 12:30 | midday_plan.py 午盘总结与参数 SCP 上传 |
| 21:12 | daily_review.py 复盘、计算止盈止损参数 |
| 每分钟 | Windows 端 stop_monitor.py 执行监控卖出 |

### 核心模块清单

| 模块 | 功能 | 禁止事项 |
|------|------|----------|
| record_trade | 买卖流水、成本摊薄与 Carry 处理 | 禁止 Raw SQL 修改账务表 |
| QMT 实盘闭环 | 全自动止盈止损、指令下达 | 同步持仓必须同时同步现金 |
| Carry 状态机 | 日内 T/0 回补处理 | 15:00 后未回补并入成本 |
| no_chase 机制 | 追高限制归因 | bias_pct > 5% 触发标识 |

## 来源锚点

- [S1] `macraw/ai/ai-trends-info/wiki-dayinxisheng-2026-04-23` (Wiki - dayinxisheng (大音希声) - 2026-04-23) — `macraw/ai/ai-trends-info/wiki-dayinxisheng-2026-04-23.md` — 原始分类：Agent运行经验

## 板块归类

工具链

## 时间线

### 自动提取时间线

- 2026-04-02 — # Wiki - dayinxisheng (大音希声) - 2026-04-23（来源：[S1] `macraw/ai/ai-trends-info/wiki-dayinxisheng-2026-04-23` (Wiki - dayinxisheng (大音希声) - 2026-04-23)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
