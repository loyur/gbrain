---
name: perplexity-search
version: 1.1.0
description: 当需要执行网络搜索、查询实时信息、搜索新闻或市场数据时激活。使用 Perplexity Pro Cookie 复用 Pro 额度进行高质量搜索。
triggers:
  - "perplexity search"
  - "网络搜索"
  - "实时信息核实"
---

# Perplexity Search

> **Convention:** see [conventions/brain-first.md](../rainevo/gbrain/skills/conventions/brain-first.md) for the lookup chain (search → query → get_page → external).

## 定位

`perplexity-search` 是**默认网络搜索工具**。需要执行网络搜索、查询实时信息、搜索新闻、市场数据、查找网页来源或核实线上消息时，优先使用 Perplexity Pro Cookie 复用 Pro 额度进行高质量搜索。

**搜索工具优先级说明：**

| 优先级 | 工具 | 条件 |
|--------|------|------|
| 🥇 首选 | `perplexity-search`（`~/.hermes/scripts/perplexity_search.py`） | 正常可用，Cookie 有效 |
| 🥈 备用 | `mcp_glm_web_search_prime_web_search_prime`（MCP） | Perplexity Cookie 过期或脚本异常时 fallback |
| 🥉 末选 | `web_extract`（Hermes 内置 MCP） | Perplexity 和 MCP 搜索工具均不可用时；使用 Google 搜索 URL 手动采集 |

- 当 Perplexity Cookie 过期（脚本提示后运行 `python3 ~/.hermes/scripts/perplexity_refresh_cookies.py` 刷新）或脚本异常时，自动 fallback 到 `mcp_glm_web_search_prime_web_search_prime` MCP 工具。
- 若 MCP 搜索工具也不可用（如当前环境未配置该 MCP），使用 `web_extract` 作为最后手段：用 Google 搜索 URL 替代实时搜索，提取页面内容。
- `zhipu-web-reader__webReader` 作为网页内容读取的辅助工具，在已有 URL 需解析内容时使用。

## CLI 用法

在工作区根目录执行：

```bash
# 基本搜索（默认 pro 模式，输出 markdown）
python3 ~/.hermes/scripts/perplexity_search.py "查询内容"

# 指定模型
python3 ~/.hermes/scripts/perplexity_search.py "查询内容" --model auto|pro|reasoning

# JSON 输出
python3 ~/.hermes/scripts/perplexity_search.py "查询内容" --json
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

> ⚠️ **搜索结果质量**（2026-07-08 实测）：对中文财经人物/事件（如高善文）的搜索，Perplexity 返回结果质量偏低——无来源引用（`sources: []`），回答偏泛化而非具体事实。建议中文长尾信息优先走 `mcp_glm_web_search_prime_web_search_prime` 或 `web_extract` 配合 Google 搜索 URL 采集。

## Cookie 维护

Cookie 文件路径：

```text
~/.hermes/perplexity_cookies.json
```

刷新 Cookie：

```bash
python3 ~/.hermes/scripts/perplexity_refresh_cookies.py
```

刷新脚本使用 Playwright CDP 直连已有 Chrome：读取 `~/Library/Application Support/Google/Chrome/DevToolsActivePort`，连接当前 Chrome，提取 `https://www.perplexity.ai` cookies，并保存为 cookie 对象数组。

Cookie 失效时，`~/.hermes/scripts/perplexity_search.py` 会自动提示。优先运行刷新命令；若仍失败，确认 Chrome 已运行、已启用远程调试，并且 Chrome 中已登录 Perplexity Pro。

**Cookie 过期后的 fallback 流程：**
1. 尝试 `python3 ~/.hermes/scripts/perplexity_refresh_cookies.py` 刷新
2. 刷新失败 → 使用 `mcp_glm_web_search_prime_web_search_prime` MCP 工具作为替代
3. 刷新成功 → 继续使用 Perplexity

## 首次设置（First-time Setup）

首次使用前需完成以下步骤，否则脚本会报 `ModuleNotFoundError` 或 `CookieRefreshError`。

### 依赖安装

```bash
# Playwright（CDP 连接 Chrome 用）
python3 -m pip install playwright
# 无需安装 Chromium 二进制——refresh 脚本只连接已运行的 Chrome，不需要自己的浏览器。

# curl_cffi（Perplexity SSE API 调用用）
python3 -m pip install curl_cffi
```

### Cookie 初始化

1. 在 Chrome 中登录 https://www.perplexity.ai （需 Pro 订阅）
2. Chrome 必须已启用远程调试（DevToolsActivePort 在 `~/Library/Application Support/Google/Chrome/`）
3. 运行：
   ```bash
   cd ~/.hermes && python3 scripts/perplexity_refresh_cookies.py
   ```
4. 验证搜索：
   ```bash
   python3 ~/.hermes/scripts/perplexity_search.py "测试查询" --model auto
   ```

### 常见故障

| 现象 | 原因 | 修复 |
|------|------|------|
| `ModuleNotFoundError: No module named 'playwright'` | 未安装 playwright | `pip install playwright` |
| `ModuleNotFoundError: No module named 'curl_cffi'` | 未安装 curl_cffi | `pip install curl_cffi` |
| `没有可用 Chrome 上下文` / `403 Forbidden` | Chrome 未运行或远程调试未开启 | 确认 Chrome 正在运行，且 DevToolsActivePort 存在 |
| `缺少 __Secure-next-auth.session-token` | Chrome 中未登录 Perplexity Pro | 登录后重新运行 refresh 脚本 |
| **`Connection timed out` / 请求悬空** | **GFW 墙导致 perplexity.ai 无法连接** | **脚本已内置 ClashX Meta 代理自动检测（`127.0.0.1:7890`），也支持 `https_proxy` 环境变量。确保 ClashX/SSR/V2Ray 等代理工具已在运行。** |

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
