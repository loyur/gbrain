# no_agent 子脚本指向过期路径（假绿模式）

## 模式定义

no_agent cron wrapper 中嵌入了多个子脚本（Python/bash），这些子脚本因数据源路径迁移而指向不存在的路径，但仍然退出码 0。wrapper 因此报告 "ok"，但实际无任何产出。

## 核心特征

- **exit code**: 0（假绿）
- **wrapper 日志**: 非空（子脚本错误被重定向到 run_log），但 cron output 报告 "ok"
- **cron 健康检查**: 显示"最近写入较早，可能停滞"——但这个停滞不是数据不进来，而是归档管道已断
- **系统运行正常**: 其他 cron 任务正常运行，底层数据持续产生

## 诊断步骤

### 1. 发现停滞信号

cron 健康检查（如 `rainevo-provider-full-check`）报告某类型页面（如 `hermes-session`）最后写入日期较早。

### 2. 确认 wrapper 是否在执行

```bash
# 检查 wrapper 日志（脚本内 redirect 的目标）
cat ~/.hermes/logs/<script_name>_cron.log
```

日志非空 ≠ 任务成功。检查子脚本的输出内容而非仅 shell rc。

### 3. 逐个验证子脚本的输出

从日志中找到每个子脚本的输出段。常见信号：
- `WARN missing sessions index: /path/...` — 路径不存在
- `candidates=0` — 扫描了 0 条数据
- `skipped: true` — 所有 agent 都被跳过
- `Error: ... file not found` — 明确路径错误

### 4. 验证数据源路径是否存在

```bash
# 检查子脚本引用的路径
ls -la ~/.hermes/agents/*/sessions/ 2>&1
ls -la ~/.hermes/sessions/sessions.json 2>&1
```

如果旧路径不存在而新路径存在 → 存储迁移后脚本未更新。

### 5. 检查当前数据存储位置

新 Hermes 引擎的会话存储位置：
- `~/.hermes/sessions/sessions.json` — 会话元数据（扁平 dict，key 格式 `agent:main:feishu:dm:...`）
- `~/.hermes/sessions.db` — 会话全文 SQLite
- `session_search` MCP 工具可直接查询

## 2026-06-29 实战案例：session-archive-weekly

### 症状

`rainevo-provider-full-check` cron 报告 hermes-session 页面最后写入 2026-06-24（5 天前），标记为"可能停滞"。

### 诊断链路

1. `cronjob action=list` → `session-archive-weekly-wed-sat-0630` last_status=ok（2026-06-27）
2. `ls -lt ~/.hermes/logs/session_archive/` → 25KB cron 日志
3. `cat logs/session_archive/session_archive_weekly_cron.log` → 发现错误和警告
4. 识别两个子脚本的失败模式：
   - `compact_session.py`: `CompactError: main main session file not found: /Users/loyuruan/.hermes/agents/main/sessions/c32be646-...jsonl`
   - `session_archive_weekly.py`: `candidates=0`，因为它读 `agents/<name>/sessions/sessions.json`（路径不存在）

### 根因

Hermes 引擎升级后会话存储从 `agents/*/sessions/*.jsonl` 迁移到 `~/.hermes/sessions/sessions.json` + `sessions.db`。归档脚本未更新，自 2026-06-15 起静默失效。

### 修复方向（待主公决策）

| 选项 | 方法 | 复杂度 |
|---|---|---|
| A | 更新 `compact_session.py` + `session_archive_weekly.py` 读取新存储路径 | L3（朱雀+青龙） |
| B | 更新监控检查，停用归档（会话已通过 `session_search` 可查） | L1（大象直改） |
| C | 都做 | L3 |

## 相关 pitfall

- `cron-agent-turn-false-green.md` — LLM 驱动的 agent 假绿（不同模式）
- `no-agent-silent-vs-noise.md` — no_agent 静默退出与噪声的区别
