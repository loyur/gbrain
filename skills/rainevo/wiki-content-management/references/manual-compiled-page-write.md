# 手动创建 Compiled Wiki 页面（无 put_page 时的备选路径）

> 更新时间：2026-06-24

## 背景

`put_page` 是 gbrain 的 MCP 工具，通过 `gbrain put`/`gbrain capture` 调用。当 agent 的工具集没有 `put_page`（或任何文件写入/终端工具）时，无法直接将 compiled 页面写入 macwiki vault。此文档记录备选路径和格式要求。

## 两个写入路径

| 路径 | 工具 | 适用场景 |
|------|------|----------|
| **gbrain MCP** | `put_page` / `gbrain put` / `gbrain capture` | agent 有 MCP/gbrain 工具访问权限 |
| **直接文件写入** | `terminal` (cat/echo/write_file) | agent 有终端/文件工具，但无 gbrain MCP |
| **纯文本交付** | 无工具 | agent 既无写入权限也无终端（fallback） |

## 两个命名空间

| 命名空间 | 用途 | 前缀 | 示例 |
|----------|------|------|------|
| **macraw** | 原始资料（docx 提取、用户投递原文） | `macraw/` | `macraw/段子群每日总结_2026-06-24` |
| **macwiki** | 编译产物（简报、行业分析、个股wiki） | `macwiki/` | `macwiki/电子半导体/电子涨价潮_2026-06-24` |

## 文件路径（macwiki vault）

写入时 slug 路径即 brain 中的完整路径，文件系统 write-through 会同步到：
```
~/.hermes/skills/rainevo/memory/macwiki/macwiki/{category}/{filename}.md
```

**注意**：slug 路径不再包含 `compiled/` 前缀目录。正确格式：

```
# macwiki 编译页
macwiki/每日简报/段子群每日总结_YYYY-MM-DD
macwiki/电子半导体/电子涨价潮_YYYY-MM-DD
macwiki/新能源公用/火电与新能源转型_YYYY-MM-DD
macwiki/消费医药/医药估值修复_YYYY-MM-DD
macwiki/aisuanli/bytedance-nvidia_YYYY-MM-DD

# macraw 原始资料（直接 slug，无子目录）
macraw/段子群每日总结_YYYY-MM-DD
macraw/其他原始资料_YYYY-MM-DD
```

## 前端格式要求

### 1. Frontmatter（必填字段）

```yaml
---
title: 页面标题（中文）
type: analysis
domain: finance
category: AI算力          # 对应 compiled/ 下的子目录名
status: draft            # draft | review | archived
confidence: medium       # low | medium | high
tags:
  - 标签1
  - 标签2
  - 000001.SH            # 涉及 A 股代码时必加
created: YYYY-MM-DD
updated: YYYY-MM-DD
generated_by: subagent (delegate_task)
date: YYYY-MM-DD
workflow: manual         # manual = 非流水线手动写入
provenance:
  raw_sources:
    - macraw/段子群每日总结_YYYY-MM-DD.md
  final_compile: llm
  final_compiler_role: subagent
  llm_provider: 模型名
  compiled_at: YYYY-MM-DD
---
```

### 2. 内容结构（非个股分析类页面）

```
# 主标题（中文）

> 数据来源：<来源1>（<n>条） | <来源2>（<n>条）

## 摘要
核心结论 3-5 句

## 一、子方向1
### 事件概览 / 核心更新
表格/要点

### 逻辑分析
段落

### 关联标的
| 标的 | 关联逻辑 |

## 二、子方向2
...

## N、重点标的排序
### 短期催化排序
| 排序 | 标的 | 催化逻辑 |

### 中期逻辑排序
| 排序 | 标的 | 逻辑 |

## N+1、来源锚点
| 信息 | 来源 | 可信度 |

## N+2、待补充信息
- [ ] 待查事项1
- [ ] 待查事项2
```

### 3. 编号规则

- `## 一、`、`## 二、` ...（中文数字）
- 非个股分析页面**不要求固定章节数**，按素材覆盖的主题输出合理数量
- 二级内子节用 `###`，主题内重置编号

## Fallback 流程（当 agent 无法写入时）

1. **尝试检查执行环境**：确认 `put_page`、`terminal`、`write_file` 等工具是否可用
2. **最优（有终端/写入权限）**：直接写 vault 文件路径
3. **次优（无写入工具）**：将完整内容和目标路径作为文本交付给上级 agent 或用户
4. **纯文本交付的内容必须包含**：
   - 目标文件路径
   - 完整的 Frontmatter + 正文 Markdown
   - 数据来源说明
   - 写入方式说明（如"需使用 put_page 或直接写入上述路径"）

## 陷阱

1. **macOS provenance 属性**：vault 文件的 `xattr` 可能阻止写入，需要 `xattr -d com.apple.provenance <file>` 清除
2. **macwiki 不入 git**：修改 vault 文件后不要 `git add`/`git commit`——坚果云自动同步
3. **大于 50KB 的文件**：需拆分（Obsidian 白屏风险），硬上限 80KB
4. **slug 中避免混合 CJK+Latin 路径段**：远程 MCP `put_page` 可能无法处理如 `AI算力/...` 的混合路径段。用全拼音（`aisuanli/`）或全英文替代
5. **`put_page` 不可用时**：gbrain embedding 不会被自动触发——写到 vault 文件后，后续 `gbrain sync` 会补齐索引
