# 外部文章入库工作流

主公发来外部内容（微信公众号、链接、docx 文件），要求"爬取并入库"时的完整工作流。

## 触发场景

- 主公发微信：`https://mp.weixin.qq.com/s/...`
- 主公发通用链接（雪球/财联社/网站）
- 主公发 docx 文件（如「段子群每日总结」）
- 关键词："爬取并入库" / "入库" / "研究这个有用吗" / "分析并入库"

## 工具链决策树

```
主公发来外部内容
  │
  ├── 微信文章 (mp.weixin.qq.com) → web_extract（首选）/ 找历史脚本 wechat_article_to_wiki_raw.py（若已恢复）
  ├── 通用网页链接 → web_extract
  └── docx 文件 → python3 + zipfile + ElementTree（解压 word/document.xml 提取 <w:t> 文本）
```

### web_extract 调用范式

```python
web_extract(urls=["https://mp.weixin.qq.com/s/XXXX"])
# 返回 JSON 数组，含 title/content/url/error 字段
# 微信公众号文章：已验证能拿到完整正文（标题、段落、image URLs）
# 内容含较多 UI 噪音（赞赏按钮、评论区），入库时需清洗
```

### docx 文本提取范式

```python
import zipfile
from xml.etree import ElementTree as ET

def extract_docx_text(path: str) -> str:
    with zipfile.ZipFile(path) as z:
        with z.open('word/document.xml') as f:
            root = ET.fromstring(f.read())
    ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    parts = []
    for p in root.iter(f'{ns}p'):
        line = ''.join(t.text or '' for t in p.iter(f'{ns}t'))
        if line:
            parts.append(line)
    return '\n'.join(parts)
```

## 入库目标路径规则

| 内容类型 | 入库位置 | 模式 |
|---------|---------|------|
| 段子群每日总结（docx/微信） | `macwiki/finance/每日信息汇总/YYYY-MM-DD.md` | append 到 `## 小作文/段子群总结` 章节 |
| 研报 / 调研纪要 | `macwiki/finance/<大类>/<概念>.md` | 增量合并或新建 |
| 资讯分析（光模块/AI 算力/半导体） | `macwiki/finance/AI算力/<概念>.md` | 增量合并 |
| 资讯分析（医药/消费/金融） | `macwiki/finance/<对应大类>/<概念>.md` | 增量合并 |
| AI 相关通用 | `macwiki/ai/` 对应主题 | 按主题分 |
| 通用资料/读后感 | `macraw/reading/` | 按主题分 |

## 格式模板（参考现有 raw 文件）

参考：`macraw/finance/散户情绪/wechat-stock-group-25-0518-optical-communication.md`

```markdown
---
title: "<文章标题>"
type: "wechat-excerpt"
source: "<公众号名>"
url: "<原文链接>"
pubDate: "YYYY-MM-DD"
crawledAt: "YYYY-MM-DDTHH:MM:SS+08:00"
tags: ["<主题1>", "<主题2>", "A股"]
originalFile: "skills/rainevo/memory/macraw/finance/<分类>/<file>.md"
status: "raw"
domain: "finance"
category: "<分类>"
---

# <文章标题>

> 来源：<公众号名>《<原文标题>》，本文为<子主题>摘编。

<正文/摘编内容>

## <小标题1>

<内容>

### <X.X 子标题>

<内容>

## 关键信息

- **<公司名>（<代码>）**：<核心逻辑>
```

## 完整工作流（端到端）

### 步骤 1：识别内容类型与入库位置

- 段子群总结（"段子""小作文"字眼）→ 每日信息汇总 append
- 研报/纪要（"调研""纪要""电话会"）→ finance/compiled/对应分类
- 通用资料 → ai/compiled/对应分类

### 步骤 2：抓取/提取内容

- 微信/web → `web_extract`
- docx → python3 zipfile + ElementTree

### 步骤 3：内容清洗

- 去除微信公众号 UI 噪音（赞赏按钮、评论区、扫码关注、"轻触阅读原文"）
- 去除 docx 残留的页眉页脚
- 保留：标题、作者、发布时间、原文链接、核心正文

### 步骤 4：结构化（可选）

- 若内容适合 append 到现有 wiki 页 → 直接追加
- 若内容是独立主题 → 按 frontmatter 模板新建
- 提取个股代码列表（中际旭创 300308.SZ 等）补充到 tags

### 步骤 5：写入 + 验证

- 检查 `xattr -l` 是否含 `com.apple.provenance`，若有先 `xattr -d`
- 写入完成后验证：
  - 文件大小合理（不突变 2x+）
  - 现有内容未被破坏（`<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 等标记完整）
  - 引用块 + 章节标题 + tags 全部齐整
- wiki 范畴不走 git，无需 commit

## 派工建议

| 任务复杂度 | 派谁 | 理由 |
|-----------|------|------|
| 单文件抓取+入库 | 青蛇 (qingshe) | 中低难度，repo-contained |
| 多文件/批量/合并既有页 | 玄武 (xuanwu) | wiki 编译主责 |
| 涉及高后果/外发/自动化 | 青龙 (qinglong) | 复杂 + 高后果执行 |
| 研究/方案/根因 | 朱雀 (zhuque) | 只出方案不执行 |

## macraw / macwiki 目录铁律（2026-06-21 主公明确，2026-06-25 更新为 macraw/macwiki 分离）

1. **源文档只进 macraw**：未经 LLM 编译的原始文档落 `macraw/<domain>/<板块>/`，不得直写 macwiki
2. **macwiki 只放 LLM 编译成品**：进 macwiki 必须经 wiki compile 主流程编译，直接落到 `macwiki/<domain>/<板块>/`（无 compiled/ 中间层）
3. **目录冻结**：板块目录严格按各 domain `index.md` 白名单，不得额外新增/删除/改名
4. 所有文件必须归入已有板块（如 `macraw/ai/工作流程/`、`macraw/finance/AI算力/`、`macraw/reading/` 等）
5. 知识库共三个 domain：`ai/`（AI/Agent/工具链）、`finance/`（股票/产业链/个股）、`reading/`（书籍/阅读笔记）——按内容主题选对知识库
6. **子目录归位委派玄武**：`gbrain capture` 后，立即 `delegate_task` 派玄武判断并移动到正确的已有板块。玄武是 wiki 全权负责人，子目录分类由他决定

### 端到端入库流程（2026-07-03 修正 slug 嵌套 bug）

> ⚠️ **2026-07-03 修复**：此前 `gbrain capture --slug "<kb>/raw/<slug>"` 把 `macraw/` 或 `macwiki/` 当 slug 前缀，但 gbrain default source 的 `local_path` 已是 `memory/macwiki`，slug 是相对该根的路径——再加 `macraw/`/`macwiki/` 前缀会拼成 `macwiki/macraw/...`、`macwiki/macwiki/...` 嵌套目录（实测 2026-07-03 有 4 个 reading/finance 文件落入嵌套路径）。

```
1. web_extract / Chrome-headless 抓取内容
2. 写入 /tmp/<slug>.md（含 YAML frontmatter + 正文）
3. RAW 落盘（两种方式，任选其一）：
   a) 直接写文件系统到 macraw（推荐，路径最可控）：
      cp /tmp/<slug>.md ~/.hermes/skills/rainevo/memory/macraw/<domain>/<板块>/<slug>.md
   b) 若必须经 gbrain（需 DB 索引）：
      gbrain capture --slug "<domain>/<板块>/<slug>" --file /tmp/<slug>.md
      （slug 相对 memory/macwiki 根，不要带 macraw/ 或 macwiki/ 前缀）
4. delegate_task 派玄武：读文件 → 判断已有板块 → mv 移动到 macraw/<domain>/<板块>/ → 确认最终路径
5. 由 wiki compile 主流程 LLM 编译进 macwiki/<domain>/<板块>/
6. 回报主公最终路径
```

**slug 铁律（2026-07-03）**：
- ✅ 正确：`reading/人文历史/动物农场笔记`、`finance/AI算力/光模块调研`
- ❌ 错误（嵌套）：`macraw/reading/动物农场笔记`、`macwiki/finance/AI算力/光模块调研`
- 原因：gbrain slug 是相对 `sources.local_path`（= `memory/macwiki`）的路径，原样拼接到该根后落盘。slug 里的 `macraw/`/`macwiki/` 段会变成 vault 内的物理子目录，而非指向外部的 macraw vault。

## Pitfall

- ❌ **不要直接 `WechatArticleCrawler.run()`** —— 类非脚本，需外部数据流
- ❌ **不要假设 `wechat_article_to_wiki_raw.py` 存在**（2026-06-15 调研：仓库/Trash/profiles 均无）
- ❌ **微信文章不要无脑入 `散户情绪/`** —— 按主题分类
- ❌ **不要自建目录（如 `articles/`）** —— macraw/macwiki 内禁止新建板块，只能用白名单已有子目录
- ❌ **不要跳过玄武子目录归位** —— capture 后必须委派玄武判断板块
- ❌ **不要把 raw 直写 macwiki** —— 源文档只进 macraw，进 macwiki 必须经 LLM 编译
- ⚠️ **SPA 页面 web_extract 拿不到正文** —— 腾讯 IMA、飞书分享链接等 SPA 用 Chrome headless `--virtual-time-budget=15000 --dump-dom` 抓取（见下方 SPA 抓取技巧）
- ⚠️ **macOS provenance** 可能阻断 vault 写入，先 `xattr -d` 清理
- ⚠️ **wiki 范畴 vs git 范畴** —— wiki 产物（compiled/raw/prompts）不走 git；wiki_manager 工具代码（.py）走 git
- ⚠️ **web_extract 内容含 UI 噪音** —— 微信公众号文章会带赞赏按钮、评论区等，入库前清洗
- ⚠️ **web_extract 页面超 5000 chars 会被 LLM summarize** —— 大文章可能丢失细节；如需全文，先确认是否需要

## SPA 页面抓取技巧（2026-06-21）

SPA 页面（如腾讯 IMA 分享链接、飞书分享）`web_extract` 和 MCP web reader 只拿到空壳。

**有效方法**：Chrome headless + virtual-time-budget + dump-dom

```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --headless --disable-gpu --no-sandbox \
  --virtual-time-budget=15000 \
  --dump-dom 'https://ima.qq.com/share/#/ai-chat/XXXXX' 2>/dev/null | \
  sed 's/<[^>]*>//g' | sed '/^$/d' | head -300
```

- `--virtual-time-budget=15000` 让 JS 有 15s 渲染时间
- `--dump-dom` 输出渲染后的 DOM
- `sed` 去标签后提取纯文本
- 对腾讯 IMA 分享链接已验证有效（2026-06-21 实测）

## 相关历史会话

- 2026-06-15 段子群每日总结（docx）入库 → 玄武派工 append 到 `每日信息汇总/2026-06-15.md`
- 2026-06-15 微信公众号"调研纪要"NPO 叙事文章 → 主公发链接后使用 web_extract 抓到完整内容（未入库）
- 2026-06-15 主公说"不是有专门的微信文章爬取脚本吗"——目前确认该脚本不可用，web_extract 为首选 fallback

## 相关 SKILL.md 章节

- `wiki_manager/SKILL.md` → "## 外部文章入库工作流"（紧邻"## 文件自动入库规则"）
- `wiki_manager/SKILL.md` → "## 小作文/段子入库命名规则"
- `wiki_manager/SKILL.md` → "## 文件自动入库规则"
- `wiki_manager/SKILL.md` → "## Obsidian Vault 文件体积与内容约束"
