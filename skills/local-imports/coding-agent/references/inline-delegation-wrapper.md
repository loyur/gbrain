# 内联委托包装器（删除薄层，调用点直调底层函数）

## 适用场景

- 包装器函数仅为 1:1 委托转发（无额外逻辑），作为层级可以安全删除
- 包装器在调用时注入 keyword-only 参数（`record_compiled_state=`, `wait_inter_file=`, `content_hash=`, `process_raw_file=` 等）
- 可能有 monkey-patch（`module.call_with_fallback = local_fn`）随包装器一起删除
- 包装器被同模块内部 + 外部模块导入使用

## 与 `remove-legacy-code-path.md` 的区别

| 策略 | 包装器 | 调用方 | 适用场景 |
|------|--------|--------|---------|
| 保留薄包装器 | 改写为委托新函数 | 无需修改 | 旧函数被多处外部导入，回归风险高 |
| **内联删除** | **整块删除** | **全部更新为直调底层函数** | 包装器只有内部调用 + 极少数可控外部导入 |

## 步骤

### 1. 确认包装器内容

读取包装器函数体，识别：
- 委托的目标函数名（可能通过 `as` 别名导入）
- 包装器注入的 keyword-only 参数
- 包装器内的 monkey-patch（`module.attr = fn`）

```python
# 包装器示例
def _process_stock_raw_group(raw_paths, config, ..., system_context=""):
    _stock_merge_module.call_with_fallback = _call_with_configured_llm  # monkey-patch
    return _stock_process_stock_raw_group(                              # ↓ 底层函数
        raw_paths, config, ..., system_context,
        content_hash=_content_hash,                   # ← 注入的 keyword-only args
        record_compiled_state=_record_compiled_state,
        process_raw_file=_process_raw_file,
        wait_inter_file=_wait_inter_file,
    )
```

### 2. 查找所有调用点

```bash
# 同文件内引用
grep -n 'wrapper_function_name' compiler.py

# 被其他文件导入
grep -rn 'wrapper_function_name' path/to/module/
```

关注的点：
- `partial()` 中作为 callable
- `_run_with_thread_timeout(seconds, func, ...)` 中作为 callable
- 直接函数调用
- 通过 `from .module import wrapper_name` 导入

### 3. 分析调用模式

每个调用点有不同的传递方式，需要匹配：

| 传递方式 | 替换方式 |
|---------|---------|
| `partial(wrapper, ...)` | 改为 `partial(underlying, ..., kw_arg=val)` — 在 partial 字典里补上之前由包装器注入的 kw arg |
| `_run_with_thread_timeout(sec, wrapper, arg, ..., kw=val)` | 改为 `_run_with_thread_timeout(sec, underlying, arg, ..., kw=val, extra_kw=extra_val)` — 在调用末尾追加 kw arg |
| 直接 `wrapper(args, ...)` | 改为 `underlying(args, ..., kw_arg=val)` |
| 外部导入 `from .mod import wrapper` | 改为 `from .other_mod import underlying as alias` |

### 4. 处理 monkey-patch

包装器内的 monkey-patch（如 `_batch_module.call_with_fallback = _call_with_configured_llm`）需要判断：

- **这些 monkey-patch 是死代码吗？** 如果包装器是唯一设置这些属性的人，且被调用的底层函数已经能正常工作（例如底层函数有自己的 `call_with_fallback` 默认值或 fallback 逻辑），patch 可以安全删除。
- **需要迁移吗？** 如果确实需要，在调用点之前或初始化阶段设置一次。

### 5. 删除包装器定义

```diff
- def _process_stock_raw_group(...):
-     ...
-     return _stock_process_stock_raw_group(
-         ...,
-         content_hash=...,
-         record_compiled_state=...,
-         ...
-     )

  def compile_domain(...):
```

### 6. 更新 import 的模块名（如适用）

如果底层函数通过 `as` 别名导入（`from .batch import _process_raw_file as _batch_process_raw_file`），别名已在编译器中可用，无需新增 import。

如果外部模块从 `compiler` 导入包装器，需要改为从底层模块导入：

```python
# ❌ 原导入
from skills.rainevo.wiki_manager.compiler import _process_stock_raw_group

# ✅ 改为
from skills.rainevo.wiki_manager.stock_merge import _process_stock_raw_group as _stock_process_stock_raw_group
from skills.rainevo.wiki_manager.batch import _process_raw_file as _batch_process_raw_file
```

### 7. 验证

| 验证 | 命令 |
|------|------|
| 同文件 import 不崩溃 | `python3 -c "from module import compile_domain; print('OK')"` |
| 外部导入模块正常 | `python3 -c "import external_importer; print('OK')"` |
| 语法检查 | `python3 -m py_compile compiler.py` |
| 老包装器名不再存在 | `grep 'def wrapper_name' compiler.py` → 无结果 |

## 常见陷阱

### 关键字参数传递

包装器常将 keyword-only 参数包装在 `record_compiled_state=_record_compiled_state` 形式中。底层函数签名可能将部分参数声明为 `*` 后的 keyword-only。在 `partial()` 或直接调用中必须显式传入这些参数，不能依赖位置。

### 自引用

如果包装器内部委托时传入了 `process_raw_file=_process_raw_file`（即包装器自己作为回调参数），删除包装器后就要改为 `process_raw_file=_batch_process_raw_file`（指向底层函数）。避免循环依赖。

### 外部导入者数量

查找 `grep -rn "from.*compiler import.*wrapper_name"` — 每个外部导入者都需要更新 import 和调用签名。常见的外部进口形式：

```python
# 从 compiler 导入包装器
from skills.rainevo.wiki_manager.compiler import (
    _process_stock_raw_group,  # ← 需改为从 stock_merge 直接导入
    ...,
)
```

### 参数缺失导致运行时 TypeError

最危险的陷阱：包装器添加了 keyword-only 参数但调用方没有注意识到。替换后底层函数直接收到这些参数——必须确保每个调用点都加上。在 `partial()` 中尤为隐蔽，因为 partial 不会在构造时报错，只在调用时报错。
