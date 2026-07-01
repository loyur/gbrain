# AgentTurn Stale Stream Kill → [Errno 32] Broken pipe

> 2026-06-30 实战：cron-heal-watcher (job_id: 4ea7577b)

## 症状

cron 报 `last_status=error`，`last_error` 含 `RuntimeError: [Errno 32] Broken pipe`。
output 文件大小 `6234` 字节（= prompt 模板大小，无 agent 分析内容）。
`last_status` 在 agentTurn job（非 no_agent）上反复出现。

## 🎯 关键认知：gateway 进程缓存陷阱（2026-07-01 实战发现）

### 问题

即使 `.py` 文件已更新、`.pyc` 已删除、`config.yaml` 已写入 `stale_timeout_seconds: 600`，cron-heal-watcher 仍然失败，agent.log 显示 `threshold 300s` 而非 `600s`。

### 根因

**两重缓存叠加，任何一个都可能让你的修复不生效：**

#### 缓存 1：Python 模块缓存（代码变更）

Gateway 进程 `KeepAlive=true`，自 2026-06-28 18:08 以来未重启（PID 76316）。Python `import` 机制在进程启动时加载 `chat_completion_helpers.py`，后续 `.py` 文件更新不影响已加载的模块。即使 `.pyc` 是最新的，当前进程的内存中仍是旧版本。

**诊断**：`ps -o pid,lstart,etime -p $(pgrep -f 'hermes.*gateway')` 检查 gateway 启动时间。如果早于最新代码 commit 时间 → 代码改动未加载。

#### 缓存 2：`load_config_readonly` 进程内 config 缓存（配置变更）

`hermes_cli/config.py` 的 `load_config_readonly()` 调用 `_load_config_impl(want_deepcopy=False)`，该函数返回**进程内缓存的 config dict**（不是每次从磁盘读取）。因此 `config.yaml` 写入 `stale_timeout_seconds: 600` 后，gateway 进程中正在运行的 cron scheduler 看不到这个新字段。

**诊断**：
```bash
/Users/loyuruan/hermes-agent/venv/bin/python3 -c "
import sys; sys.path.insert(0, '/Users/loyuruan/hermes-agent')
from hermes_cli.timeouts import get_provider_stale_timeout
print(get_provider_stale_timeout('opencode-go', 'deepseek-v4-flash'))
"
```
如果在新终端中返回 600.0 但 agent.log 仍显示旧阈值 → 缓存未刷新。

### 修复

**必须重启 gateway 进程**，同时消除两个缓存：

```bash
# 方案 1：launchctl kickstart
launchctl kickstart -k gui/501/ai.hermes.gateway

# 方案 2：hermes CLI
hermes gateway restart
```

重启后验证：
1. 再次运行 `get_provider_stale_timeout` 验证（新终端）
2. 下一次 cron 调度窗口检查 agent.log：`threshold 600s` ✓
3. cron 输出文件大小 > 7000 byte 且无 `## Error` 段

### 实战验证（2026-07-01 18:00 vs 18:49）

| 时间 | Job | Context | Threshold | config.yaml 有 600s? | 结果 |
|---|---|---|---|---|---|
| 18:00 | cron-heal-watcher (agentTurn) | ~14.8k | 300s | ❌ (18:19 才写入) | Broken pipe |
| 18:49 | `cron_44239524` (agentTurn) | ~52.5k | **600s** | ✅ | 通过（虽慢但没断） |

旁证：18:49 的另一个 cron job 用 `threshold 600s` 成功运行，说明只要 config 被正确读取，600s 足够覆盖 deepseek-v4-flash 的 TTFB。

### 预防

在 `hermes-cron-health-watcher` 巡检中增加一项检查：
```bash
# 检查 gateway uptime 是否 > 1 天，且 config.yaml 最近有更新
GATEWAY_START=$(ps -o lstart -p $(pgrep -f 'hermes.*gateway run') 2>/dev/null | tail -1)
CONFIG_MTIME=$(stat -f "%Sm" ~/.hermes/config.yaml)
# 如果 gateway 启动早于 config 修改时间 → 提示重启
```


| 特征 | 本模式 | no_agent 陷阱 |
|---|---|---|
| job 类型 | agentTurn | no_agent |
| exit code | 1 (RuntimeError) | 2 / -9 / 127 等 |
| output 内容 | 只有 prompt + error 段 | 各种 shell 错误 |
| 文件大小模式 | 6234 字节（稳定=纯 prompt） | 大小各异 |

## 根因

不是管道的 EPIPE 语义错误，而是 **Hermes Agent 内部 stale stream 检测器在 180s 未收到任何 LLM chunk 后主动 kill 连接**，流读取线程随之报告 `[Errno 32] Broken pipe`。

**⚠️ 关键认知：prompt 会持续膨胀。** cron-heal-watcher 加载全部 MCP tool 注册信息，每次添加新 tool/skill 都会增加 context。截至 2026-06-30 已从 ~44k 膨胀至 ~92k tokens（~138 MCP tools）。这不是一次性能修好的问题，需要随系统扩展持续监控。

### 历史时刻线

| 时间 | Context | 阈值 | 结果 |
|---|---|---|---|
| 06:03 巡检 | ~44k | 180s（默认） | Broken pipe |
| 13:12 fix `141dda72b` | — | 40k→240s / 20k→210s | — |
| 12:03/18:05 巡检 | **~92k** | 240s（40k 档） | 仍 Broken pipe（240s 不够） |
| 18:xx fix `b8bdbdaa1` | — | 80k→300s | — |
| 后续 | 可能继续增长 | 80k 档已接近无余量 | 可能需要 60k→300s

## 诊断

### 1. 验证是 stale stream kill

从 agent.log 搜索目标 job 对应时间点：

```text
YYYY-MM-DD HH:MM:SS WARNING → Stream stale for 180s (threshold 180s)
                              — no chunks received.
                              model=<model-name>
                              context=~<N> tokens.
                              Killing connection.
YYYY-MM-DD HH:MM:SS INFO    → OpenAI client aborted
                              (stale_stream_kill, ...)
YYYY-MM-DD HH:MM:SS INFO    → Streaming failed before delivery:
                              [Errno 32] Broken pipe
YYYY-MM-DD HH:MM:SS ERROR   → API call failed after 1 retries.
                              [Errno 32] Broken pipe
```

### 2. 确认 context 大小

从 agent.log 提取 `context=~N tokens` 字段。若 N >= 40_000 则大概率命中 stale 阈值缺口。

**关键陷阱**：即使 context 只有 ~14.8k tokens，仍可能 TTFB > 300s（2026-07-01 18:00 实战）。此时问题不在 prompt 大小，而在于 LLM provider 延迟。诊断步骤：

```bash
# 查 agent.log 中该 job 的 stale stream 记录
grep "Stream stale" /Users/loyuruan/.hermes/logs/agent.log | grep "<job-id-fragment>"
# 观察 context=~N tokens 值 —— 若 N < 20k 仍 stale，说明是 provider TTFB 瓶颈
```

### 3. 判断 MCP tool 加载量

cron scheduler 在进程启动时统一加载 default config 中所有 MCP server 的工具：
```text
Job '<job-id>': 138 MCP tool(s) available
```

此工具量不可 per-job 过滤（`enabled_toolsets` 只限制 Hermes 内置工具，不影响 MCP 工具）。若有 agentTurn job 反复 Broken pipe，先确认是否加载了过多 MCP 工具。

### 4. 排除其他假设

- ``_cron_inactivity_limit`` (900s+) >> 失败时间 (180s) → 不是 scheduler 超时
- 其他 job 同时间段成功 → 不是 provider 全局故障
- output 文件存在且有内容 → 不是 scheduler 进程死亡

## 修复

### 方案 A（推荐）：放宽 code 层 stale timeout 缩放阈值

修改 `agent/chat_completion_helpers.py` ~line 2525-2530 的阈值档位。**需要持续监控 context 大小，每 2-3 轮巡检检查一次 agent.log 中的 `context=~N tokens` 是否逼近当前阈值档位。**

同时，**必须重启 gateway 进程才能加载新代码和新配置**——详见下文「🎯 关键认知：gateway 进程缓存陷阱」。

#### 当前状态（commit 141dda72b + b8bdbdaa1 + 50d50b67）

```python
if _est_tokens > 80_000:     300.0    ← 92k 落这里（警戒：余量小）
elif _est_tokens > 40_000:   240.0
elif _est_tokens > 20_000:   210.0
else:                         180.0
```

#### 未来预期

如果 context 继续膨胀到 100k+，需将 300s 档进一步降至 `>60_000` 或改用线性公式（如 `300 + int(max(0, (_est_tokens - 80_000) / 100))`）。

### 方案 B（临时）：设 `HERMES_STREAM_STALE_TIMEOUT=240` 环境变量

已在代码 line 2511 支持，会提升所有会话的基础 stale 超时到 240s，但仅作用于 `else` 分支（<50k tokens），对 >=50k 的上下文无影响。

### 验证

- `python3 -m py_compile agent/chat_completion_helpers.py`
- 等下次调度窗口验证 output 文件 > 7000 字节且无 `## Error` 段落
- 或手动 `hermes cron run <job-id>` 触发
- **关键监控指标**：下次跑通后，记录 agent.log 中的 `context=~N tokens` 值。对比本次的 ~92k，如果继续增长则需提前调整阈值档位。

## 预防

- 创建新的 agentTurn cron job 时，估算其 prompt context 大小。如果 > 30k tokens，需考虑加入 stale stream 杀连接的风险。
- **定期巡检**：每次 cron-heal-watcher 巡检时，记录 agent.log 中的 `context=~N tokens`。若 N 持续增长并逼近当前阈值档位的上沿（如 80k 档已到 75k+），提前调整阈值。
- Hermes Agent MCP 工具数量和 skill 描述直接影响 prompt 大小——定期检查 MCP 工具清单长度。每新增 10 个 MCP tool ≈ +3~5k tokens。
