# Frontmatter JSON-dumps Root Cause Analysis

> 2026-07-04 — 发现 `_shared.py::_dump_yaml_item()` 使用 `json.dumps()` 序列化 dict 是 YAML 损坏的根因

## 根因定位

### 问题文件

`~/.hermes/skills/rainevo/wiki_manager/_shared.py` 第 189-206 行 `_dump_yaml_item()` 函数。

### 损坏机制

```python
# OLD (broken) — _shared.py, line 200
if isinstance(value, dict):
    dumped = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return [f"{key}: {dumped}"]
```

`json.dumps()` 产生 JSON 风格的 inline 字符串，例如：

```yaml
cross_references: {"related_topics": ["5G", "AI", "概念"], "same_sector": ["000001.SZ-平安银行", ...]}
provenance: {"compiled_at": "2026-06-23T21:21:27+00:00", "final_compile": "llm",
  "llm_attempts": [{"error": "", "latency_ms": 14856.88, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei",
  "raw_file": "reading/raw/reading-websearch-大道-2026-05-05.md",
  "workflow": "wiki_manager.compile"}
```

当 JSON 跨多行时（自然发生在编辑器中），YAML 解析器将第 2+ 行视为 block scalar 延续。一旦 body 中出现行首 column-1 的内容（如 `<!-- AUTO-GENERATED:WIKI-MANAGER START -->`），触发 "while scanning a simple key" 错误。

### 修复

```python
# FIX (2026-07-04) — _shared.py
def _yaml_dump_flow(value: Any) -> str:
    """Serialize a value as YAML flow-style (for inline use)."""
    try:
        from ruamel.yaml import YAML
        yaml = YAML(typ="safe")
        yaml.default_flow_style = True
        yaml.width = 4096
        import io
        buf = io.StringIO()
        yaml.dump(value, buf)
        return buf.getvalue().strip()
    except ImportError:
        import yaml as pyyaml
        return pyyaml.dump(value, default_flow_style=True, allow_unicode=True,
                           width=4096).strip()

# In _dump_yaml_item, replace:
#   dumped = json.dumps(value, ...)
# with:
#   dumped = _yaml_dump_flow(value)
```

修复后输出（YAML flow mapping）：

```yaml
cross_references: {related_topics: [5G, AI, 概念], same_sector: [000001.SZ-平安银行, 000002.SZ-万科A], same_theme: []}
provenance: {compiled_at: '2026-06-23T21:21:27+00:00', final_compile: llm, ..., workflow: wiki_manager.compile}
```

总是单行、无嵌套引号逃逸、标准的 YAML 格式可被 `yaml.safe_load()` 正确解析。

### 影响范围

不仅仅是 `cross_references` — 所有 dict 类型的 frontmatter 字段都受影响：

| 字段 | 受影响文件数 |
|---|---|
| `cross_references` (dict of lists) | ~2,838 文件 |
| `provenance` (nested dict) | ~1,800+ 文件 |
| 其他 dict 字段 | 少量 |

## 全量扫描结果（3,226 页面）

### YAML 损坏分布

| 错误类型 | 数量 | 根因 |
|----------|------|------|
| while scanning a simple key | 168 | provenance JSON 跨行 → column-1 的 `<!--` 触发 |
| while scanning a block scalar | 89 | body 以 `>` 开头，被误判为 block scalar 延续 |
| while scanning a quoted scalar | 13 | provenance JSON 中嵌套引号格式问题 |
| while scanning an alias | 4 | body 中 `**研究日期**` 被误认为 YAML anchor |
| while parsing a block mapping | 2 | 其他格式问题 |
| **总计** | **276** | |

### 引号风格统计

| 字段 | bare (无引号) | quoted (有引号) |
|------|-------------|-----------------|
| `status` | 198 | 1,741 |
| `confidence` | 191 | 1,740 |

3,226 个页面中大部分（~1,700+）使用引号风格，但也存在 198+ 个 bare 风格文件。

## 次要根因：缺少闭合 `---`

部分文件（如 `hermes-moa2-feasibility-2026-06-28.md`、`B05-AI工作流程.md`）缺少 frontmatter 的闭合 `---` 分隔符。Body 直接跟在 closing 字段后：

```
---
type: research
confidence: medium

# Hermes MoA 2.0 可行性评估报告
```

`split('---', 2)` 将第一个 `---` 之后的 `type: research...**报告**` 全部当作 frontmatter，导致 YAML 在 `**` 处报错 "while scanning an alias"。

## 修复验证命令

```python
import pathlib, yaml
MACWIKI = "~/.hermes/skills/rainevo/memory/macwiki"
bad = []
for f in pathlib.Path(MACWIKI).expanduser().rglob("*.md"):
    if "index.md" in f.name or "log.md" in f.name: continue
    try:
        content = f.read_text()
        parts = content.split("---", 2)
        if len(parts) < 3: continue
        yaml.safe_load(parts[1])
    except yaml.YAMLError:
        bad.append(str(f))
print(f"Remaining broken: {len(bad)}")
for b in bad[:10]:
    print(f"  {b}")
```
