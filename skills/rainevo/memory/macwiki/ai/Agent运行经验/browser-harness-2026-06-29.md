---
title: "Browser Harness：LLM自愈式浏览器自动化框架"
type: "compiled"
domain: "ai"
category: "Agent运行经验"
sources: []
provenance: {"compiled_at": "2026-06-30T05:33:18+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: HTTP 429: {\"error\"\
          : \"HTTP 429\", \"detail\": \"{\\\"type\\\":\\\"error\\\",\\\"error\\\"\
          :{\\\"type\\\":\\\"rate_limit_error\\\",\\\"code\\\":\\\"1302\\\",\\\"message\\\
          \":\\\"[1302][您的账户已达到速率限制，请您控制请求频率][202606301333050d35aa102ac646fc]\\\"\
          },\\\"request_id\\\":\\\"202606301333050d35aa102ac646fc\\\"}\"}", "latency_ms": 
          759.03, "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "",
        "latency_ms": 13247.75, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/ai-trends-info/browser-harness-2026-06-29.md",
  "workflow": "wiki_manager.compile_batch"}
created: "2026-06-29T00:00:00.000Z"
updated: "2026-06-30"
status: "draft"
confidence: "medium"
generated_by: "大象-raw-save"
ingested_at: "2026-06-29T00:07:04.801Z"
ingested_via: "mcp:put_page"
source_kind: "mcp:put_page"
source_url: "https://mp.weixin.qq.com/s/giQaePN5Au2mfNnKZuSkmQ"
tags:
  - "browser-automation"
  - "browser-harness"
  - "CDP"
  - "LLM-agent"
  - "open-source"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# Browser Harness：LLM自愈式浏览器自动化框架

## 摘要

Browser Harness是一个12k+ Stars的开源项目，通过CDP（Chrome DevTools Protocol）WebSocket直连，让LLM Agent直接操控用户正在使用的真实Chrome实例。核心代码仅约1000行，集中在4个文件中，极致精简。

## 关键信息

### 1. 核心特性

- **直连真实浏览器**：一条WebSocket直连Chrome，继承用户登录态、浏览器扩展、历史记录。
- **自愈式Helper编辑机制**：Agent发现缺少功能时，自动在`agent-workspace/agent_helpers.py`中写入自定义helper函数，形成自我进化闭环。
- **Domain Skills（领域技能）**：站点级可复用Playbook（LinkedIn、Amazon、GitHub等），必须由Agent在真实运行中生成后PR贡献。
- **坐标点击+截图驱动决策**：基于Chrome compositor层`Input.dispatchMouseEvent`，完美穿透iframe、shadow DOM、跨域。
- **交互技能库**：16+官方文档（dialogs.md、uploads.md、iframes.md等）。
- **云浏览器集成**：Browser Use Cloud，免费阶层含3个并发浏览器+代理+验证码解决。

### 2. 技术原理与架构

架构：`Chrome / Cloud Browser → CDP WebSocket → daemon.py (IPC中继) → run.py (执行Agent代码)`

**关键文件**：
- `daemon.py`：核心守护进程，CDP客户端，自动发现Chrome，处理stale session。
- `helpers.py`：预导入primitives：`cdp()`、`js()`、`click_at_xy()`、`capture_screenshot()`等。
- `run.py`：CLI入口，自动ensure_daemon()，执行Agent代码。
- `_ipc.py`：跨进程通信底层。
- `admin.py`：诊断、更新、profile管理。

### 3. 设计约束

- 永远连接用户真实Chrome（不自启浏览器）。
- 核心保持极小，无manager、retry框架、配置系统。
- 所有task-specific逻辑放入`agent-workspace/`，核心包只读。

## 来源锚点

- [S1] `macraw/ai/ai-trends-info/browser-harness-2026-06-29` (Browser Harness：LLM自愈式浏览器自动化框架) — `macraw/ai/ai-trends-info/browser-harness-2026-06-29.md` — 原始分类：Agent运行经验

## 板块归类

- 页面类型：concept
- 知识质量标记：无

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
