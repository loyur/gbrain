# Cron No-Agent Python Dependency Failure — Diagnosis & Fix

> 2026-06-13 案例：每日信息汇总-12:25 中午窗口修复后二次失败

## 场景

no_agent cron script 修复了脚本命令（改为正确的 entry point）后重跑，依然报错。日志显示 `ModuleNotFoundError`。

## 症状

```
ModuleNotFoundError: No module named 'psycopg'
```

Hermes venv 缺少脚本需要的 Python 依赖包。

## 诊断流程

```bash
# 1. 查最近的 no_agent 日志
ls -lt ~/.hermes/logs/cron/no_agent/<job-id>_*.log | head -3

# 2. 看最新日志内容
cat ~/.hermes/logs/cron/no_agent/<job-id>_<latest>.log

# 3. 确认日志路径 — error log 显示脚本调用的 Python 路径
# 日志中 command 数组的第一项就是 python 解释器路径
# 案例: ["/Users/loyuruan/hermes-agent/venv/bin/python3", ...]

# 4. 确认依赖缺失
/Users/loyuruan/hermes-agent/venv/bin/python3 -c "import <missing_module>" 2>&1
# ModuleNotFoundError: No module named '<missing_module>'
```

## 修复

### 步骤 1：安装 pip（如缺失）

Hermes venv 可能没装 pip，用 `ensurepip` 安装：

```bash
/Users/loyuruan/hermes-agent/venv/bin/python3 -m ensurepip --default-pip
```

### 步骤 2：安装缺失依赖

```bash
/Users/loyuruan/hermes-agent/venv/bin/pip install <package_name>
```

### 步骤 3：验证

```bash
/Users/loyuruan/hermes-agent/venv/bin/python3 -c "import <package_name>; print('OK:', <package_name>.__version__)"
```

### 步骤 4：触发重跑

```bash
cronjob(action='run', job_id='<job-id>')
```

### 步骤 5：检查重跑结果

等待脚本执行（管道脚本可能需要几十秒到几分钟），查看最新日志：

```bash
ls -lt ~/.hermes/logs/cron/no_agent/<job-id>_*.log | head -1
cat ~/.hermes/logs/cron/no_agent/<job-id>_<newest>.log
```

成功标志：日志 JSON 中 `"ok": true`，所有 steps 的 `"ok": true`。

## 注意事项

- Hermes venv 路径：`/Users/loyuruan/hermes-agent/venv/`
- 系统 `pip3` 可能有该包，但 Hermes venv 没有（两套 Python 环境独立）
- 不需要重新启动 gateway 或任何服务
- 这是环境配置问题，不是脚本逻辑 bug
- 如果 `ensurepip` 报 SSL 错误，检查 Hermes venv 所在环境是否有 HTTPS 代理 / 网络出口
