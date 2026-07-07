# 安全移除遗留代码路径

## 适用场景

- 需要删除一个 deprecated/legacy 函数或代码路径，但保留外部调用兼容性
- 旧函数被多个地方导入（`from module import main`）
- 旧路径有专门的测试需要处理
- 需要同时添加 `if __name__ == "__main__"` 入口点

## 通用模式

### 1. 保持函数名作为薄包装器

不要删除函数名——将其重写为调用新代码的薄包装器：

```python
# ❌ 不要直接删除函数——会破坏所有 import it 的地方
# ✅ 保留函数签名，内部委托给新代码

def main(argv: list[str] | None = None) -> int:
    """Thin wrapper: parse args and delegate to new implementation."""
    args = parse_args(argv)
    # Force the new behavior; legacy path was removed.
    if not args.old_flag:
        args.old_flag = "new-default-value"
    return main_batched(args)
```

**为什么**：`core.py`、`scripts/*.py`、cron 调度等地方可能通过 `from .daily_info_compile import main` 导入。保留函数名避免一次性修改所有调用方，降低回归风险。

### 2. 添加 `if __name__ == "__main__"` 入口

如果模块缺少 `__main__` 入口，同步补上：

```python
if __name__ == "__main__":
    sys.exit(main())
```

### 3. 自引入陷阱

**不要**在同一个模块内写 `from .module import new_func`：

```python
# ❌ 自引入 —— 运行时：
#   Python 会尝试 import 自己，导致循环 ImportError 或意外行为
def main(argv):
    from .daily_info_compile import main_batched  # BAD: same module!

# ✅ 直接调用 —— 同模块内直接引用函数名即可
def main(argv):
    return main_batched(parse_args(argv))  # OK: main_batched is in this module
```

### 4. 更新针对已删除路径的测试

如果旧路径有**专门的测试**（regression tests for bugs only present in the old path），必须更新：

```python
# ❌ 原来测试的是已删除的旧路径行为（如 preserve_append_sections 的 bug）
# ✅ 改为验证包装器正确委托到新路径，或直接删除该测试（bug 不再存在）

def test_main_delegates_to_main_batched(tmp_path, monkeypatch):
    # 验证：main() 强制走新路径后，空日数据返回 0 不崩溃
    # 不再 mock compile_with_llm，因为 bug 已随旧代码删除
    assert mod.main() == 0
```

**判断原则**：
- 测试的 bug 只存在于旧路径中？→ 测试的 bug 条件随删掉的代码消失了，测试必须简化/重写
- 测试了公共契约行为？→ 保留并验证新路径同样满足
- 测试了边界条件？→ 如果新路径有相同边界，保留；否则废弃

### 5. 验证清单

| 验证 | 命令 |
|------|------|
| 函数仍可导入 | `python3 -c "from module import main"` |
| 旧调用方不受影响 | `python3 scripts/old_caller.py --dry-run` |
| 新入口可运行 | `python3 module.py --help` |
| 全部测试通过 | `pytest tests/test_module.py -v` |
| 语法检查 | `python3 -m py_compile module.py` |

### 6. 典型文件变更集

```
M  module.py          # 旧函数体 → 薄包装器 + __main__ 入口
M  tests/test_*.py    # 旧路径专用测试更新/废弃
  (core.py)           # ⚠️ 无需修改 —— import main 仍然有效
  (scripts/*.py)      # ⚠️ 无需修改 —— 仍能 import main()
```
