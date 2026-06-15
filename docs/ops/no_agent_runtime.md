# no_agent Runtime — 标准运行时与运维手册

## 背景

2026-06-15 12:25 每日信息汇总-中午 cron 失败（`ModuleNotFoundError: No module named 'psycopg'`）。根因是 `/Users/loyuruan/hermes-agent/venv` 在 08:45 成功后被重建/修补但漏业务依赖。11 个 no_agent wrapper 通过 `/usr/bin/env python3` 经 PATH 解析到 Hermes CLI 自身 venv，业务子进程再用 `sys.executable` 透传——形成"业务 cron 隐式依赖 Hermes CLI venv"的脆弱结构。

## 标准 runtime

`~/.hermes/venvs/no-agent-runtime`（Python 3.11，与 hermes-agent 一致）

依赖锁定在 `~/.hermes/scripts/no_agent_runtime_requirements.txt`（git tracked）。

## 如何新增依赖

```bash
~/.hermes/venvs/no-agent-runtime/bin/python -m pip install <package>
~/.hermes/venvs/no-agent-runtime/bin/python -m pip freeze > ~/.hermes/scripts/no_agent_runtime_requirements.txt
cd ~/.hermes && git add scripts/no_agent_runtime_requirements.txt && git commit -m "deps(no_agent): add <package>"
```

## 如何新增 no_agent wrapper

```bash
# 1. 写 wrapper，python interpreter 写绝对路径：
NEW_PY="$HOME/.hermes/venvs/no-agent-runtime/bin/python"
cd "$HOME/.hermes" && $NEW_PY scripts/<your_script>.py --arg1 val1

# 2. 加 jobs.json + wrapper L6 SHA 同步（同 Phase 0-2 脚本模式）
# 3. 跑 cron consistency checker
# 4. 等待下一个自然窗口验证
```

## UTF-8 输出约束

Wrapper 只要会输出中文、emoji 或第三方脚本日志，必须在外层和 heredoc 命令里固定 UTF-8：

```bash
export LANG="${LANG:-en_US.UTF-8}"
export LC_ALL="${LC_ALL:-en_US.UTF-8}"
export PYTHONIOENCODING="${PYTHONIOENCODING:-utf-8:replace}"
```

不要把 `PYTHONIOENCODING` 设成 GBK；cron runner 按 UTF-8 解码脚本 stdout，GBK 字节会让 no-agent 任务在业务脚本结束后仍被标为 `Script execution failed: 'utf-8' codec can't decode...`。

## command_sha256 同步流程

每次改 wrapper：
1. patch 后 `shasum -a 256 wrapper.sh`
2. wrapper L6 `COMMAND_SHA256='<new>'` 设为 jobs.json `payload.command_sha256`（**注意**：实际 wrapper SHA ≠ L6，因为 L6 计入内容；接受这个差异，per Pitfall 33 dead metadata 不影响）
3. `python3 -c "import json; ..."` 同步 jobs.json
4. 跑 `check_hermes_cron_consistency.sh` 验证 L6 = jobs.json 一致

## smoke test

```bash
~/.hermes/venvs/no-agent-runtime/bin/python ~/.hermes/scripts/no_agent_preflight.py
~/.hermes/scripts/check_hermes_cron_consistency.sh
```

## 回滚

```bash
# 单 wrapper 回滚
cp ~/.hermes/reports/no-agent-runtime-phase-3-5-backups/<timestamp>/<wrapper>.sh.bak ~/.hermes/scripts/cron/no_agent/<wrapper>.sh

# jobs.json 回滚
cp ~/.hermes/reports/no-agent-runtime-phase-3-5-backups/<timestamp>/jobs.json.bak ~/.hermes/cron/jobs.json
```

## 监控

- `check_hermes_cron_consistency.sh` 每周日 09:00 跑（job_id=hermes-cron-consistency-weekly）
- Phase 3-5 完成后建议扩展该 checker 增加 "no_agent runtime path 解析" 检查

## 禁止事项

- ❌ 不要让 no_agent wrapper 用 `/usr/bin/env python3` 隐式解析
- ❌ 不要往 `/Users/loyuruan/hermes-agent/venv` 装业务依赖
- ❌ 不要直接改 `~/.hermes/scripts/cron/no_agent/<wrapper>.sh` 不跑 consistency checker
- ❌ 不要补跑任何 cron（让自然窗口验证）
