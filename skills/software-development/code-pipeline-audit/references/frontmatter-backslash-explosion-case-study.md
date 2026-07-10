# Frontmatter 反斜杠爆炸案例研究

> 2026-07-09 发现并修复。34 个 macwiki 个股分析文件从 15GB 膨胀至 47MB（清理后）。根因：YAML flow-style 嵌套 dict 序列化引致指数级反斜杠增长。

## 影响范围

- 34 个个股 wiki 文件，全部在 `macwiki/finance/个股分析/` 目录
- 最大文件：163 行 frontmatter 膨胀到 **4GB**
- 总影响：**15GB**（清理后 47MB）

## 完全根因链路

### 角色

| 组件 | 文件 | 角色 |
|------|------|------|
| crossrefs.py | `wiki_manager/crossrefs.py` | 向个股 wiki 注入 `cross_references` 字段（含 same_sector/same_theme/related_topics） |
| _shared.py | `wiki_manager/_shared.py` | YAML 序列化/反序列化工具函数 |
| multi_target.py | `wiki_manager/multi_target.py` | 多目标编译，读取已有 compiled 页面并合并 |
| compiler.py | `wiki_manager/compiler.py` | 单目标编译，同上模式 |

### 膨胀路径

```
[crossrefs.py 写入]
  _refresh_cross_references() → 构造 cross_references = {same_sector: [...], same_theme: [...]}
  → dump_markdown(fm, body) → _dump_yaml_item("cross_references", {...})
  → 对 dict 调用 _yaml_dump_flow(value)  # ← 关键：yaml.dump(..., default_flow_style=True)
  → 写入 YAML:  cross_references: {same_sector: [半导体设备A, 半导体设备B], same_theme: [...]}
        ↓
[multi_target.py 下次编译]
  → load_markdown(target_file)  # yaml.safe_load 解析
  → existing_fm["cross_references"] = "{same_sector: ['半导体设备A',...]}"  # ← 变成了 string！不是 dict！
  → normalize_frontmatter(frontmatter={**existing_fm, **target_fm}, ...)
  → dump_markdown(normalized_fm, body) → _dump_yaml_item("cross_references", "{...}")
  → 对 string 走 json.dumps → "cross_references: \"{same_sector: ['半导体设备A',...]}\""
  → 下次 load 得到 string 带引号，再 dump 引号被转义：
    "cross_references: \"\\\"{same_sector: ['半导体设备A',...]}\\\"\""
  → 再下次：每个引号前多一个反斜杠 → 指数级膨胀！
```

### 根因总结

1. **`_dump_yaml_item` 对 dict 值用 `_yaml_dump_flow`**：flow-style YAML 产生 `{key: [val1, val2]}` 字符串
2. **`yaml.safe_load` 解析行为不一致**：这个 flow string 被解析为 string 而非 dict（因为 YAML 中值本身就是 string，`{...}` 被当作 YAML flow mapping 解析，但作为 frontmatter 值它的语义是 ambiguous）
3. **循环放大**：每次 `dump → load → dump`，字符串的引号层数翻倍

### 类似场景

任何有 `dump → load → dump` 循环且使用 flow-style YAML 的场景都可能触发此问题。不仅限于 cross_references——只要嵌套 dict 被序列化后再解析，都存在转义放大风险。

## 修复方案

### 双重防护

**方案 A — 编译合并前剥离 crossrefs 字段**（`multi_target.py`）

```python
# 在 normalize_frontmatter 合并前剥离
existing_fm = {k: v for k, v in existing_fm.items() if k not in CROSSREFS_EXCLUSIVE_KEYS}
```

**方案 B — dict 值改用 block YAML**（`_shared.py` 的 `_dump_yaml_item`）

```python
# 替换 flow YAML 为 block YAML
def _yaml_dump_block(value: dict[str, Any], indent: int = 2) -> str:
    """Block-style YAML: 每个 key-value 独立一行，避免引号转义"""
    lines = []
    for k, v in value.items():
        if isinstance(v, dict) and v:
            lines.append(f"{pad}{k}:")
            lines.append(_yaml_dump_block(v, indent + 2))
        elif isinstance(v, list) and v:
            lines.append(f"{pad}{k}:")
            for item in v:
                lines.append(f"{pad}  - {json.dumps(str(item), ensure_ascii=False)}")
        ...
    return "\n".join(lines)
```

### 测试验证

```python
import tempfile, os
from wiki_manager._shared import dump_markdown, load_markdown

fm = {
    'title': '测试',
    'cross_references': {
        'same_sector': ['A', 'B'],
        'same_theme': ['X', 'Y'],
        'related_topics': ['Z'],
    },
}
body = '## 正文'

sizes = []
for i in range(5):
    content = dump_markdown(fm, body)
    sizes.append(len(content))
    with tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False) as f:
        f.write(content); f.flush()
        fm, body = load_markdown(Path(f.name))
        os.unlink(f.name)

assert max(sizes) - min(sizes) < 100, f"膨胀！{sizes}"
# 结果：325, 325, 325, 325, 325 ✅ 完全稳定
```

## 相关 commit

`b3d6ccde` — `fix(wiki_manager): prevent cross_references backslash explosion in compile pipeline`

## 检查清单

- [ ] 所有涉及 `dump_markdown → load_markdown` 循环的路径都已识别
- [ ] 对每条路径运行了 5 轮循环膨胀测试
- [ ] crossrefs 相关字段被排除在编译合并链之外
- [ ] `_dump_yaml_item` 中 dict 值使用了 block YAML（而非 flow YAML）
- [ ] `normalize_frontmatter` 在入口处做了防御性剥离
