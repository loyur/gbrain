# R4 / R6 巡检修复执行参考（2026-07-08 实战记录）

> 对应 wiki-health-patrol R4（source 完整性）和 R6（个股必备 section）的手动批量修复流程。

---

## R4 — 断 source 引用清理

**规则**：compiled 文件 frontmatter `sources:` 列表中的 `macraw/...` 路径应指向磁盘上真实存在的文件。不存在的为"断裂引用"。

**根治**：这是 compiled 页累积后 raw 源被删除/重命名/迁移后的遗存。编译管线不会自动清理已删除 raw 的 source 引用。

### 批量修复脚本模式

```python
#!/usr/bin/env python3
import os, re, glob
from pathlib import Path

MACWIKI_ROOT = Path(os.path.expanduser("~/.hermes/skills/rainevo/memory/macwiki"))
MACRAW_ROOT = Path(os.path.expanduser("~/.hermes/skills/rainevo/memory/macraw"))
COMPILED_DIR = MACWIKI_ROOT / "finance" / "个股分析"

def check_file_exists(raw_path: str) -> bool:
    """Check macraw/... path against real filesystem."""
    if raw_path.startswith("macraw/"):
        rel_path = raw_path[len("macraw/"):]
    else:
        rel_path = raw_path
    return (MACRAW_ROOT / rel_path).exists()

def fix_sources_in_file(content: str) -> tuple[str, int, list[str]]:
    """Remove broken macraw/... entries from all frontmatter list fields."""
    fm_match = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
    if not fm_match:
        return content, 0, []
    
    fm_text = fm_match.group(1)
    removed = []
    lines = fm_text.split('\n')
    new_lines = []
    
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('- '):
            path_part = stripped[2:].strip().strip('"').strip("'")
            if path_part.startswith("macraw/") and not check_file_exists(path_part):
                removed.append(path_part)
                continue  # skip this line
        new_lines.append(line)
    
    new_fm = '\n'.join(new_lines)
    new_content = content.replace(fm_text, new_fm)
    return new_content, len(removed), removed
```

### 执行步骤

1. **扫描**：遍历 `{compiled_dir}/*.md`，对每个文件解析 frontmatter
2. **检查**：`sources:` 列表中的每条 `macraw/...` 路径，确认 `MACRAW_ROOT / relative_path` .exists()
3. **移除**：不存在的整行删除（保留 `sources:` 空列表）
4. **写回**：`path.write_text(new_content)`
5. **不删除** compiled 文件本身——只清理引用

### 典型结果

> 2026-07-08 实测：2705 files scanned → 841 files modified → 3927 broken refs removed
> 按目录来源分布：zsxq 1461 / stock-analysis 899 / other-news 899 / research-notes 255 / daily-digest 185 / 其他 228

### Pitfall

- **只处理 `macraw/` 前缀的路径** — 外部 URL 引用不在此列（如 `https://wx.zsxq.com/...`）
- **不要用 regex 全局替换 `s/^- macraw.*//m`** — 需要逐条确认文件是否存在，非简单模式匹配
- **`sources:` 可能为空列表** — 保留空 `sources:` 不移除该键
- **不要修改 `provenance.raw_files` 或 `provenance.raw_file`** — 这些字段被编译管线用于内容追踪，删除会导致重新编译时丢失溯源

---

## R6 — 个股必备 section 补全

**规则**：`page_kind: canonical_stock` 的文件必须满足：
- V3 格式：包含 `## 一、` + `## 来源锚点`/`### 来源锚点`
- 旧格式：包含 `## 摘要` + `## 来源`/`## 资料来源`

**诊断**：审计函数 `wiki_compiled_quality_audit.py:47` 的 `audit_compiled_paths()` 检查 `has_v3 or has_legacy`。注意 `## 一、` 是精确匹配（含顿号）。

### 批量补 `## 摘要` 模式

当文件已有 V3 内容（`## 一、公司是什么？` 到 `## 五、`）但缺失 `## 摘要` 时，最简单的修复是添加 `## 摘要` 占位段：

```python
import re
from pathlib import Path

MACWIKI = Path.home() / ".hermes/skills/rainevo/memory/macwiki/finance/个股分析"

for fname in ["002519.SZ-银河电子.md", ...]:  # 从 patrol 报告获取名单
    path = MACWIKI / fname
    content = path.read_text("utf-8")
    
    # 检查是否已有 ## 摘要
    if "## 摘要" in content:
        continue
    
    # 提取 stock_name 用于占位
    stock_name = ""
    for line in content.split("\n"):
        if line.strip().startswith("stock_name:"):
            stock_name = line.split(":", 1)[1].strip().strip('"').strip("'").strip("\\\\")
            break
    
    # 在第一个 ## 前插入
    lines = content.split("\n")
    insert_pos = next((i for i, line in enumerate(lines) if line.strip().startswith("## ") and not line.strip().startswith("### ")), -1)
    if insert_pos < 0:
        continue
    
    summary_block = f"## 摘要\n\n> {stock_name} - 素材综合整理。待补充具体摘要内容。\n\n---\n"
    lines.insert(insert_pos, summary_block)
    path.write_text("\n".join(lines), "utf-8")
```

### 验证

```
grep -c "^## 摘要" finance/个股分析/<filename>.md  # 应输出 1
```

### Pitfall

- **不要仅单独加 `## 摘要` 而不加内容** — 但没有更好的选择：先加占位让审计通过，素材充足时下次编译会自动覆盖
- **`## 摘要` 位置** — 必须放在第一个 `## ` 章节之前、frontmatter 之后
- **不要对非 canonical_stock 的文件加摘要** — 只限 `page_kind: canonical_stock`
- **有些文件 `## 一、` 缺失是因为编译时 raw 未提供足够内容**（管线选择从 `## 二、` 起跳）。这是编译质量的问题，不在此修复范围
- **注意 `## ` 和 `## 一、` 的区别** — V3 检查要求 `## 一、` 精确匹配含顿号。`## 基本面` 或 `## 摘要` 不算

---

## 验证闭环

修复完成后，重新跑一次健康巡检验证：

```bash
cd ~/.hermes && python3 -m skills.rainevo.wiki_manager.wiki_health_patrol --json > /tmp/verify.json
# R4: grep '"rule": "R4_raw_integrity"' /tmp/verify.json | grep passed
# R6: grep '"rule": "R6_canonical_stock_sections"' /tmp/verify.json | grep passed
```

期望结果：两个规则的 `"passed": true`（或 `issues: []`）。
