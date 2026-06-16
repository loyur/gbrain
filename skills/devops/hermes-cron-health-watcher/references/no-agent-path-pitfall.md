# no_agent Cron Wrapper 相对路径陷阱

## 错误症状

cron job 报告 `exit_code=2`，error log 显示：

```
Python: can't open file '/Users/.../.hermes/scripts/cron/no_agent/scripts/crawlers/xxx.py': [Errno 2] No such file or directory
```

注意路径中重复了 `scripts/cron/no_agent/` → 说明相对路径被错误解析。

## 根因

Hermes cron no_agent runner 执行 `.sh` wrapper 时，工作目录（cwd）在 `scripts/cron/no_agent/`，不是 `~/.hermes`。

脚本假设 cwd=HERMES_HOME 并使用相对路径：
```bash
python3 scripts/crawlers/github_ai_hotspots.py
# 实际解析为: scripts/cron/no_agent/scripts/crawlers/github_ai_hotspots.py
```

## 修复

在 python 调用前加 `cd "$HERMES_HOME"`（wrapper 头部已有该变量）：

```bash
# BEFORE
PATH="..." python3 scripts/crawlers/github_ai_hotspots.py >"$run_log" 2>&1

# AFTER
cd "$HERMES_HOME" && PATH="..." python3 scripts/crawlers/github_ai_hotspots.py >"$run_log" 2>&1
```

## 受影响的脚本

所有 no_agent wrapper 中使用 `python3 scripts/crawlers/xxx.py`（或类似 `scripts/` 下相对路径的调用）均需加 `cd`。

可以用以下命令查找：
```bash
grep -rn 'python3 scripts/' ~/.hermes/scripts/cron/no_agent/*.sh
```

## 补跑验证

修复后手动执行一次 wrapper：
```bash
bash ~/.hermes/scripts/cron/no_agent/<job_name>.sh
```

验证：
1. exit code = 0
2. log 目录（`~/.hermes/logs/cron/no_agent/`）下新生成了带时间戳的 `.log`，内容以 `{"ok": true, ...}` 结尾
3. 目标数据文件（compiled/ + raw/）已更新
