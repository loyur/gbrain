---
title: "wechat-inbound-20260628-mp.weixin.qq.com-s-QxlNqi7Mkvs"
type: "source-summary"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-28T09:54:36+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 16380.52, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei", "raw_file": "macraw/ai/ai-tech-models/wechat-inbound-20260628-mp.weixin.qq.com-s-QxlNqi7Mkvs.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-28T09:51:06+00:00"
updated: "2026-06-28"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
content_hash: "39ad480e0eddc276"
source: "wechat_inbound"
source_type: "url"
tags:
  - "auto_ingested"
  - "wechat_inbound"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# wechat-inbound-20260628-mp.weixin.qq.com-s-QxlNqi7Mkvs

## 摘要
本文介绍 Nous Research 发布的 Hermes Agent MoA（Mixture of Agents）2.0，提出“多模型委员会”组合调用范式：参考模型只读对话文本、不执行工具；聚合模型汇总意见后生成最终回复。官方在 HermesBench 上报告 MoA 配置相对 Opus 4.8 提升约 6–11%，并给出 YAML/斜杠命令的接入方式与成本实测结果。

## 关键信息
### 1) 技术机制与工作流
- **核心思路**：将“单模型最强”转为“多模型组合更强”，采用“委员会制”。
- **调用流程**：
  1) 用户提问进入系统；
  2) 多个参考模型分别分析（仅读取对话文本，不做工具调用）；
  3) 聚合模型读取所有参考意见并生成最终回复；
  4) Hermes Agent 正常执行工具与保存上下文。
- **设计要点**：
  - 参考模型轻量化（无系统提示、无工具 Schema），降低 token 消耗；
  - 聚合模型获得完整上下文后再决策；
  - 支持通过 `enabled: false` 关闭某参考扩散，让聚合模型单独工作。

> [!gap] 此处缺少MoA训练/微调细节证据，待补充（如是否针对特定任务优化、是否有评测协议说明）。

### 2) 性能与基准结论（来自原文口径）
- **HermesBench 分数（原文数据）**：
  - MoA（Opus 聚合 + GPT-5.5 参考）：0.8202
  - Claude Opus 4.8（单独）：0.7607
  - GPT-5.5（单独）：0.7412
- **文中解读**：相比其最强组件 Opus 4.8 高出约 6 分，称“困难任务上的真实增益”；并称相对 Opus 4.8 强约 8%、相对 GPT-5.5 强约 11%（需注意该百分比为作者表述，未提供统一评测口径）。

> [!contradiction] 素材中同时出现“+6分”和“+8%~11%”两种表述，且后者未明确是同一基准下的绝对值还是相对增幅，存在口径不一致风险。

### 3) 接入方式与配置示例
- **切换预设**：`/model default --provider moa` 或 `/moa`
- **YAML 示例结构（原文片段）**：
  - reference_models：可包含 openai-codex(gpt-5.5)、openrouter(deepseek/deepseek-v4-pro) 等；
  - aggregator：例如 openrouter(anthropic/claude-opus-4.8)；
  - temperature：reference_temperature=0.6，aggregator_temperature=0.4。

> [!gap] 缺少完整可用 YAML 样例与版本号、环境依赖、兼容性说明，影响复现。

### 4) 成本与缓存相关观察（实测口径）
- **实测对比（原文）**：
  - 单次 Opus 4.8：~$0.14 / 27.9k tokens
  - 完整 MoA（5模型）：~$0.15 / 28.6k tokens
- **低成本原因解释**：
  - 系统提示词与工具 Schema 占大头；
  - 参考模型剥离上下文，token 增量小；
  - Prompt Cache 未被打碎：参考输出追加到最新用户消息末尾，缓存前缀保留。

> [!stale] 最后更新时间未知（原文未标注发布日期），建议刷新以确认版本与接口稳定性。

## 来源锚点

- [S1] `macraw/ai/ai-tech-models/wechat-inbound-20260628-mp.weixin.qq.com-s-QxlNqi7Mkvs` (wechat-inbound-20260628-mp.weixin.qq.com-s-QxlNqi7Mkvs) — `macraw/ai/ai-tech-models/wechat-inbound-20260628-mp.weixin.qq.com-s-QxlNqi7Mkvs.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
