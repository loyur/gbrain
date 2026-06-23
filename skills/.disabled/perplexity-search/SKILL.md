---
name: perplexity-search
version: 1.0.0
description: 当需要执行网络搜索、查询实时信息、搜索新闻或市场数据时激活。使用 Perplexity Pro Cookie 复用 Pro 额度进行高质量搜索。
triggers:
  - "perplexity search"
  - "网络搜索"
  - "实时信息核实"
---

# Perplexity Search

> **Convention:** see [conventions/brain-first.md](../conventions/brain-first.md) for the lookup chain (search → query → get_page → external).

## 定位

`perplexity-search` 是**默认网络搜索工具**。需要执行网络搜索、查询实时信息、搜索新闻、市场数据、查找网页来源或核实线上消息时，优先使用 Perplexity Pro Cookie 复用 Pro 额度进行高质量搜索。

**搜索工具优先级说明：**

| 优先级 | 工具 | 条件 |
|--------|------|------|
| 🥇 首选 | `perplexity-search`（`scripts/perplexity_search.py`） | 正常可用，Cookie 有效 |
| 🥈 备用 | `zhipu-web-search__web_search_prime`（MCP） | Perplexity Cookie 过期或脚本异常时 fallback |
| 🔗 辅助 | `zhipu-web-reader__webReader`（MCP） | 需要读取指定 URL 的完整网页内容 |

- 当 Perplexity Cookie 过期（脚本提示后运行 `python3 scripts/perplexity_refresh_cookies.py` 刷新）或脚本异常时，自动 fallback 到 `zhipu-web-search__web_search_prime` MCP 工具。
- `zhipu-web-reader__webReader` 作为网页内容读取的辅助工具，在已有 URL 需解析内容时使用。

## CLI 用法

在工作区根目录执行：

```bash
# 基本搜索（默认 pro 模式，输出 markdown）
python3 scripts/perplexity_search.py "查询内容"

# 指定模型
python3 scripts/perplexity_search.py "查询内容" --model auto|pro|reasoning

# JSON 输出
python3 scripts/perplexity_search.py "查询内容" --json
```

参数说明：

- `查询内容`：必填，搜索问题或关键词。
- `--model auto|pro|reasoning`：可选，默认 `pro`。
- `--json`：可选，输出 `answer`、`sources`、`related_queries`，便于 agent/脚本解析。

## 模型说明

| 模型 | 定位 | 延迟预估 | 建议用途 |
|------|------|----------|----------|
| `auto` | 快速浅搜 | ~5s | 简单事实、轻量查询、低延迟场景 |
| `pro` | 深度搜索推荐默认 | ~15-30s | 默认网络搜索、实时资料、需要更完整来源的任务 |
| `reasoning` | 推理链搜索 | ~30-60s | 复杂问题、多步比较、需要综合推理的研究问题 |

## Cookie 维护

Cookie 文件路径：

```text
~/.hermes/perplexity_cookies.json
```

刷新 Cookie：

```bash
python3 scripts/perplexity_refresh_cookies.py
```

刷新脚本使用 Playwright CDP 直连已有 Chrome：读取 `~/Library/Application Support/Google/Chrome/DevToolsActivePort`，连接当前 Chrome，提取 `https://www.perplexity.ai` cookies，并保存为 cookie 对象数组。

Cookie 失效时，`scripts/perplexity_search.py` 会自动提示。优先运行刷新命令；若仍失败，确认 Chrome 已运行、已启用远程调试，并且 Chrome 中已登录 Perplexity Pro。

**Cookie 过期后的 fallback 流程：**
1. 尝试 `python3 scripts/perplexity_refresh_cookies.py` 刷新
2. 刷新失败 → 使用 `zhipu-web-search__web_search_prime` MCP 工具作为替代
3. 刷新成功 → 继续使用 Perplexity

## 触发短语

中文：

- 搜索 / 搜索一下 / 帮我搜
- 查询 / 查一下 / 查最新 / 查网页
- 联网查 / 网络检索 / 实时信息
- 搜新闻 / 市场数据 / 找来源
- 深度搜索 / 推理搜索 / 用 Perplexity 搜索

英文：

- search / search the web
- look up
- find / find sources
- latest news
- verify online
- use Perplexity

## 输出建议

- 面向 agent/脚本消费：优先加 `--json`。
- 面向人类阅读：省略 `--json`，输出 Markdown。
- 默认使用 `--model pro`；简单低延迟查询用 `auto`，复杂综合问题用 `reasoning`。
