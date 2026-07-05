---
title: "postcrawl_refine LLM provider 返回空内容/超时根因与修复"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-27T01:50:23+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 15816.31, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei", "raw_file": "macraw/ai/system-operations/2026-06-27-postcrawl-refine-llm-provider-空内容根因.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-27"
updated: "2026-06-27"
status: "draft"
confidence: "medium"
generated_by: "wiki_manager"
date: "2026-06-27"
tags:
  - "postcrawl_refine"
  - "LLM"
  - "provider"
  - "reasoning"
  - "根因分析"
  - "系统运维"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# postcrawl_refine LLM provider 返回空内容/超时根因与修复

## 摘要

news_data → macraw 提炼管道 `postcrawl_refine.py` 调用讯飞/glm/deepseek 三档 LLM 时，出现 HTTP 200 但 `message.content` 为空、read timeout / HTTP 400 等现象。核心认知：HTTP 200 ≠ 模型可用；三家 provider 均存在 hidden reasoning（思考链）吃掉 `max_tokens` 预算的问题。已定位逐 provider 根因并给出按优先级的修复方案与 healthcheck 设计，目标是恢复积压处理并避免同类问题复发。

> [!gap] 素材未提供“27,874条积压”的具体业务影响指标（如写入延迟、失败率阈值），仅记录了零写入时长与 marker 推进情况。

## 关键信息

### 1) 现象与判定规则
- **现象**：LLM 调用返回 HTTP 200，但 `message.content` 为空；或 read timeout / HTTP 400。导致 27,874 条积压处理 6h+ 零写入，marker 仍被推进。
- **判定规则**：必须检查 `choices[0].message.content` 非空；不能只看 HTTP 状态码。

### 2) 逐 provider 根因
| Provider | 根因要点 | 验证/证据 |
|---|---|---|
| 讯飞 astron-code-latest | reasoning_content 消耗 max_tokens，导致 content 为空/截断；`reasoning_effort:"none"` 和 `thinking:{type:disabled}` 对讯飞无效 | live probe：传与不传，content_len 都=0；max_tokens=800 长输入可返回完整 51 字摘要 |
| DeepSeek deepseek-v4-flash | V4 Flash 默认 thinking enabled；小 max_tokens/复杂输入时 reasoning_content 非空、content 为空，甚至 finish_reason=length | live probe：加 `thinking.type=disabled` 后 0.61s 返回 OK |
| GLM glm-4.7 (ZAI Coding Plan) | ① reasoning_effort:"none" 不关闭 reasoning 且显著增加延迟（28s vs 3.69s）；② raw coding endpoint 用 provider-qualified model id `zhipuai-coding-plan/glm-4.7` 会返回 400；③ 普通 open.bigmodel.cn + env key 可能 429 余额不足 | 实测：去掉 reasoning_effort 并使用裸 model id `glm-4.7` 可解决 400；429 不是恢复路径 |

> [!contradiction] 关于 `reasoning_effort:"none"`：素材指出该参数在讯飞/GLM 上不关闭 reasoning，但在 DeepSeek 文档中只允许 `high/max`，因此并非通用开关；同时明确关闭 thinking 应使用各自 provider 专属参数（DeepSeek 用 `thinking.type=disabled`）。

### 3) 修复方案（按恢复优先级）
| 优先级 | Provider | 动作 | 预计耗时 |
|---|---|---|---|
| A 最快 | DeepSeek non-thinking | 请求体加 `"thinking": {"type": "disabled"}`，hard/fallback 全路由到此 | 15–30min |
| B 质量 | GLM glm-4.7 | 去掉 `reasoning_effort`，healthcheck<20s 时启用 | 30–60min |
| C | 讯飞 | `max_tokens>=800` + healthcheck | 30–60min |

### 4) Healthcheck 设计（防呆）
- run 开始执行一次 healthcheck（不每条 item 重复）。
- 统一请求：`请只输出：OK`，低 token、小 timeout。
- 判定：HTTP 非 2xx→fail；JSON parse fail→fail；`content.strip()` 空→fail；讯飞 content<10 字（长摘要请求）→degraded/fail。
- healthcheck fail 的 provider 本轮初始 disabled。
- `_urllib_chat_completion()` 返回更丰富结果（content/finish_reason/content_len/reasoning_len/elapsed_s/http_status），不只 `str|None`。

### 5) 双保险路由
- hard/fallback：DeepSeek non-thinking 主
- medium：GLM 主；失败/超时/healthcheck fail → DeepSeek non-thinking
- easy：讯飞主；失败/空/截断 → DeepSeek non-thinking
- 全部 provider down：默认 fail-fast 不推进 marker；仅显式 `--fallback-summary=content-prefix` 时本地摘要推进

### 6) 经验沉淀（可复用结论）
1. `reasoning_effort:"none"` 不是通用 reasoning 开关；关闭 thinking 要用各 provider 专属参数。
2. provider-qualified model id（如 `zhipuai-coding-plan/glm-4.7`）只用于第三方路由器；raw API 直连用裸 model id。
3. 摘要任务务必验证 `content` 非空；reasoning_content 是思考过程不能当摘要 fallback。
4. `max_tokens` 要预留 reasoning 余量或显式禁用 reasoning，否则 hidden reasoning 静默吃光预算。
5. live probe 验证 provider 时只打印 token present/len/sha8，不打印完整 token。

## 来源锚点

- [S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-llm-provider-空内容根因` (postcrawl_refine LLM provider 返回空内容/超时根因与修复) — `macraw/ai/system-operations/2026-06-27-postcrawl-refine-llm-provider-空内容根因.md` — 原始分类：AI技术与模型

## 板块归类
- AI技术与模型

## 时间线

### 自动提取时间线

- 2026-06-02 — > 撰写：朱雀（根因研究） | 日期：2026-06-27 | 终态：ROOT_CAUSE_FOUND（来源：[S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-llm-provider-空内容根因` (postcrawl_refine LLM provider 返回空内容/超时根因与修复)）
- 2026-06-02 — date: 2026-06-27（来源：[S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-llm-provider-空内容根因` (postcrawl_refine LLM provider 返回空内容/超时根因与修复)）
- 2026-07-02 — `deepseek-chat` 当前映射到 V4 Flash 非 thinking 模式可作临时兜底，但 2026-07-24 deprecate，不作长期默认（来源：[S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-llm-provider-空内容根因` (postcrawl_refine LLM provider 返回空内容/超时根因与修复)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
