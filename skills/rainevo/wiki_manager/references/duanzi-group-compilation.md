# 段子群群聊情报入库工作流

> 适用：用户投递的每日段子群/小作文总结 docx 入库
> 修正时间：2026-06-24（主公纠正：不新建 wiki 页，追加到已有每日信息汇总）

## 工作流

收到段子群 docx 后：

### Step 1: Raw 存储

**目标落盘路径**：`~/.hermes/skills/rainevo/memory/macraw/段子群每日总结_YYYY-MM-DD.md`
（直接写文件系统；**不要**用 `gbrain capture --slug "macraw/..."`——gbrain default source 的 `local_path` 已是 `memory/macwiki`，slug 带 `macraw/` 前缀会嵌套成 `macwiki/macraw/...`，2026-07-03 已实测踩坑）
**页面类型**：`source-summary`
**frontmatter**：
```yaml
---
title: 段子群每日总结 YYYY-MM-DD（昨15点至今8点）
type: source-summary
domain: finance
status: raw
category: raw
confidence: medium
provenance:
  raw_file: ~/.hermes/cache/documents/<docx_path>
generated_by: 大象-raw-save
created: YYYY-MM-DDT00:00:00.000Z
updated: YYYY-MM-DDT00:00:00.000Z
tags: [daily-brief, duanzi-group, finance, raw]
---
```

### Step 2: 追加到每日信息汇总

**不要新建 wiki/行业/个股页面。**

将段子群摘要追加到已有 `finance/每日信息汇总/YYYY-MM-DD.md` 文件，放在 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 之后。

格式：
```markdown
---

## 段子群补充（YYYY-MM-DD 昨15:00至今08:00）

> 来源：段子群用户投递 docx | N 大方向 / 约 M 只推荐标的
> RAW 源：`macraw/段子群每日总结_YYYY-MM-DD`

### 板块1标题

内容摘要

**标的**：公司A、公司B、公司C。

### 板块2标题
...
```

**板块拆分参照已有 `finance/index` 中的目录划分**（AI算力、电子半导体、新能源、消费医药等），不新增目录。

### Step 3: 个股/行业信息（可选）

如果主公明确要求拆分到个股或行业页：
- **个股信息** → 更新 `finance/个股分析/<code>-<name>.md`（已有则追加，不新建）
- **行业信息** → 更新 `finance/AI算力/<topic>.md` 等已有行业页面
- **不得新建不存在的页面**，只更新已有页面

---

## ⚠️ Pitfalls

### 路径历史（主公 2026-06-24 纠正）

| 用途 | 正确路径 | ~~旧错路径~~ |
|------|----------|-------------|
| RAW 源 | `memory/macraw/段子群每日总结_YYYY-MM-DD.md`（文件系统直写） | ~~`macraw/段子群...`（gbrain slug 前缀，会嵌套）~~ |
| 编译内容 | 追加到 `finance/每日信息汇总/YYYY-MM-DD.md` | ~~`macwiki/每日简报/...`~~、~~新 wiki 页~~ |

### 勿新建行业 wiki 页

段子群内容默认不创建行业分析页（如 `电子半导体/电子涨价潮_2026-06-24`）。仅追加到每日信息汇总即可。如需行业拆分，走现有 `wiki_manager` 编译流水线或由主公明确指示。

### slug 路径段 CJK 兼容（remote MCP put_page）

混合 `拉丁+CJK` 的路径段（如 `ai算力/`）可能失败。全 CJK 路径（如 `电子半导体/`）正常。
- ❌ `ai算力/` → ✅ `aisuanli/`

### 编译目录索引

macwiki vault 内容索引见 `finance/index`。编译内容应归入已有板块，不新建目录。

---

## 参考

- RAW 例：`macraw/段子群每日总结_2026-06-24`
- 追加格式例：`finance/每日信息汇总/2026-06-24.md` ⊕ `段子群补充` 段落
