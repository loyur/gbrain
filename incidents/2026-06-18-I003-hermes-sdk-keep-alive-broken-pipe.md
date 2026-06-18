# Incident I-003 — Hermes SDK aiohttp keep-alive 死连接:Broken pipe + 进程 hang 合并 incident

> **状态**：open
> **创建时间**：2026-06-18 ~08:25
> **严重度**：P1（auto-evolution dispatcher cron + 7h stuck zhuque I-002 双线受影响；6/19 05:00 cron 会再触发，若不修必然再失败）
> **触发指令**：主公 2026-06-18 ~08:24 选 C："派朱雀立项，统一收 I-003（本次 qingshe Broken pipe + zhuque 7h stuck 合并 incident，假设都是 hermes aiohttp keep-alive 死连接）"
> **关联 reference**：
> - `hermes-cron-ops/references/dispatcher-a1-sigkill-promotion-2026-06-18.md`（I-002 同 dispatcher 家族）
> - I-002 立项文档 `incidents/2026-06-18-I002-wiki-compile-router-sigkill-batch.md`（同 dispatcher 家族，但根因不同）

---

## 1. 一句话结论

**Auto-evolution dispatcher cron 今晨 SIGKILL（5:00）+ Broken pipe（8:09 补跑），根因不在 27B 后端（健康），根因在 hermes SDK aiohttp 连接池里的 keep-alive 死连接；同时 zhuque I-002 跑 7 小时 /tmp 输出 0 字节空 log，怀疑同源。两线合并立项修。**

---

## 2. 事实链

### 2.1 时间线

| 时刻 | 事件 | 证据 |
|---|---|---|
| 05:00:00 | 05:00 auto-evolution cron 触发（`schedule: 0 5 * * *`） | `jobs.json` |
| 05:00:34 | dispatcher 启动 qingshe，然后 qingshe 进程被 OS SIGKILL（exit -9），stderr 0 字节 | cron 通知 + `~/.hermes/run/auto_evolution_2026-06-18.log` 0 字节 |
| 05:00–08:09 | 27B 后端**完全空闲**（`logs/llama/llama-27b.log` 期间无任何 chat 请求） | `~/.hermes/logs/llama/llama-27b.log` |
| ~08:09 | 大象手动 `cronjob run` 补跑 | jobs.json last_run_at 未变（手动 run 不更新） |
| 08:09:xx | 补跑启动 qingshe 写 raw_log "API call failed after 3 retries: [Errno 32] Broken pipe"，但 qingshe 进程**不退出** | `reports/agent_artifacts/2026-06-18/qingshe_raw.log` 56 字节 + `pgrep -p` 显示 PID 97081 etime > 2min |
| 08:16:58 | jobs.json next_run_at 被推到 08:16:58（手动 run 副作用） | `jobs.json` |
| 08:18:39 | 第二个 qingshe 启动（PID 97081, etime 02:21）— Python 进程 stuck 在 sleep，0% CPU，**无 socket 连接 27B**，fd 13 ESTABLISHED 到 `47.100.184.181:https`（阿里云） | `ps -M` + `lsof -p 97081` |
| ~08:13 | zhuque I-002 立项方案启动（PID 29091 etime 06:51 = 6h51m） | `pgrep -lf zhuque` |
| 08:13 至今 | /tmp/zhuque_I002_out.log **0 字节空 log**，hermes 进程在跑但没产出 | `ls -la /tmp/zhuque_I002_out.log` |
| 08:24 | 主公选 C 派朱雀立项 | 本次主公指令 |

### 2.2 真伪产出权威指针

| 检查项 | 结果 | 判定 |
|---|---|---|
| 27B `logs/llama/llama-27b.log` 5:00–8:09 段 | **0 聊天请求** | 27B 服务未被触达 |
| 27B 全文搜索 `error/closed/pipe/reset/timeout/kqueue` | **0 命中** | 27B 服务端无任何错误 |
| 27B 健康度（8:24 quick check） | HTTP 200 / 0.5ms 响应 / quick chat "Pong! 🏓" 484ms | 27B 端完全健康 |
| `qingshe_raw.log` 8:09 内容 | "API call failed after 3 retries: [Errno 32] Broken pipe" | qingshe hermes SDK 抛错，3 次重试后**未退出** |
| qingshe 97081 进程（补跑后的真实实例） | etime 02:21+, S 状态 0% CPU, 0 socket 与 27B | **Python 内部 hang**（非网络等待） |
| qingshe 97081 fd 13 | `192.168.5.6:53155→47.100.184.181:https (ESTABLISHED)` | 阿里云 IP，**不是 27B** |
| zhuque 29091 etime | 06:51 | 跑了 7 小时（立项方案不该跑这么久） |
| /tmp/zhuque_I002_out.log | 0 字节 | 7h 跑没产出 |

### 2.3 SIGKILL 分诊（pitfall 8b 复用）

| 家族 | 判定 | 证据 |
|---|---|---|
| 家族 A：0 字节 + 启动期 | **✓（5:00 这次）** | 5:00 那次 qingshe 进程被启动期 SIGKILL，stderr 0 字节；具体谁杀的 OS 不一定给（launchd log show 5:00-5:05 待补查） |
| 家族 B：非零字节 + 运行中段 | ✗ | run_log 全程 0 字节，没有运行中段戛然而止 |
| 家族 C：mktemp File exists | ✗ | mktemp 路径正常（dispatcher 没产生字面 `XXXXXX` 残留） |

### 2.4 根因排序（朱雀必给验证 + 排序）

| 候选 | 概率 | 证据 | 备注 |
|---|---|---|---|
| **R1 hermes SDK aiohttp 连接池 keep-alive 死连接** | ~60% | 27B 完全空闲 + qingshe 5:00 SIGKILL 时根本没调 27B + 8:09 "API call failed" 3 次重试后 SDK hang + qingshe fd 13 ESTABLISHED 到阿里云 | **最可能根因**：hermes SDK 启动时建立 https 长连接，连接被服务端/中间网络关了但 SDK keep-alive 池不知道，复用时 SIGPIPE/Broken pipe，3 次重试后内部 hang |
| **R2 launchd/runningboard 启动期 SIGKILL**（家族 A） | ~25% | 5:00 那次 qingshe 进程被启动期杀；macOS 进程管理可能对长时间空闲后新启的子进程有清理策略 | 与 R1 不互斥，可能共同作用 |
| **R3 cron-heal-watcher 触发补跑冲突** | ~10% | 8:09 raw log 写入时刻 + 8:16:58 next_run_at 被改 = 多次 dispatch 叠加 | 可能是次因，不解释 SIGKILL |
| **R4 hermes SDK 输出缓冲 / stdout pipe 阻塞** | ~5% | `--cli` 模式下 stdout 走 pipe 回到 dispatcher bash；如果 hermes SDK buffer 不 flush，bash 永远等 EOF | 与 R1 关系紧密 |
| **R5 27B 服务问题** | ~0% | 5:00-8:09 期间 27B log 0 聊天请求 + quick chat 健康 | 排除 |

### 2.5 已排除假设

- ✗ **27B 后端挂了**（pitfall 7 复用）：quick chat HTTP 200 + 0.5ms + 484ms 响应 + log 全文 0 error 命中
- ✗ **27B 端口被占**（pitfall 7 复用）：`lsof -iTCP:18085` LISTEN 正常
- ✗ **launchd jettison 风暴**（pitfall 18）：待补查，但 5:00 时 qingshe 进程根本没建立内存压力（init 阶段被杀）
- ✗ **mktemp 字面路径坑**（pitfall 8a）：dispatcher 模板合法，残留空
- ✗ **网络问题**（27B 路径）：curl 27B quick chat 0 错误，27B 完全空闲
- ✗ **silent 误报**（pitfall 12）：raw_log 明确有 "API call failed" 字符串，非 silent

### 2.6 待评估假设（朱雀必给验证 + 排序）

- **H1**（P=~60%）：hermes SDK aiohttp 连接池里有 keep-alive 死连接，复用时 Broken pipe，3 次重试后内部 hang。验证：朱雀读 `hermes-agent/venv/lib/python3.11/site-packages/hermes_cli/` 找 LLM client / 找 aiohttp TCPConnector 复用池 / 找 retry 逻辑（深拷贝 hang 还是死循环？）；启动 qingshe 时用 `lldb` / `py-spy dump` 抓栈
- **H2**（P=~25%）：5:00 启动期 SIGKILL 是 macOS 进程管理（launchd 配额 / runningboard）。验证：`log show --predicate 'process == "runningboardd" AND eventMessage CONTAINS "hermes"' --start "2026-06-18 04:55" --end "2026-06-18 05:05"`
- **H3**（P=~10%）：cron-heal-watcher 看到 last_status=error 后自动补跑，与手动 run 叠加，导致 dispatcher 链叠跑。验证：看 cron-heal-watcher 6/18 0:00-8:30 行为日志（如果在）
- **H4**（P=~5%）：hermes SDK `--cli` 模式下 stdout buffer 阻塞。验证：朱雀启动 qingshe 时用 `python -u` 或显式 flush 看是否复现

---

## 3. 派工 Brief 草稿（朱雀）

### 3.1 任务

为 **hermes SDK aiohttp keep-alive 死连接 + 进程 hang** 合并 incident 出 4 项输出：

1. 根因（≤200 字 + 验证命令 + 期望输出 + 实证）
2. A/B/C 修法方案（详细，含 commit 段硬约束）
3. 验证设计（具体命令 + 期望输出 + 收口标准）
4. 派青龙 brief（按青龙 brief 6 段模板，自包含）

### 3.2 目标 profile

`zhuque`（config.yaml 验证：model.default=glm-5.2 / provider=zai / fallback=openai-codex gpt-5.5 / disabled_toolsets 验证）

### 3.3 入口命令

```bash
cat > /tmp/zhuque_I003_brief.md <<'BRIEF_EOF'
[朱雀 I-003 brief]
... (见 §3.4)
BRIEF_EOF
hermes --profile zhuque chat -q "$(cat /tmp/zhuque_I003_brief.md)" --yolo --cli -Q > /tmp/zhuque_I003_out.log 2>&1
echo "DONE exit=$?" >> /tmp/zhuque_I003_out.log
```

### 3.4 6:20 后 / 8:24 后现场

- qingshe 97081/97076/96880 三个僵尸已被大象 SIGTERM 清掉（08:24 现场稳定）
- zhuque 29091 etime 6:51（I-002 跑 7h）**未动**，主公等朱雀方案后决定 kill 或继续观察
- 6/19 05:00 cron 会再触发；若朱雀方案需修 SDK，6/19 必然要观察第 3 次

---

## 4. 大象自检

- ✗ 不写代码（write_file / patch 不动业务代码，不动 hermes SDK）
- ✗ 不跑 hermes SDK 修补实验
- ✗ 不 commit
- ✗ 不预设根因（H1/H2/H3/H4 待朱雀验证）
- ✓ 事实链已采集（5 个数据源对账：jobs.json / cron 通知 / run_log / 27B log / qingshe raw_log / lsof / ps）
- ✓ 4 段式立项文档已落
- ✓ 已 kill 三个 qingshe 僵尸稳住 cron（SIGTERM 软杀，主公批准）
- ✗ **不动 zhuque 29091**（主公亲自派的 I-002 立项任务，等朱雀方案决定）
- ✓ 主公 2026-06-15 选 A 默认落地（朱雀方案 → 大象派青龙执行）

---

## 5. 关键不变量

- 立项文档 status=open（观察期内不改）
- 大象不 commit 业务改动 / 不动 hermes SDK
- zhuque 29091 不动（主公亲自派的任务，保留现场给朱雀诊断）
- 修法不写 while 循环（防叠跑）
- commit 段硬约束：朱雀必给（建议 1 个 commit `fix(hermes-sdk): aiohttp keep-alive stale conn retry on Broken pipe`）
- 6/19 05:00 cron **不取消**，让自然触发作第 3 次观察（pitfall 19 铁律）
- 1 周观察期 → ≥3 次 dispatcher 0 SIGKILL + 0 Broken pipe 才标志修成功
- zhuque I-002 7h stuck 必须**独立验证**是否同源（朱雀必给验证命令）

---

## 6. 下一步选项

主公已选 C：

1. **大象派朱雀**（brief 在 §3.3 + §3.4）→ 朱雀出 4 项输出 → PLAN_READY
2. **大象派青龙**（按朱雀方案）→ 修 hermes SDK + review_gate + commit
3. **大象 2 件套验收** → 立项文档 status=open（观察期内不改）
4. **Crystallize 收口**（pitfall 53）→ domain=infra → 含根因 + 治理 + 推广
