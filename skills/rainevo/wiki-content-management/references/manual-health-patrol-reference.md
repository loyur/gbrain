# 手动 MacWiki 健康巡查参考

> 2026-07-02 实战总结。当需要做 ad-hoc 健康度检查（快速排查不依赖 `wiki_health_patrol.py` 的 cron 异常前）时，使用以下 4 项手检流程。

## 前置变量

```bash
MACWIKI=~/.hermes/skills/rainevo/memory/macwiki
MACRAW=~/.hermes/skills/rainevo/memory/macraw
```

---

## 1. 编译管线健康度

**目标**：检查 wiki 编译 cron job 最近状态 + manifest 是否及时更新。

```bash
# 查看所有 cron jobs 及 last_status
hermes cron list

# 关注以下 wiki 相关的 job 的 last_run 字段：
#   - wiki-route-* (增量路由编译, 6 个窗口)
#   - wiki-route-22-20-final (全等级路由)
#   - 每日信息汇总-* (08:45 / 12:25 / 20:30)
#   - wiki-daily-info-essay-retention-cleanup-saturday (周末清理)
#   - wiki-review-notify
#
# 异常判别：
#   error     → 检查 output_tail 中 returncode / stderr
#   ok        → 正常
#   mark      → 长期无运行（如周 job 日常看不到是正常的）
```

**manifest 新鲜度检查：**

```bash
ls -la ~/.hermes/state/rainevo_reading/*compiled_manifest.json
# finance_compiled_manifest.json 应在 24h 内更新
# 4 个 manifest: ai / finance / reading / raw
```

---

## 2. 断裂链接扫描

**目标**：以 dry-run 模式估算当前断裂链接数量。

**工具位置**：`~/.hermes/scripts/rainevo_reading/fix_wikilinks.py`

**注意**：该脚本需要 **Python 3.10+**（使用 `str | None` 语法）。macOS 系统默认 Python 3.9 会报语法错误。用以下方式之一：

```bash
# 检查 python 版本
python3 --version

# 如果 < 3.10，用 brew 安装的更高版本
python3.11 ~/.hermes/scripts/rainevo_reading/fix_wikilinks.py
# 或
python3.13 ~/.hermes/scripts/rainevo_reading/fix_wikilinks.py
```

默认模式为 dry-run（未传入 `--apply` 时），输出以下信息：
- 扫描文件总数（~3606）
- 含断裂链接的文件数
- 断裂链接总数（分"可修复"和"保留纯文本"两类）
- 断裂链接的具体行 + 修复建议

**解读结果**：
- "保留纯文本"的链接大多数是 **intentional raw refs** — compiled 页面指向 `finance/raw/` 或 `macraw/` 源的引用。这些不是真正需要修复的断裂链接，而是 Obsidian 中无法解析的外部引用，通常保留为纯文本显示源路径。
- "修复为正常链接"的数量才是真正需要关注的可修复断裂链接（如指向旧 `compiled/` 路径的引用、路径变更未更新的 wikilink）。

**当工具不可用时的备选估算方式：**

```bash
# 统计指向 raw 域的 wikilink（大多数是 intentional 的）
grep -rn '\[\[finance/raw/' "$MACWIKI" --include="*.md" | wc -l

# 统计指向旧版 compiled/index 路径的链接（这些是需要修复的）
grep -rn '\[\[finance/compiled/' "$MACWIKI" --include="*.md" | wc -l

# 统计指向 macraw 域的链接（intentional 外部引用）
grep -rn '\[\[macraw/' "$MACWIKI" --include="*.md" | wc -l

# 总 wikilink 数
grep -rno '\[\[.*\]\]' "$MACWIKI" --include="*.md" | wc -l
```

---

## 3. Index 完整性检查

**目标**：确认各法定域是否有 index.md，且内容非空、板块枚举完整。

```bash
# 检查 index.md 是否存在
for d in finance ai reading; do
  if [ -f "$MACWIKI/$d/index.md" ]; then
    echo "✅ $d/index.md 存在 ($(wc -c < "$MACWIKI/$d/index.md") bytes)"
  else
    echo "❌ $d/index.md 缺失"
  fi
done

# 检查各域 compiled 目录文件数和 index 中声明数是否大致匹配
for d in "$MACWIKI/finance/"*/; do
  bn=$(basename "$d")
  count=$(find "$d" -maxdepth 1 -name "*.md" -type f | wc -l)
  echo "  $bn: $count files"
done
```

**异常发现示例**：
- AI 域可存在 0 篇板块（`AI产品与应用`、`治理安全与评测`、`AI热点与信息`）— 板块定义已建立但尚无内容，非异常
- `reading` 域 index 更新日期可能晚于其他域 — 取决于 reading 域实际更新频率
- `macwiki/` 根目录如果含非标准嵌套（如 `macwiki/macwiki/`、`macwiki/macraw/`）— 属于 R1 异常

---

## 4. 空/过小 compiled 页面扫描

**目标**：扫描 compiled 目录下 <100 字节的 .md 文件，标记疑似编译异常的空页面。

```bash
# 扫描 < 100 字节的文件
find "$MACWIKI/finance" "$MACWIKI/ai" "$MACWIKI/reading" \
  -name "*.md" -type f -size -100c 2>/dev/null | wc -l

# 如需查看具体文件
find "$MACWIKI/finance" "$MACWIKI/ai" "$MACWIKI/reading" \
  -name "*.md" -type f -size -100c 2>/dev/null | head -20

# 额外检查 0 字节空文件
find "$MACWIKI" -name "*.md" -type f -size 0 2>/dev/null | wc -l
```

**正常情况**：0 空文件 + 0 <100 字节文件。如果发现，需逐个排查：
- `head -5` 读 frontmatter → 如果只有 frontmatter 无正文，可能是编译被中断或模板生成空壳
- 检查 provenance / source 字段确定来源（gbrain `put_page` 覆盖？LLM 编译异常？）

---

## 报告模板

巡查完成后汇总为以下格式：

```markdown
## MacWiki 健康度巡查报告（日期：YYYY-MM-DD）

### 1. 编译管线
- 近期 wiki 编译 cron 状态：各 job 名称 + last_status + 有无异常
- manifest 最新更新时间

### 2. 断裂链接
- 当前断裂链接数量估算（说明估算方式）
- 较上次修复的变化趋势

### 3. Index 完整性
- 各域 index 是否存在
- 异常发现（如有）

### 4. 空页面扫描
- compiled 目录下 <100 字节文件数
- 疑似异常的需要列出文件名

### 5. 综合判断
- 总体健康度：正常 / 需关注 / 需修复
- 如需修复，给出优先级建议（不直接修复）
```
