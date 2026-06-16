---
name: supremeformless-core
description: 当需要处理 SupremeFormless 公共配置、环境变量、数据库连接、LLM 调用、实时行情、股票代码规范化或共享基础设施时使用。
---

# Core 公共基础模块

`core` 提供所有业务模块共享的配置、规范化、LLM、实时行情和基础模型。业务模块不得重复实现这些能力。

## 入口

- 配置与 DB URL：`skills/SupremeFormless/core/settings.py`
- LLM 统一调用：`skills/SupremeFormless/core/llm/caller.py`
- 股票代码规范化：`skills/SupremeFormless/core/normalization.py`
- 股票身份匹配：`skills/SupremeFormless/core/stock_identity.py`
- 实时行情：`skills/SupremeFormless/core/realtime_quote.py`
- 通用 crawler framework：`skills/SupremeFormless/core/framework/`

## 规则

- DB 配置优先读取 `skills/SupremeFormless/.env`。
- LLM 统一用 `call_llm()` / `call_llm_str()`，默认模型链为 `mimo/mimo-v2.5` 优先、oMLX 35B 本地 fallback、`minimax/MiniMax-M2.7` 兜底；不要在模块内散落 API Key 和 fallback 逻辑。
- 股票代码进入数据库、评分、交易前必须规范化为带后缀格式。
- 实时行情失败时应显式报错或降级标注，不得静默用成本价替代。

## 输入

- `.env` / `core/settings.py`（数据库、LLM、外部服务参数）
- 股票代码与行情请求参数
- 上游任务参数（交易所后缀、资产类型、回退策略）

## 输出

- 标准化 DB 配置、LLM 调用客户端与行情请求参数对象
- 股票代码标准化结果
- 统一行情快照与行情异常标识（非静默降级）

## 禁止事项

- 不在 `core` 内新增策略决策、评分模型或 cron 调度逻辑
- 不重复实现数据库连接、LLM 认证和 key 管理
- 不在 core 内直接持久化交易记录或持仓状态（仅提供底层能力）

## 核验清单

- [ ] 没有新增重复的 DB / LLM / 股票代码工具函数。
- [ ] 敏感配置只从 `.env` 或系统 secrets 读取。
- [ ] 调用方能区分实时价缺失和真实价格为 0。
