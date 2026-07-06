# Wiki 编译分片策略

> Finance Wiki（compiled/raw 目录）不走 git 跟踪和备份。

## 分片原则（2026-06-08 主公确认）

- **默认不分片**：所有 compiled wiki 文件保持单文件完整编译
- **只有特大型文件才考虑分片**：单个 compiled 文件超过 500KB 时，由玄武评估是否需要分片
- **分片决策权在玄武**：玄武分析原文结构后认为有必要时才拆分，不得自动分片
- **禁止罗马数字分片**：如需分片，使用语义化子文件名（如 `主题-子主题.md`），不使用 I/II/III/IV 罗马数字
- **分片后保留索引页**：如需分片，主文件改为索引页，列出所有子页链接
- **禁止自动分片脚本**：不使用脚本自动将 compiled wiki 拆分为多个文件

## 编译要求

- 所有 compiled wiki 必须经过 LLM 最终编译
- 12B 本地模型可做预处理（raw 整理、信息提取），最终写入 compiled 必须用 LLM 审阅理解编译
- 编译时如发现原文过长，在 frontmatter 中标注 `oversize: true` 并通知玄武评估

## 编译写入原则（2026-07-06 生效）

1. **先读再写**：所有编译脚本写入 compiled 文件前，必须先读取目标文件的已有内容。
2. **AUTO 区域替换**：使用 `<!-- AUTO-GENERATED:WIKI-MANAGER START -->` 和 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 标记区分可自动替换区域和人工维护区域。新编译结果只替换 AUTO 区域内的内容，AUTO 区域外的内容（包括人工修正、Manual Notes 等）必须保留。
3. **禁止直接覆盖**：不得使用 `write_text()`、`open(path, 'w')` 等方式直接覆盖 compiled 文件而不先读取已有内容。
4. **逐章节追加**：对于个股分析等需要增量更新的 compiled 页，应使用 `section_merge.py` 的 `apply_merge_plan()` 或 `_append_under_section()` 等逐章节追加机制，而非全量重新编译覆盖。
5. **例外**：首次编译（目标文件不存在时）直接写入新建文件，不受此规则约束。
