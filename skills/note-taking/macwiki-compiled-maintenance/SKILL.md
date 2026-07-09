---
name: macwiki-compiled-maintenance
version: 1.0.0
description: >
  Batch structural repair and cleanup of macwiki compiled markdown files.
  Covers three operation families — dedup repeated sections, rename with
  cross-ref update, and bulk stub-page removal. NOT for content ingestion
  (use content-to-wiki) nor read-only auditing (use wiki-health-audit.md);
  this is the "fix things" umbrella for the compiled wiki layer.
triggers:
  - 清理 wiki
  - wiki 质量修复
  - 重复段落
  - Manual Notes 重复
  - 文件名含特殊字符
  - stub 页面
  - 概念页清理
  - 空内容页面
  - 批量删除 stub
  - 批量重命名
  - macwiki 批量修复
  - wiki 编译层维护
  - provenance 断链
  - raw_file 引用修复
  - frontmatter raw 路径
---

# Macwiki Compiled Maintenance — 批量修复操作指南

## 定位

本 skill 覆盖 macwiki 编译层（`macwiki/` 下所有 `*.md` 文件）的**三类批量修复操作**：

| 操作 | 描述 | 典型触发 |
|------|------|---------|
| A — 段删除重 | 文件中某段落（如 `## Manual Notes`）重复出现 N 次，保留首次，删后续全部 | 编译流水线 bug 导致重复追加 |
| B — 文件重命名 + 引用更新 | 含空格/中文括号/【】·等特殊字符的文件名 → 标准化命名 + 更新 index.md 中的 wikilink | 自动编译产生的脏文件名 |
| C — Stub 清理 | 仅含「概念简介 + 成分股待补充」模板的 stub 概念页，无实质内容 | 同花顺概念页面批量导入产物 |

与 `content-to-wiki`（内容入库）和 `wiki-health-audit.md`（只读巡查）分工明确：本 skill 是**执行修复**的。

## 通用工作流

```
[诊断] search_files / grep → 识别问题文件清单
   ↓
[脚本] 编写 Python 批量操作脚本（单脚本支持多子任务）
   ↓
[执行] python3 script.py {sub_task}
   ↓
[验证] 抽样读取修改后文件 + 检查结构 + 检查 markdown 合法性
   ↓
[门禁] ~/.hermes/scripts/review_gate.sh
```

## 操作 A：删除重复段落

### 判定标准

- 出现 `## {section_name}` 超过 1 次 → 保留首次出现的段落（含其内容），删除后续所有重复
- 段落后内容持续到下一个 `##`/`#` 标题或文件末尾

### 实现方法

```python
new_lines = lines[:first_idx]          # 保留首次出现之前的所有内容
new_lines.append(f"## {section}\n")    # 保留首次标题
# 添加首次段落的内容（直到下一个标题或 EOF）
end = first_idx + 1
while end < len(lines):
    if lines[end].rstrip() == f"## {section}": break
    if lines[end].startswith("## ") or lines[end].startswith("# "): break
    new_lines.append(lines[end]); end += 1
# 后续所有重复段自动丢弃
```

### 诊断命令

```bash
# 统计各文件的重复次数
cd ~/.hermes/skills/rainevo/memory/macwiki/{目录}
for f in *.md; do count=$(grep -c "^## Manual Notes$" "$f"); if [ "$count" -gt 1 ]; then echo "$count $f"; fi; done | sort -rn

# 或者用 search_files
search_files(path="{目录}", pattern="^## Manual Notes$", output_mode="count")
```

### Pitfalls

1. **不要只保留标题行**：首次 `## Manual Notes` 后面可能跟有内容（空行、auto-generated 注释等），需要一并保留
2. **段落后可能没有内容**：首次 `## Manual Notes` 直接接 `<!-- AUTO-GENERATED:WIKI-MANAGER END -->` 属正常
3. **其他操作合并**：如文件同时还需要做 B/C 操作，考虑合并到一个脚本分步执行

## 操作 B：文件重命名 + 引用更新

### 判定标准

文件名包含以下特殊字符时需重命名（统一用英文连字符 `-` 替代）：
- 中文括号 `【】` `「」` `（）` → 去掉或用 `-`
- 书名号 `《》` → 去掉
- 空格 → `-`
- 破折号 `——` → `-`
- 中文标点 `·` `、` `，` 等 → 去掉或用 `-`
- 文件末尾残余「名」「的」「等」→ 去掉

### 步骤

1. **重命名前更新 frontmatter title**：读取原文件 → 更新 `title:` 字段 → 写回 → 再 `os.rename`（防止 frontmatter 与文件名不一致）
2. **更新跨文件 wikilink**：查找 `index.md` 和该目录下其他 `*.md` 文件中对旧文件名的 `[[旧名]]` 引用，替换为 `[[新名]]`

### 示例

```
【捷佳伟创】柔性钙钛矿量产设备首单落地... 名.md
  → 捷佳伟创-柔性钙钛矿量产设备首单落地.md

捷佳伟创 300724 下一个可能性很高的风口——钙钛矿.md
  → 捷佳伟创-300724-钙钛矿.md

AI PC.md → AI-PC.md
```

### Pitfalls

1. **先改 frontmatter title，再 os.rename**：顺序不能反。改完 title 再 rename，确保内容一致性
2. **跨文件引用必须同时更新**：index.md 中的 `[[AI PC]]` 必须同步改为 `[[AI-PC]]`
3. **不要改变文件扩展名**：只改文件名主体部分，`.md` 保持不变

## 操作 C：Stub 概念页清理

### 判定标准

同时满足以下条件判定为 stub（应删除）：

| 条件 | 说明 |
|------|------|
| `type: concept` | frontmatter 中声明为概念页 |
| `< 30 行` | 文件极短 |
| `status: draft` | 标记为草稿 |
| 无实质内容 | 无 `## 关键信息`/`## 产业趋势`/`核心逻辑` 等深度章节 |
| 内容为模板 | 「{概念名} 是同花顺概念题材板块，共 N 只成分股。」+「成分股清单待补充」模式 |

### 实现方法

```python
if "成分股待补充" in content: is_stub = True
if "status: draft" in content and not any(
    kw in content for kw in ["## 关键信息", "## 产业趋势", "核心逻辑", "投资要点"]
): is_stub = True
if len(lines) <= 10: is_stub = True
```

### 流程

1. **样本检查**：先查前 20 个确认判定标准一致
2. **样本验证**：读取 2-3 个实际文件内容确认——特别注意保留 `半导体设备材料.md` 类型的短文件（虽有实质内容但略短）
3. **批量执行**：判定标准确认无误后用 `os.remove()` 删除
4. **验证**：确认目录文件数回归正常

## 操作 D：修复 raw 引用断链

### 问题描述

compiled 文件的 frontmatter 中 `raw_file:` 字段指向已删除/重命名/迁移的 raw 文件。典型原因：
- 文件名从中文改为拼音（`300885.SZ-海昌新材.md` → `300885.SZ-haichangxincai.md`）
- 路径结构变更（`macraw/finance/daily-digest/` → `macraw/finance/raw/每日信息汇总/`）
- MacClaw → macraw 重命名
- raw 文件被清理/归档/删除

### 判定标准

```
raw_file: macraw/finance/xxx  →  文件不存在于 MEMORY_ROOT 下
```

### 核心策略：预索引 + 多级匹配

**必须预索引 raw 文件**（39k+ 文件，直接 glob 太慢）：

```python
RAW_FILE_MAP = {}    # basename(lower) -> [rel_paths]
RAW_STOCK_MAP = {}   # stock_code (002064.SZ) -> [rel_paths]
RAW_ID_MAP = {}      # trailing numeric ID (124973) -> [rel_paths]
# 一次 os.walk 构建三个索引

def find_raw_file(path_str):
    # 1. 直接路径检查
    # 2. 子目录映射：daily-digest→raw/每日信息汇总, stock-analysis→raw/个股分析, archive→raw/archive, etc.
    # 3. 股票代码查找：提取 CODE.SZ/SH，从 RAW_STOCK_MAP 匹配
    # 4. 数字 ID 查找：提取尾部 -NNNNNN，从 RAW_ID_MAP 匹配
    # 5. basename glob：RAW_FILE_MAP 精确匹配
    # 6. 股票代码前缀 glob：CODE* 在所有 raw/ 子目录搜索
```

### 子目录映射表

| 旧路径前缀 | 新路径前缀 |
|-----------|-----------|
| `macraw/finance/daily-digest/` | `macraw/finance/raw/每日信息汇总/` |
| `macraw/finance/stock-analysis/` | `macraw/finance/raw/个股分析/` |
| `macraw/finance/archive/` | `macraw/finance/raw/archive/` |
| `macraw/finance/retail-sentiment/` | `macraw/finance/raw/散户情绪/` |
| `macraw/finance/stock/` | `macraw/finance/raw/个股分析/` |
| `MacClaw/finance/` | `macraw/finance/` |

### frontmatter 结构要点

```yaml
provenance:
  raw_file: macraw/finance/stock-analysis/000021.SZ-深科技.md   # ← 实际文件路径引用（单数）
  raw_files:                       # ← 元数据节点，不是文件路径列表！
    source_count: 7
    source_hashes: [...]
```

**关键区分**：`raw_file`（单数）是文件路径，`raw_files`（复数）是元数据结构（source_count/source_hashes），不含文件路径列表。只修复 `raw_file`。

### 操作步骤

1. **预索引 raw 文件**：os.walk 遍历 `macraw/finance/raw/`，构建 basename/stock_code/numeric_id 三个索引
2. **提取引用**：正则 `r'^\s*raw_file:\s*(.+)$'` 从 frontmatter 中提取路径值
3. **多级解析**：依次尝试 6 个策略
4. **替换路径**：正替换 frontmatter 中的 `raw_file:` 值为 `os.path.relpath(resolved, MEMORY_ROOT)`
5. **标记不可修复**：对所有不可解析的引用在 frontmatter 加 `raw_missing: true`
6. **移除已修复标记**：如果之前有 `raw_missing: true` 但路径现在已修复，删除该标记
7. **验证**：re-scan 确认剩余断链数

### 验证

```bash
# 验证脚本存在且语法正确
python3 -c "import ast; ast.parse(open('/tmp/fix_provenance.py').read())"

# 检查剩余断链
wc -l /tmp/provenance_broken_after.txt
```

### Pitfalls

1. **不要用 YAML 解析器**：frontmatter 结构复杂（嵌套 dict、混合缩进），用正则提取 `raw_file:` 行更可靠
2. **只改 frontmatter，不改正文**：`raw_file` 只出现在 frontmatter 中，不要 touch `<!-- -->` 或正文中的引用
3. **路径替换要用 `os.path.relpath(resolved, MEMORY_ROOT)`**：保持路径格式一致（相对路径，以 `macraw/` 开头）
4. **不要删除 compiled 文件**：即使 raw 不存在，compiled 文件本身有独立价值
5. **第一次运行可能只修复子目录映射（~50%）**：中文→拼音需要股票代码索引才能解决。需要两轮运行或一个带索引的完整脚本

### 参考

- **示例脚本**：`scripts/fix_provenance.py` — 完整的预索引 + 多级匹配实现
- **subdir 映射表**：见上方表格，如 macraw 目录结构再次变更需更新

## 验证与门禁

### 修改后验证

1. **抽样读取**：随机读取 3-5 个修改后文件确认 frontmatter 结构和内容正常
2. **复查**：对操作 A，grep 确认重复次数 ≤ 1；对操作 C，确认文件已不存在

### 质量门禁

```bash
bash ~/.hermes/scripts/review_gate.sh
```

注意：macwiki 文件可能被 `.hermes/.gitignore` 排除（rainevo wiki 编译产物），此时 review_gate 会拒绝 auto commit，属正常行为。

## 参考

- **健康巡查清单**（只读审计）：`content-to-wiki/references/wiki-health-audit.md`
- **示例脚本**：本 session 生成的 `tasks/fix_macwiki_quality.py` 展示了完整的三个操作在一个脚本中分步执行的模式
- **content-to-wiki**：内容入库专用，与本 skill 互补

## Pitfalls

### 通用

1. **写脚本前先用 search_files 诊断**：用 `output_mode=count` 获取各文件的匹配次数统计，用 `output_mode=files_only` 获取候选清单。不要凭感觉预估。
2. **数据备份**：批量修改前确认已 git 跟踪（如果文件在排除范围外），否则先 cp 到 /tmp 备份关键文件
3. **分步提交不意味分批执行**：操作 A/B/C 互不依赖时，一次性脚本执行效率最高，但每个操作写入后穿插验证步骤
4. **review_gate 不要求大改**：修改 macwiki 编译产物时 review_gate 可能提示「no review paths resolved」，属正常行为（文件不在 git 范围）
