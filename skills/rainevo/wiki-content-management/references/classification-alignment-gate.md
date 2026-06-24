# Classification Alignment Gate — index.md 与 yaml 一致性门禁

> 2026-06-24 实战记录：白虎审查因分类不一致回滚 7 个文件

## 背景

2026-06-24 白虎日常代码审查（commit `623df7b1`）检测到 `config/wiki_classification.yaml` 与 `macwiki/<domain>/index.md` 的编译板块列表不一致，导致 7 个 wiki_manager 核心文件被回滚：

- `config/wiki_classification.yaml`
- `compiler.py`、`normalizers.py`、`_shared.py`
- `ingest_news.py`、`cleanup_expired.py`、`collect_finance_wiki_sources.py`

## 当前差异

### Finance（index 15 类 vs yaml 13 类）

| index.md 编译板块 | yaml domain_categories | 差异 |
|---|---|---|
| 每日简报 | ❌ 缺失 | 需补 |
| 行业基本面研究 | ❌ 缺失 | 需补 |
| （其他 13 类） | ✅ 存在 | — |

### AI（index 11 类 vs yaml 13 类）

| index.md 编译板块 | yaml domain_categories | 差异 |
|---|---|---|
| 工作流程 | ❌ 缺失 | 需补 |
| sources | ✅ 存在但不在 index | 需移除（非 compiled 目录） |
| 朱雀研究 | ✅ 存在但不在 index | 需移除 |

## 门禁规则

任何修改 `config/wiki_classification.yaml` 或 `normalizers.py` 中分类逻辑的操作，必须满足：

1. `parse(macwiki/<domain>/index.md 编译板块) == domain_categories.<domain>` 完全一致
2. `category_rules` / `aliases` / `source_category_map` 不指向 index 外分类
3. 非法分类（如 `系统运维`）需 alias 到 index 内分类，不创建新目录
4. 通过分类一致性测试后，再走 `scripts/review_gate.sh`

## 验证脚本思路

```bash
# 检查 index 编译板块 == yaml domain_categories
python - <<'PY'
from pathlib import Path
import re, yaml

def parse_index_categories(index_path):
    content = Path(index_path).read_text(encoding='utf-8')
    # 提取 "## 编译板块" 后的 wiki 链接
    in_compiled = False
    cats = []
    for line in content.split('\n'):
        if line.strip().startswith('## 编译板块'):
            in_compiled = True
            continue
        if in_compiled:
            m = re.match(r'- \[\[.*?([^/]+)/\|', line)
            if m:
                cats.append(m.group(1).strip())
            elif line.strip().startswith('## ') and '编译板块' not in line:
                break
    return sorted(cats)

def parse_yaml_categories(yaml_path, domain):
    data = yaml.safe_load(Path(yaml_path).read_text(encoding='utf-8'))
    return sorted(data.get('domain_categories', {}).get(domain, []))

# finance
index_cats = parse_index_categories(
    'skills/rainevo/memory/macwiki/finance/index.md')
yaml_cats = parse_yaml_categories('config/wiki_classification.yaml', 'finance')
assert index_cats == yaml_cats, f"Finance mismatch!\n  index: {index_cats}\n  yaml:  {yaml_cats}"

# ai
index_cats = parse_index_categories(
    'skills/rainevo/memory/macwiki/ai/index.md')
yaml_cats = parse_yaml_categories('config/wiki_classification.yaml', 'ai')
assert index_cats == yaml_cats, f"AI mismatch!\n  index: {index_cats}\n  yaml:  {yaml_cats}"

print("ALL CATEGORIES CONSISTENT ✅")
PY
```

## 人话化 Brief（2026-06-24 朱雀产出摘要）

主公要求 wiki_manager 编译产出更自然（去机器腔），同时严格按 index 目录分类。朱雀研究产出的 5 步执行路径：

| 步 | 文件 | 改动 |
|---|---|---|
| 1 | `config/wiki_classification.yaml` | domain_categories 对齐 index；系统运维 alias 到 index 内分类 |
| 2 | `normalizers.py` | DEFAULT_RAINEVO_COMPILE_CONTEXT 路径修正；_resolve_category 加 allow-list |
| 3 | `prompts/finance.md`、`prompts/ai.md` | 追加人话化要求（短句、先结论后依据） |
| 4 | 新增测试 | index vs yaml 一致性、分类 allow-list、路径合法性 |
| 5 | 验证 | pytest + plan-only dry-run + review_gate.sh |

完整研究输出：2026-06-24 session (proc_1d8a6435f659)。

## 不可逆影响

- 不再允许写入 index 外 compiled 分类目录
- `系统运维` 类 raw 通过 alias 映射，不创建 `finance/系统运维/` 目录
- 人话化 prompt 只改 prompt 模板，不改后处理正则（避免误改事实）
