# Cron `no_agent` Subprocess Orphan-PGRP Timeout

> 案例：2026-06-16 `huben-forward-final` 4h 超时（last_run_at 03:00:28, last_error="Script timed out after 14400s", 实际业务 6h11min 后 rc=0 完成，476 帖全部成功）。这是 **bug class**，不是单点事件。任何有嵌套子进程的 `no_agent` 脚本都会命中。

## 症状

```
last_status: error
last_error: "Script timed out after 14400s: /Users/loyuruan/.hermes/scripts/cron/no_agent/<job>.sh"
```

但 `logs/cron/no_agent/<job>_<stamp>.log` 内容显示：
- `HERMES_CRON_EXIT <job> rc=0`
- 业务 JSON 输出（forwarded=N, queued=N 等）
- 完整无 traceback

→ **直觉矛盾**：脚本报告 "rc=0 成功" 但 cron 报 timeout。

## 根因（hermes-agent 上游设计缺陷）

`hermes-agent/cron/scheduler.py:_run_job_script` 用：

```python
result = subprocess.run(
    argv,
    capture_output=True,
    text=True,
    timeout=script_timeout,
    cwd=str(path.parent),
    **popen_kwargs,  # macOS/Linux 上默认空 dict，不带 start_new_session
)
```

`subprocess.run(timeout=...)` 触发的清理**只杀直接子进程**，不杀进程组。对 `no_agent` wrapper 链：

```
hermes-cron → /bin/bash <wrapper.sh>  ← subprocess.run 直接子进程
                ├─ /bin/zsh -lc '...'   ← wrapper fork 的孩子
                │     └─ /bin/bash <inner.sh>  ← zsh fork 的孩子
                │           └─ python forward_xxx.py  ← 最深层
```

当 timeout 触发：
1. subprocess.run 给 `wrapper.sh` 发 SIGKILL → wrapper 死
2. zsh 变孤儿，但**仍持有 wrapper stdout fd 的副本**（内核 fork 时复制的）
3. Python 仍持有 stdout fd（指向 `run_log` 文件）
4. wrapper 死后 4h+ Python 自然 exit → 关闭 fd → flush buffer
5. flush 内容（包含 `HERMES_CRON_EXIT rc=0`）写入 `run_log` 文件
6. **scheduler 早已抛 TimeoutExpired → status=error**

但 `run_log` 的 mtime 是 Python exit 的时间（wrapper 死后数小时）。**只看 mtime 会被骗**。

## 诊断：大象/玄武 preflight 必跑

```bash
# 1. BSD stat 拿 birth time（macOS 上 os.path.getctime 是 ctime 不是 birth）
stat -f "birth=%SB  mtime=%Sm" /Users/loyuruan/.hermes/logs/cron/no_agent/<job>_<stamp>.log

# 2. 对比 cron 实际触发时间
python3 -c "
import json
d = json.load(open('/Users/loyuruan/.hermes/cron/jobs.json'))
for j in d['jobs']:
    if j['id'] == '<job>':
        print('last_run_at:', j.get('last_run_at'))
        print('timeoutSeconds:', j.get('payload', {}).get('timeoutSeconds'))
        print('last_error:', j.get('last_error', '')[:200])
"

# 3. 看实际执行日志尾部
tail -30 /Users/loyuruan/.hermes/logs/system_crontab/<job>.log
```

**判定**：

| birth | mtime | last_error 含 timeout | 含义 |
|---|---|---|---|
| 23:00:27 | 05:11:48 | "Script timed out after 14400s" | **Orphan pgrp**（本次案） |
| 23:00:27 | 23:00:27 | (无 timeout) | 正常完成 |
| 23:00:27 | (mtime 仍在增长) | "Script timed out..." | Python 真卡死，未到 pgrp SIGKILL 阶段 |

## 修复：双轨（A + C）

只调 timeout（方案 A）是治标。某天队列 > P99 仍会爆。结构问题必须修上游（方案 C）。

### 方案 A — fire-fight（5 min，今晚必须做）

```bash
# 备份
cp /Users/loyuruan/.hermes/config.yaml /Users/loyuruan/.hermes/config.yaml.bak.<date>
cp /Users/loyuruan/.hermes/cron/jobs.json /Users/loyuruan/.hermes/cron/jobs.json.bak.<date>

# 1. config.yaml: cron.script_timeout_seconds 14400 → 28800（8h，比 P99 多 ~50% buffer）
# 2. cron/jobs.json: payload.timeoutSeconds 14400 → 28800
# 注意：scheduler 优先用 payload.timeoutSeconds，全局 config 是兜底；两边同步改
# 不用重启 cron scheduler，下次触发自动读
```

**P99 估算**：取最近 7-30 天实际耗时 mtime - birth 的 P99 + 50% buffer。

### 方案 C — 修上游（本周立项，根治）

改 `~/hermes-agent/cron/scheduler.py:_run_job_script`：

```python
# 原 line 1012-1020
popen_kwargs = {"creationflags": windows_hide_flags()} if sys.platform == "win32" else {}
result = subprocess.run(
    argv, capture_output=True, text=True, timeout=script_timeout,
    cwd=str(path.parent), **popen_kwargs,
)

# 改为
if sys.platform == "win32":
    popen_kwargs = {"creationflags": windows_hide_flags() | CREATE_NEW_PROCESS_GROUP}
else:
    popen_kwargs = {"start_new_session": True}  # POSIX: 子进程成为新 session leader
result = subprocess.run(
    argv, capture_output=True, text=True, timeout=script_timeout,
    cwd=str(path.parent), **popen_kwargs,
)
# 改 except TimeoutExpired 分支：
#   SIGTERM pgrp → wait 5s → SIGKILL pgrp
#   proc = subprocess.Popen(...) + 自管 wait + killpg
```

本地改完 → E2E test（sleep 60 脚本 + timeout=5，断言 pgrp 全死）→ 提 PR 给 NousResearch/hermes-agent → 被拒则本地 patch（每次 `pip install -U` 前 `git diff > patch`）。

### 方案 B — 拆批/限流（不推荐）

破坏 "drain all" 业务语义。6/15 476 帖限 200/次 → 剩 276 帖拖到次日。**只在前两轨都已用且仍爆时才考虑**。

## 已知 env 陷阱（`run_forward_zsjx.sh`）

```bash
# 此 env 是 no-op（被引用但代码不用）
FORWARD_DRAIN_ALL=1   # ← 误导
# 真正生效的是：
# - 不设 FORWARD_ZSXQ_LIMIT  → drain all ZSXQ
# - 设了 FORWARD_ZSXQ_LIMIT=N → 上限 N
# 同理 FORWARD_JIUYAN_LIMIT 控制韭研
```

排查 wrapper 时如果看到 `FORWARD_DRAIN_ALL=1`，**别被骗**——查 `FORWARD_ZSXQ_LIMIT` / `FORWARD_JIUYAN_LIMIT` 是否设了才是真信号。

## 派工分类

| 信号 | 派谁 | Brief 关键内容 |
|---|---|---|
| `last_error` 含 "Script timed out after Xs" + run_log mtime ≫ birth | 朱雀（先出方案）+ 青龙（fire-fight） | timeout 数值、mtime/birth、run_log 路径、P99 估算 |
| `last_error` 含 "Script timed out" + run_log mtime ≈ birth | 青龙（排查脚本 hang 在哪） | timeout 数值、inner script 路径、依赖服务状态 |
| `last_error` 含 "ModuleNotFoundError" / "No such file" | 青蛇（依赖/venv 修复） | venv 路径、Python 路径、错误堆栈 |
| `last_error` 含 provider 401/Unknown provider | 大象直报主公基础设施问题 | provider 名、profile、错误码 |

## 静默规则

- 朱雀出方案 ≠ 修复完成。方案落地的执行仍在青龙，调度链路是：**朱雀方案 → 主公拍板（默认按 A+C 落地，主公 2026-06-15 选 A）→ 青龙按方案改文件 → 青龙 fresh verification + review gate + commit**。
- 不要等系统通知（参考 `hermes-routing-brain` Pitfall 46）；青龙回报后大象必跑 4 件套验证（git log/show/stat/status + 读完整 log）。
- 不要在 brief 里顺手改 profile config / cron schedule / wrapper 路径，**只改本 incident 必要的字段**。
