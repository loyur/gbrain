---
name: supremeformless-scripts
description: 当需要查找 SupremeFormless 可执行脚本入口（cron 包装、报表、评分批处理、监控补丁、回测与运维脚本）时使用。
---

# SupremeFormless 脚本层

`scripts` 是可执行入口层，职责是将核心模块能力封装为任务、批处理或 cron 入口。  
脚本层不承载领域状态，仅负责参数解析、流程编排、日志输出和输出产物落盘。

## 分区入口

- `scripts/intraday_kuaixun_monitor.py`
  - 盘中快讯监控 Cron 入口，调用 `monitor.IntradayKuaixunMonitor`
- `scripts/intraday_check.py`
  - 盘中风控与止盈止损复算
- `scripts/run_market_guard.py` / `scripts/preflight_check.py`
  - 市场与风控前置检查
- `scripts/query_portfolio.py` / `scripts/send_trading_plan_preview.py` / `scripts/send_full_report_with_backup.py`
  - 持仓和计划生成相关任务
- `scripts/report/`
  - 报表发送路径、已闭盘复盘等脚本；融合报告入口已归属 `sentiment/evening_report_fused.py`
- `scripts/crawling/`
  - 爬虫运行、浏览器代理、候选池同步；`run_all.sh` 为全量入口，`run_lightweight.sh` 为 14:00 轻量增量入口
- `scripts/scoring/`
  - 评分批处理与参数化报告
- `scripts/trading_rules.py`（已迁移至 `modules/operations/trading_rules.py`）
  - 模拟交易规则辅助脚本；旧实盘 trailing-stop / xtquant 监控入口已删除
- `scripts/ops/`
  - 运维与爬虫状态可观测脚本

## 输入

- 任务参数（cron、时间窗口、调试开关、文件路径）。
- `skills/SupremeFormless/.env` 及上层 workspace 环境。
- 依赖 `core/settings.py` 与各领域模块的数据接口。

## 输出

- 人类可读控制台日志（含 JSON 摘要）。
- JSON/文本产物（报告、告警、状态文件、导出文件）。
- 触发通知（飞书/系统通道）与子脚本子流程调用的副作用。

## 设计边界

- `scripts` 不能直接替代领域模块的核心决策逻辑；调用方必须复用 `core`、`data`、`scoring`、`monitor`、`qmt` 等模块能力。
- 与领域模块的交互优先通过其公开入口，不重复实现数据库连接、模型调用、代码化交易规则。
- Cron 与 report 脚本必须从真实 workspace root 导入 `skills.SupremeFormless.*`，不要依赖执行目录 hack。

## 禁止事项

- 不在脚本层新增/修改交易决策公式、风险阈值模型或评分口径。
- 不在脚本层直接持久化账务级别数据（除明确运维脚本外）。
- 不在未明确 `--dry-run` 为 false 时触发飞书通知、报表发送或委托相关副作用。

## 模块树（按入口类型）

- `scripts/crawling/`：采集/入库类入口，依赖 `data/*`（禁止在此实现抓取算法）；`forward-zsjx` 转发入口独立于 `run_all.sh` 调度。
- `scripts/scoring/`：评分链路调度，依赖 `scoring/*` 与 `modules/news`。
- `scripts/report/`：报表发送与已闭盘复盘等任务，依赖 `core` + `portfolio` + `monitor`；融合报告归属 `sentiment`。
- `scripts/ops/`：运维与状态检查任务，不进行账户核心决策。
- `scripts/*.py`：单文件 cron 入口，默认仅编排参数和副作用收口。

## 验证清单

- [ ] 入口脚本有明确的运行时参数和默认值，不依赖未定义环境变量静默失败。
- [ ] 严格区分 `--dry-run` 与实执行逻辑（日志 + 外部副作用可回放）。
- [ ] 关键脚本在关键路径有执行摘要（成功/失败、时间戳、原因码）。
- [ ] 与领域模块职责不重叠：`scripts` 不引入新的评分/数据规范化/LLM 路由逻辑。

## 反面清单（禁止继续写）

- 不在脚本层新增“数据库字段裁剪标准”或“交易策略公式”。
- 不在脚本层新增 `core` / `data` / `scoring` / `qmt` 的关键业务重构逻辑。
- 不在脚本中绕过对应 `SKILL.md` 入口直接新增外部依赖。

## 结构一致性校验

- 轻量结构自检脚本：`scripts/check_supremeformless_structure.py`
- 用法：
  - `cd /Users/loyuruan/.hermes/skills/SupremeFormless`
  - `python scripts/check_supremeformless_structure.py`
- 用途：
  - 核验功能目录是否齐全
  - 核验模块 `SKILL.md` 与 `__init__.py` 覆盖
  - 核验关键 `modules` 子目录与根 `SKILL.md` 路由一致性

### 融合报告板块题材数据源

`sentiment/evening_report_fused.py` Part4 的板块推荐/规避数据**优先从 `public.sector_recommendation_daily` 表读取**（该表由形态选任务中的 `SectorAnalyzer` 每日写入），无数据时回退旧 strong_boards 逻辑。

### 知识星球转发任务（zsxq-forward）

`scripts/crawling/forward_jych_to_huben.py` 将基业长青的新帖子自动转发到虎贲中郎将。

- **调度**：独立 Hermes cron；07:00-21:00 每 2 小时一轮，每轮默认 25 条；23:00 最后一轮 `FORWARD_DRAIN_ALL=1` 补足当天剩余队列。
- **认证**：MCP api_key（长期有效，无需重复登录）
- **能力**：
  - 文字帖 → 直接转发正文，不标记来源
  - 图片帖 → 下载图片后通过 `zsxq-cli --files` 单文件逐个上传
  - 附件帖 → PDF/Word 等文件不上传，仅转发文字内容（zsxq-cli upload_token 已知问题）
  - 文件帖 → 调用 `/v2/files/{id}/download_url` 获取签名 URL 下载后上传
  - 附件上传降级到 `zsxq-cli topic +create --files` 单文件模式；正文先走 MCP `create_topic`，附件逐个重试并记录文件名
  - 📄 PDF/Word 文件跳过上传，仅转发文字内容；图片正常上传
  - ⚠️ zsxq-cli upload_token 已知问题：`topic +create --files` 上传文件时获取 upload_token 失败，已实现自动降级——正文转为 MCP 文字帖，失败的文件名写入正文末尾，用户可手动上传。文件缓存保留在 `zsxq_attachments/` 目录。
- **日志**：`logs/supremeformless/zsxq_forward/`
- **状态文件**：`state/supremeformless/zsxq_jych_to_huben_forward.json`

> **2026-05-28 变更**：单次个股分析入口统一到 `analysis/stock_analysis`（参考 vibe-trading `report-generate` 的个股投研报告模块）。脚本层只保留批处理、报表和运维入口；单票分析请走 `cd skills/SupremeFormless && python3 analysis/stock_analysis/cli.py <CODE>`。
