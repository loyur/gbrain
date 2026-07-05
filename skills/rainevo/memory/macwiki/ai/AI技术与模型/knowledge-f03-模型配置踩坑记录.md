---
title: "knowledge f03 模型配置踩坑记录"
type: "compiled"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-30T03:53:00+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25179.42,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          6658.26, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-f03-模型配置踩坑记录.md", "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-f03-模型配置踩坑记录"
ingestedAt: "2026-04-23 01:04:09.058000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-f03-模型配置踩坑记录.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:04:09.058000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge f03 模型配置踩坑记录

## 摘要

本文档系统记录了OpenClaw模型配置过程中的典型问题与解决方案，涵盖API配额管理、硬编码限制、速率限制、provider故障、配置层级等关键维度。研究表明，模型配置错误通常源于对版本差异、权限继承机制及配置作用域理解的不足。其中，Gemini企业版与消费者版的配额独立性问题曾导致实际服务中断，而thinking参数的配置继承规则则揭示了agent级别与subagent级别参数的作用域差异。这些案例为后续配置管理提供了重要的实践参考。

## 关键信息

### 1. API配额体系与版本隔离机制

同一模型的企业版与消费者版采用完全独立的配额系统，混用将导致意外的配额耗尽。

- `gemini-3.1-pro-preview`（企业Cloud Code Assist）与`gemini-3.1-pro`（消费者Plus会员版）使用不同的认证机制与配额限制
- 企业版配额受21小时周期限制，与消费者版Plus会员额度完全独立
- 实际案例显示，使用错误的API端点导致配额管理失效

### 2. 硬编码配置导致的可扩展性限制

`/btw`命令的模型选择被硬编码在源码中，无法通过配置文件覆盖，构成了架构性限制。

- `/btw`命令绑定了`google/gemini-3.1-pro-preview`，硬编码于`api-CZfXiXNf.js`
- `openclaw.json`中`google` provider配置为空`{}`，无法生效
- `/btw`使用的provider与agent配置的`google-gemini-cli`相互独立，无配置解法

### 3. 速率限制与模型层级的策略选择

商业模型（如glm-5.1）相比免费档（如glm-5-turbo）存在更严格的速率限制，需根据实际需求选择。

- `glm-5.1`限流严格，导致active-memory插件和fallback链持续遭遇429错误
- 每次heartbeat等待15秒，严重影响响应效率
- 切换至不限流的`glm-5-turbo`后问题解决

### 4. Provider侧故障的外部依赖风险

当核心依赖的provider集群过载时，客户端侧几乎无有效缓解手段。

- opencode-go/deepseek-v4-flash provider侧负载高，返回529错误
- 每条消息触发多次重试，延长响应时间
- 与zhipu 429限流形成双重故障叠加
- 属于provider侧暂时性问题，客户端无法自行修复

### 5. 配置参数的作用域与继承规则

agent级别的`params.thinking`可能无法覆盖subagent的thinking配置，需正确配置defaults层级。

- `agents.list[].params.thinking: "medium"`对subagent无效
- subagent的thinking由`agents.defaults.params.thinking`或模型defaults控制
- 需同时配置agent config的params及defaults.models对应配置，重启gateway生效

### 6. 配置变更的审批流程必要性

擅自回滚配置违背红线原则，不确定的配置变更应先征询审批。

- 卧龙未经主公审批，自行判断新模型「不在allowed list」后回滚白起配置
- `ask="off"`不代表完全跳过审批逻辑
- 配置变更必须经主公审批，不确定时需主动询问

### 7. Provider认证配置的完整性要求

provider配置存在但缺少关键认证信息（如API key）将导致调用失败。

- 项羽的`zhipu/glm-5-turbo`配置存在，但zhipu provider缺API key
- 需将API key注入至`~/.openclaw/openclaw.json`的`providers.zhipu.auth`配置中

### 8. 权限配置项的层级关系（信息不完整）

> [!gap] 素材在描述此问题时截断，仅显示 "`ask=\"o`" 部分内容，无法获取完整的问题描述与解决方案。

exec-approvals allowlist与agent级别ask配置存在关联性，但现有素材内容截断，无法获取完整的问题描述与解决方案。

## 来源锚点

- [S1] `macraw/ai/knowledge-f03-模型配置踩坑记录` (knowledge f03 模型配置踩坑记录) — `macraw/ai/knowledge-f03-模型配置踩坑记录.md` — 原始分类：AI技术与模型

## 板块归类

AI技术与模型

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-f03-模型配置踩坑记录` (knowledge f03 模型配置踩坑记录)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-f03-模型配置踩坑记录` (knowledge f03 模型配置踩坑记录)）
- 2026-04-02 — Updated: 2026-04-23T01:04:09.058Z（来源：[S1] `macraw/ai/knowledge-f03-模型配置踩坑记录` (knowledge f03 模型配置踩坑记录)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
