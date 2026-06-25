# Venv 瞬态 Import 失败

模块已安装在 venv 中，但 Python 瞬态 `ModuleNotFoundError` 的诊断与修复模式。

## 症状

no_agent cron 脚本报：

```
ModuleNotFoundError: No module named '<package>'
```

但手动验证模块存在且可导入：

```bash
/path/to/venv/bin/python3 -c "import <package>; print(__version__)"
# 正常输出版本号
```

- `exit_code=1`
- **stderr 无其他错误**（只有 `ModuleNotFoundError` 一行 traceback）
- **手动重跑即可成功**（瞬态，不一定能复现）

## 与已有模式的鉴别

| 模式 | 模块状态 | 错误特征 | 复现性 |
|---|---|---|---|
| **本模式: 瞬态导入失败** | venv 正常、模块存在 | `ModuleNotFoundError` + 重跑即好 | **不**稳定 |
| orphan-shim-import 失败 | 模块**被删除/迁移**，stub 指向不存在路径 | `from <不存在> import` | **稳定**复现 |
| venv 损坏/未安装 | venv 中无该包 | `pip list` 无该包 | **稳定**复现 |
| PYTHONPATH 错误 | import 路径不在 sys.path | 同稳定复现 | **稳定**复现 |

## 可能根因

1. **Stale `__pycache__` 冲突** — `.pyc` 文件版本与当前 `.py` 不匹配，Python 尝试加载时失败
2. **并发 pip 操作** — 另一个进程恰好在修改 site-packages（pip install/uninstall）
3. **文件系统瞬态** — macOS 文件系统缓存/同步瞬时不一致

## 修复方案

### 1. 清理 stale `__pycache__`（首选，低风险）

```bash
find /path/to/venv/lib/python*/site-packages/<package> -name "__pycache__" -type d -exec rm -rf {} +
```

同时清理业务模块的 `__pycache__`：

```bash
find /path/to/project/skills/<module> -name "__pycache__" -type d -exec rm -rf {} +
```

### 2. Shell 脚本加入重试逻辑（根治，推荐）

在调用 Python 命令的外层 shell 中加入重试循环，应对瞬态失败：

```bash
# 重试逻辑：应对瞬态导入失败（如 pyc 冲突、并发 pip 操作）
MAX_RETRIES=3
RETRY_DELAY=10
status=0

for attempt in $(seq 1 "$MAX_RETRIES"); do
    echo "[$(date -Iseconds)] sync: starting (attempt $attempt/$MAX_RETRIES)" | tee -a "$LOG_FILE"

    if "$PYTHON" -m <module> <args> 2>>"$LOG_FILE" | tee -a "$LOG_FILE"; then
        status=0
        break
    else
        exit_code=$?
        echo "[$(date -Iseconds)] sync: attempt $attempt failed (exit=$exit_code)" | tee -a "$LOG_FILE"
        if [ "$attempt" -lt "$MAX_RETRIES" ]; then
            sleep "$RETRY_DELAY"
        else
            echo "[$(date -Iseconds)] sync: FAILED after $MAX_RETRIES attempts" | tee -a "$LOG_FILE"
            status=1
        fi
    fi
done

echo "[$(date -Iseconds)] sync: done status=$status" | tee -a "$LOG_FILE"
exit "$status"
```

**关键参数说明**：
- `MAX_RETRIES=3` — 最多重试 3 次
- `RETRY_DELAY=10` — 每次间隔 10 秒（给文件系统/venv 恢复时间）
- 不写 `while` 循环 — 用 `for` 确保有限次数
- **7 行 `[$(date -Iseconds)]` 日志** — 每步留时间戳，方便事后审计

### 3. 验证

```bash
# 清理 pycache 后
cd /workspace && /path/to/venv/bin/python3 -c "import <package>; print('OK')"

# 模拟失败路径（注入 false）
bash <wrapper>  # 正常跑 → exit 0

# 确认 cron output silent（成功）
cat ~/.hermes/cron/output/<job_id>/<newest>.md
# 期望: silent (empty output) 或 status=ok
```

## 实战案例（2026-06-25 rainevo-sync-stock-themes）

| 项 | 值 |
|---|---|
| cron job_id | `3af2012c1e87` |
| 脚本 | `scripts/cron/rainevo_sync_stock_themes.sh` → `skills/rainevo/cron/sync_stock_themes.sh` |
| 失败 | `ModuleNotFoundError: No module named 'tushare'` |
| venv 路径 | `skills/SupremeFormless/venv/bin/python3` |
| tushare 版本 | 1.4.29（安装正常） |
| 手动验证 | `python3 -c "import tushare; print(tushare.__version__)"` → 1.4.29 ✅ |
| 修法 | 清理 pycache + 加入 3×10s 重试循环 |
| 补偿运行 | `sync-themes --apply` → 2759 股覆盖 · 96.8% · 0 错误 ✅ |
