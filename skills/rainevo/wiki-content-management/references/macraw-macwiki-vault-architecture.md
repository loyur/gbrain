# macraw/macwiki Vault Architecture Reference

## 双 Vault 定位

`macraw/` 和 `macwiki/` 是 `~/.hermes/skills/rainevo/memory/` 下的**同级并行目录**。

| Vault | 文件数 | 角色 | 内容 | git |
|-------|--------|------|------|-----|
| **macraw/** | 37,449 | 原始素材库 | 采集稿、session 日志、研报原文、爬虫输出 | .gitignore |
| **macwiki/** | 3,805 | 编译后知识库 | LLM 编译产出的 Obsidian vault | .gitignore |

两者并排存在，**macwiki 不是 macraw 的镜像或符号链接**。关系是：

```
macraw/ (raw 素材) → wiki_manager compile pipeline (LLM 编译) → macwiki/ (compiled 知识)
```

## 关键架构发现（2026-07-05 实战）

### 发现 1：macraw 目录迁移 ≠ macwiki 自动同步

macraw 和 macwiki 的目录结构是**独立**的。**迁移 macraw 的目录名/文件名不会影响 macwiki。**

**事实**：
- macraw Phase 1-2：`finance/个股分析/` → `finance/stock-analysis/`（macraw 已迁）
- macwiki：`finance/个股分析/` 在 macwiki 中**仍为中文名**

根因：macwiki 的目录名由 `wiki_classification.yaml` + `index.md` 定义，不继承 macraw 的目录结构。

### 发现 2：macwiki 目录名的权威源是 index.md + yaml

主公确认：「macraw 和 macwiki 的目录都是写在 index 上的。」

**正确理解**：
- 每个域（ai/finance/reading）的 `index.md` 声明了板块清单
- `config/wiki_classification.yaml` 的 `domain_categories` 必须与 index.md 严格一致
- **index.md 是 compiled 板块的唯一权威源**，yaml 与之对齐

**所以如果要迁 macwiki 目录名**，不是简单 rename，而是：
1. 改各域 `index.md` 中的板块名
2. 同步改 `config/wiki_classification.yaml` 的 `domain_categories`、`category_rules`、`categories`、`sectors`
3. 改 compiled 目录的物理文件名
4. 改 prompts/ 下的 overlay 文件名
5. 检查 cron 模板中是否引用了中文板块名
6. 替换 macwiki 文件内部的旧板块路径引用
7. 验证文件数不变、wikilink 不断裂、gbrain doctor

### 发现 3：中文文件名分类

macwiki 中的中文文件名来源：

| 类型 | 范围 | 来源 |
|------|------|------|
| 个股文件名 `000001.SZ-平安银行.md` | finance/个股分析/ 下 | compile pipeline 生成的，中文是公司名 |
| 中文 slug 文件名 | reading/ 等目录 | daily-reading-note cron 直接写入 |

个股文件名中的中文（公司名）通常不需要迁移——这是有意义的显示名。reading/ 的中文 slug 需要独立处理。

### 发现 4：macwiki 中文 wikilink 来源

macwiki 内的 `[[中文链接]]` 来自：
- 正文中的概念引用（如 `[[新能源汽车]]`）——自然语言引用，不是路径引用
- index.md 中的 `[[个股分析/|个股分析]]` ——板块索引链接
- reading/ index 中的 `[[投资理财/|投资理财]]` ——reading 板块

## 2026-07-05 实战规模

| 项目 | 规模 | 备注 |
|------|------|------|
| macraw 目录迁移 | 14+21 = 35 个目录 | Phase 1+2 完成 |
| macraw 文件名迁移 | 35,856 文件 | 全部成功 |
| macwiki 中文目录 | 34 个 | 未迁移 |
| macwiki 中文文件 | 3,705 个 | 未迁移（含个股名 2,700+） |
| macwiki 中文 wikilink | 9,852 个 | 未同步 |
| macwiki 断裂 wikilink | 955 个 | 未修复 |

**核心教训**：macraw 迁移是独立操作，不自动传播给 macwiki。同步 macwiki 需要独立的迁移方案（改 yaml + index + compiled 目录 + prompts + wikilink 替换 + 可能的重新编译）。
