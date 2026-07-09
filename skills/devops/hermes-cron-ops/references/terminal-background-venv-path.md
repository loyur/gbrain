# Terminal Background Process Venv Path Pitfall

> **适用场景**：`terminal(background=true)` 运行 Python 脚本时 ModuleNotFoundError，但 foreground `python3 -c "import X"` 正常。

## 症状

```
# Foreground 终端（走 venv）—— 正常
$ python3 -c "import pytesseract"
OK

# Background process——失败
terminal(background=true, command="python3 -c 'import pytesseract'")
→ ModuleNotFoundError: No module named 'pytesseract'
exit code 1
```

## 根因

Hermes `terminal()` 的 foreground 和 background 模式可能使用不同的 shell 环境：

| 模式 | 环境来源 | 风险 |
|------|----------|------|
| **foreground**（默认） | 加载当前会话环境变量（含 PATH、venv shim） | 低——PATH 中的 venv 链接有效 |
| **background** (`background=true`) | 启动新的 shell 子进程，**不加载 venv activate / .zshrc** | **高**——PATH 指向系统默认 Python，不含 venv |

当前环境的 `python3` 是通过 Hermes venv shim 链接到 SupremeFormless venv 的：

```
$ which python3
/Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/python3
$ ls -la $(which python3)
lrwxr-xr-x ... /Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/python3
  -> /Library/Developer/CommandLineTools/usr/bin/python3
```

Foreground 下 PATH 包含 venv 的 `bin/` 目录，因此 `python3` 解析到 venv symlink。Background 下 PATH 不包含 venv，因此解析到系统 Python（无 pytesseract、pymupdf 等）。

## 修复

### 方案 A（推荐）：用绝对 venv 路径

```python
# ❌ 失败
terminal(background=true, command="python3 -c 'import pytesseract'")

# ✅ 成功
terminal(background=true, 
         command="/Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/python3 -c 'import pytesseract'")
```

查当前 venv 绝对路径：
```bash
python3 -c "import sys; print(sys.executable)"
```

### 方案 B：手动 source venv

```python
terminal(background=true, 
         command="source /Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/activate && python3 -c 'import pytesseract'")
```

### 方案 C（cron wrapper 模式）：脚本内写死 venv 路径

参考 `hermes-cron-ops` skill 的 no_agent wrapper 模板，在 `scripts/cron/no_agent/` 中写死：
```bash
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python /path/to/script.py
```

## 验证

```bash
# 1. 当前 foreground python3 的真实路径
ls -la $(which python3)
# 看到 symlink 链 → 确认是 venv

# 2. 查所有可用 venv
ls /Users/loyuruan/.hermes/venvs/
# 目前有: SupremeFormless, no-agent-runtime

# 3. 确认 background 行为
python3 -c "import sys; print(sys.executable)"  # 记录 foreground 路径
# 然后在 background 脚本第一行加入：
python3 -c "import sys; print(sys.executable)"  # 对比
```

## 适用范围

| 场景 | 影响 | 处理 |
|------|------|------|
| OCR 长任务（200+ 页扫描件） | ❌ high——必须 pytesseract/pymupdf | 绝对路径 |
| cron no_agent wrapper | ✅ 已有模板正确 | 保持现状 |
| delegate_task subagent | ✅ subagent 新会话独立 venv | 不影响 |
| `hermes --profile` chat | ✅ profile 自建 venv | 不影响 |

## 实战案例（2026-07-08：211 页扫描 PDF OCR）

- 首次尝试：`terminal(background=true, command="python3 -c '...'")` → ModuleNotFoundError
- 第二次：安装了 pytesseract 但后台仍失败（装了 foreground venv，background 不用该 venv）
- 第三次：用绝对路径 `/Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/python3` → 成功
- 耗时：211 页 × tesseract OCR ≈ 10-15 min（CPU-bound，dpi=200）
