---
title: "Session Archive 2026-06-29 — Hermes MoA 2.0适用性评估"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources: []
provenance: {"compiled_at": "2026-07-03T01:13:33+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "generated_at": "2026-07-03T01:09:52.756379+00:00", "llm_attempts": [{"error": "local
          provider failed; falling back: RemoteDisconnected: Remote end closed connection
          without response", "latency_ms": 25177.22, "model": "glm-4.7", "ok": 
          false, "provider": "zai"}, {"error": "", "latency_ms": 4841.52, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/hermes-session/2026-06-29/20260629_20260628_180418_a0dee1ce.md",
  "session_id": "20260628_180418_a0dee1ce", "source": "feishu", "workflow": "wiki_manager.compile"}
created: "2026-06-29"
updated: "2026-07-03"
status: "draft"
confidence: "medium"
generated_by: "session_archive_v2.py"
tags:
  - "ai"
  - "session-archive"
  - "operations"
  - "memory"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Session Archive 2026-06-29 — Hermes MoA 2.0适用性评估

## 摘要

本 session 记录了青龙对 fxbaogao 系统进行的 HYBRID 改造，以及改造后的验证结果。改造核心是将抓取策略从“34关键词（72%重复）”升级为“机构轮询(47家) + 18关键词”，并调整了 limit 上限、timeout 等参数。dry-run 实测显示性能良好（66次搜索21秒完成，saved 5/6）。改造后通过了 review_gate 检查（CRG+27B 返回 FAIL 但被判定为假阳性，已按规程手动 commit）。

## 关键信息

### 1. fxbaogao HYBRID 改造内容

- **抓取策略变更**：从“34关键词（72%重复）”改为“机构轮询(47家) + 18关键词”
- **参数调整**：
  - limit 上限：50 → 180
  - timeout：300s → 900s
- **空词命中处理**：新增 industryName/标题/fallback 作为 fallback 策略
- **saved=0 监控**：从静默改为自动 WARNING
- **日志格式**：从只有 total 改为三段式 source stats

### 2. 验证结果

- `--dry-run --limit 6` 端到端实测：66 次搜索 **21 秒**跑完，saved 5/6
- `active_orgs=22` 与朱雀当日实测完全吻合
- 日志新增字段：`empty_raw/org_raw/kw_raw`、`active_orgs/zero_orgs`、`hybrid_unique`

### 3. review_gate 结果

- CRG+27B 返回 FAIL（4 项），但全部被判定为假阳性/设计意图
- 具体假阳性项：
  - "API 调用 66 次过多" → HYBRID 方案本就是设计目标，实测 21s
  - "未改动的 stop_loss_config 被纳入" → 工作树其他会话残留
  - "org 静默失败" → 改动5 的 active/zero_orgs 统计已覆盖
- 已按假阳性 override 规程手动 commit

## 来源锚点

- [S1] 20260629_20260628_180418_a0dee1ce — `macraw/ai/hermes-session/2026-06-29/20260629_20260628_180418_a0dee1ce.md` — 原始分类：记忆系统

## 板块归类

记忆系统

## 时间线

### 自动提取时间线

- 2026-06-02 — **开始**: 2026-06-28 18:04:18（来源：[S1] 20260629_20260628_180418_a0dee1ce）
- 2026-06-02 — **结束**: 2026-06-29 08:04:18（来源：[S1] 20260629_20260628_180418_a0dee1ce）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
