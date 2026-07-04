# Index.md 篇数计数约定

## 核心规则

**"篇" = 内容型 .md 文件数，不含 index.md 和 log.md 等系统文件。**

## 计数规则细化

| 场景 | 是否计入"篇" | 示例 |
|------|-------------|------|
| 日期日报（`YYYY-MM-DD.md`） | ✅ 是 | `ai/自动进化/2026-07-04.md` |
| 个股分析（`002600.SZ-领益智造.md`） | ✅ 是 | `finance/个股分析/002600.SZ-领益智造.md` |
| 主题/分类内容页（`Hermes架构详解.md`） | ✅ 是 | `ai/Agent与自动化系统/Hermes架构详解.md` |
| `index.md`（板块索引） | ❌ 否 | `ai/自动进化/index.md` |
| `log.md`（板块编译日志） | ❌ 否 | `ai/log.md` |
| 空目录（无 .md 文件） | 0篇 | `ai/治理安全与评测/`（空 → 0篇 ✅） |

## 历史验证（2026-07-05 实测）

通过对照多个目录确认约定一致性：

| 目录 | 文件清单 | index.md 声明 | 结论 |
|------|---------|---------------|------|
| `治理安全与评测/` | 空目录（0 个 .md） | 0篇 ✅ | 一致 |
| `AI热点与信息/` | 空目录（0 个 .md） | 0篇 ✅ | 一致 |
| `Agent与自动化系统/` | 19 个内容页（无 index.md） | 19篇 ✅ | 一致 |
| `AI工程与工具链/` | 16 个内容页（无 index.md） | 16篇 ✅ | 一致 |
| `自动进化/` | index.md + 11 篇日报 | 11篇 ✅ | 一致（不含 index.md） |

## 审计命令

统计各板块实际"篇"数时务必排除系统文件：

```bash
MACWIKI=~/.hermes/skills/rainevo/memory/macwiki

# ✅ 正确：排除 index.md 和 log.md
for d in "$MACWIKI"/{ai,finance}/*/; do
  name=$(basename "$d")
  count=$(find "$d" -name '*.md' ! -name 'index.md' ! -name 'log.md' | wc -l)
  echo "$name: $count篇"
done

# ❌ 错误：未排除系统文件（会多算1~2篇）
for d in "$MACWIKI"/{ai,finance}/*/; do
  name=$(basename "$d")
  count=$(find "$d" -name '*.md' | wc -l)
  echo "$name: $count篇"  # 含 index.md/log.md 的板块会多算
done
```

## 子系统文件判定

系统文件指：
- `index.md` — 板块索引页（有 frontmatter `type: index`）
- `log.md` — 板块编译历史日志
- `hot.md` — 热点更新日志

这些文件由 wiki 编译流水线自动维护，不作为内容"篇数"统计。
