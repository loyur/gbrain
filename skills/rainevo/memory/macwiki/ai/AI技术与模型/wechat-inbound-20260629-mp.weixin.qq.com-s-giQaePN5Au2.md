---
title: "wechat-inbound-20260629-mp.weixin.qq.com-s-giQaePN5Au2"
type: "source-summary"
domain: "ai"
category: "AI技术与模型"
sources: []
provenance: {"compiled_at": "2026-06-29T00:06:27+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 262407.43, "model": "glm-4.7", "ok": 
          true, "provider": "zai"}], "llm_provider": "zai", "raw_file": "macraw/ai/ai-tech-models/wechat-inbound-20260629-mp.weixin.qq.com-s-giQaePN5Au2.md",
  "workflow": "wiki_manager.compile_batch"}
created: "2026-06-29T00:02:04+00:00"
updated: "2026-06-29"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
content_hash: "f80530bf97a85bb9"
source: "wechat_inbound"
source_type: "url"
tags:
  - "auto_ingested"
  - "wechat_inbound"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Browser Harness (LLM浏览器控制工具)

## 摘要
GitHub 开源项目 browser-harness，是一个极薄的 Chrome DevTools Protocol (CDP) 直连工具。它允许 LLM 直接接管用户的真实 Chrome 浏览器，具备自愈式 Helper 编辑、坐标点击及 Domain Skills 社区支持等特性，旨在彻底告别手动浏览器操作。

## 关键信息

### 项目核心功能
- **极薄直连**：通过 WebSocket 直接连接真实 Chrome CDP，无中间层（如 Playwright/Selenium），支持继承登录态、扩展和历史记录。
- **自愈机制**：当 Agent 发现缺少功能时，会自动在 `agent_helpers.py` 中写入代码并立即生效，无需人工干预。
- **Domain Skills**：提供按站点组织的可复用 Playbook（如 LinkedIn、Amazon），支持 Agent 自动生成或读取技能文件。
- **坐标点击与截图驱动**：采用 `click_at_xy(x,y)` 基于坐标进行点击，穿透 iframe/shadow DOM；通过 `capture_screenshot` 验证状态，大幅降低传统 Selector 定位的失败率。
- **云浏览器集成**：支持 Browser Use Cloud，提供并发浏览器、代理和验证码解决服务。

### 安装与配置
- **安装方式**：推荐使用 `uv tool install -e .` 进行可编辑安装，确保 Agent 修改代码后立即生效。
- **连接方式**：推荐开启 Chrome 的远程调试模式（`chrome://inspect`）或指定 `--remote-debugging-port` 启动隔离实例。
- **Agent 注册**：需将 `SKILLS.md` 路径注册到 Agent（如 Claude Code 或 Codex）以供读取。

### 高阶技巧
- **截图优先**：每次动作后截图验证，结合坐标点击以应对复杂布局。
- **并行与批量**：支持多 Sub-Agent 并行操作；静态页面可直接使用 `http_get` 结合多线程进行 Bulk 操作。
- **Debug 手段**：使用 `BH_DEBUG_CLICKS=1` 可视化点击位置，或运行 `--doctor` 诊断状态。

## 来源锚点

- [S1] `macraw/ai/ai-tech-models/wechat-inbound-20260629-mp.weixin.qq.com-s-giQaePN5Au2` (wechat-inbound-20260629-mp.weixin.qq.com-s-giQaePN5Au2) — `macraw/ai/ai-tech-models/wechat-inbound-20260629-mp.weixin.qq.com-s-giQaePN5Au2.md` — 原始分类：AI技术与模型

## 板块归类
AI技术与模型

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
