# Hermes Skills 下 Python 模块的 Import 路径注意事项

~/.hermes/skills/ 下的 Python 代码运行在 Hermes 特殊环境中，import 行为与标准 Python 项目不同。

## Import 路径

`skills/` 目录由 Hermes 运行时加入 `sys.path`，不是标准 Python 包路径。这意味着：

- `from skills.rainevo.xxx import ...` 只从 `~/.hermes/` 目录下可解析
- 从 `$HOME` (`/Users/loyuruan`) 或其他目录运行 `python3 -c "from skills.rainevo.xxx import ..."` → `ModuleNotFoundError: No module named 'skills'`
- 模块内部应使用相对 import (`from .stage1_extract import Stage1Extractor`)
- 对外部 rainevo 模块的引用必须用 `from skills.rainevo.core.llm_config import call_llm`（绝对路径风格，从 ~/.hermes 解析）

## 运行测试

```bash
# ✅ 正确 — 从 ~/.hermes 运行
cd ~/.hermes && python3 -m pytest skills/rainevo/sag_retrieval/tests/ -v

# ❌ 错误 — 从其他目录运行会报 ModuleNotFoundError
python3 -m pytest ~/.hermes/skills/rainevo/sag_retrieval/tests/ -v
```

## python -m 执行

新增 Python 子包（如 `sag_retrieval/`）需添加 `__main__.py` 才能用 `python -m` 直接执行：

```python
# __main__.py
"""CLI entry point (python -m skills.rainevo.sag_retrieval)."""
from skills.rainevo.sag_retrieval.cli import main

if __name__ == "__main__":
    main()
```

否则 `python -m skills.rainevo.sag_retrieval` 报错：
```
No module named skills.rainevo.sag_retrieval.__main__;
'skills.rainevo.sag_retrieval' is a package and cannot be directly executed
```

## 验证步骤

创建新模块后运行三件套验证：

```bash
# 1. 模块可 import
cd ~/.hermes && python3 -c "from skills.rainevo.<module> import <entry_point>; print('import OK')"

# 2. CLI 可启动（有 __main__.py 时）
cd ~/.hermes && python3 -m skills.rainevo.<module> --help

# 3. 测试通过
cd ~/.hermes && python3 -m pytest skills/rainevo/<module>/tests/ -v
```
