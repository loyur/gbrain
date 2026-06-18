# Dispatcher Broken Pipe / SDK keep-alive 误判模式 (I-003 立项实战 2026-06-18)

## 摘要

auto-evolution dispatcher cron 2026-06-18 5:00 SIGKILL（家族 A 启动期）+ 8:09 Broken pipe（3 次重试）+ qingshe Python 进程不退出, 主公选 C 派朱雀立项 I-003 统一收。本文沉淀 5 步鉴别流程 + 4 个诊断指纹 + 修法方向 + 实战命令, 让下次大象看到类似症状时 30 秒定位方向。

## 关键教训

**看到 Broken pipe 第一时间不要修 LLM 后端**。先 curl 5 秒 health check + 看 LLM 服务端 log 时间窗 + lsof client fd, 三步判断是 LLM 后端还是客户端 SDK 病。本次 27B 完全健康, 根因在 hermes SDK aiohttp keep-alive 死连接 (I-003 立项待朱雀定根)。

## 实战时间线

| 时刻 | 事件 |
|---|---|
| 05:00:00 | 05:00 auto-evolution cron 触发 |
| 05:00:34 | dispatcher 启动 qingshe → qingshe 进程被 OS SIGKILL (exit -9), stderr 0 字节 |
| 05:00–08:09 | 27B 后端**完全空闲** (`logs/llama/llama-27b.log` 0 聊天请求) |
| 08:09 | 大象手动 `cronjob run` 补跑 |
| 08:09:xx | qingshe 写 raw_log "API call failed after 3 retries: [Errno 32] Broken pipe" |
| 08:18:39 | 第二个 qingshe 启动 (PID 97081, etime 02:21) — Python 进程 stuck 在 sleep, 0% CPU, 0 socket 与 27B |
| 08:18:39 fd 13 | `192.168.5.6:53155→47.100.184.181:https (ESTABLISHED)` — 阿里云 IP, **不是 27B** |
| 08:24 | 大象 SIGTERM 清掉 qingshe 97081/97076/96880 三个僵尸 (主公批准) |
| 08:24 | 主公选 C 派朱雀立项 I-003 |

## 5 步鉴别流程 (复刻命令)

```bash
# 步 1: curl quick chat 到 LLM endpoint (5 秒 health check)
curl -sS -m 5 -X POST http://127.0.0.1:18085/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen27b","messages":[{"role":"user","content":"ping"}],"max_tokens":4,"stream":false}' \
  -w "\nHTTP=%{http_code} time=%{time_total}s\n"
# 期望: HTTP 200, < 1s → LLM 健康

# 步 2: 看 LLM 服务端 log 时间窗 (关键权威指针, 不要只看 wrapper log)
ls -la ~/.hermes/logs/llama/*.log
awk '/^6[0-9][0-9]\.[0-9]+\.[0-9]+\.[0-9]+/' ~/.hermes/logs/llama/llama-27b.log | tail -20
grep -iE "error|closed|pipe|reset|timeout" ~/.hermes/logs/llama/llama-27b.log
# 期望: 时间窗内 0 chat 请求 + 0 error 命中 → 客户端没触达

# 步 3: lsof -p <stuck_pid> 看 client fd
lsof -p <pid> | grep -E "TCP|UDP|sock"
# 重点: 实际 ESTABLISHED 的 endpoint 是谁
# 若 ESTABLISHED 到非 LLM endpoint (飞书 / 知识星球 / 阿里云 / 自建 https) = SDK 死连接在别处

# 步 4: 看 wrapper / dispatcher 的 raw_log 全部内容 (不仅是错误信息)
cat <wrapper_log>
# 看: 错误信息前有没有其他 https 调用栈? SDK 内部 hang 在哪?

# 步 5: 综合判定
# LLM 健康 + 服务端 0 请求 + client fd 不在 LLM = 客户端 SDK 病,非 LLM 后端
# LLM 健康 + 服务端有请求但 5xx = LLM 临时问题 (补跑可自愈)
# LLM 不健康 + 服务端 5xx = LLM 后端真挂
```

## 4 个诊断指纹 (并存才算命中)

1. **LLM curl quick chat 0 错误 < 5s** — LLM 端健康
2. **LLM 服务端 log 时间窗 0 chat 请求** — 客户端没触达
3. **client lsof 无 socket 与 LLM, 但 ESTABLISHED 到其他 https** — 死连接在别处
4. **进程 S 状态 0% CPU sleep + 0 socket 与 LLM + 加载 aiohttp/websockets 库** — SDK 内部 hang

## 实测命令复刻 (qingshe 97081 现场)

```bash
# qingshe 97081 fd 列表 (显示 ESTABLISHED 到 47.100.184.181 不是 27B)
lsof -p 97081 | grep -E "TCP|UDP|sock"
# → fd 13: TCP 192.168.5.6:53155->47.100.184.181:https (ESTABLISHED)

# 27B 服务端 log 时间窗 5:00-8:09 段
awk '/^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/ && /5:00|5:[0-9][0-9]|6:00|6:[0-9][0-9]|7:00|7:[0-9][0-9]|8:00|8:0[0-9]/' \
  ~/.hermes/logs/llama/llama-27b.log
# → 完全空 (0 chat 请求)

# 27B log 全文搜索错误
grep -iE "error|closed|pipe|reset|timeout|kqueue" ~/.hermes/logs/llama/llama-27b.log
# → 0 命中

# qingshe 97081 ps -M (状态指纹)
ps -M 97081
# → S 状态 0.0% CPU 0:01.58 user time, 2+ 分钟 sleep
```

## 修法方向 (I-003 朱雀方案未到, 临时不要动手)

- **A 修 hermes SDK (推荐, 根治)**: 改 aiohttp TCPConnector 设 `keepalive_expiry=10` / `force_close=True` / 每次新建连接
- **B 修 LLM 后端 keep-alive (边缘)**: 调 llama-server 的 `--timeout` / `--keepalive`
- **C dispatcher 端加 Broken pipe / hang 检测 (兜底, pitfall 14 A1/A2/A3 模板的扩展)**: 检测到 Broken pipe 时不调 LLM 重试, 直接 exit 0 + 写 wiki no_change

## 根因机理 (未确定, 待朱雀定根)

- hermes SDK 用 aiohttp / httpx / OpenAI SDK 长连接 LLM
- 长时间空闲后, LLM 服务端 keep-alive timeout 关连接 (5min-15min 典型)
- SDK 客户端 keep-alive 池不知道连接已关, 下次复用时 write 触发 SIGPIPE/Broken pipe
- 3 次重试都走同一死连接 → 3 次 Broken pipe → SDK 内部 hang / 抛错退出

## 不变量

- 看到 Broken pipe, 先 curl 5 秒 health check, 再判方向
- lsof 看 client 实际连接的 endpoint, **不预设是 LLM**
- LLM 服务 log 时间窗搜索 = 唯一权威
- 同一执行角色同任务连续 2 次不同形态失败 = 升级朱雀立项 (红线 5)

## 反例信号 (踩坑清单)

- 看到 Broken pipe 直接 `kill <llm_pid>` 重启 LLM → 错!LLM 端可能健康
- 报"LLM 后端挂了" 给主公 → 错!先 5 步鉴别
- 反复 `cronjob run` 试补跑 → 错!同根因再试还是 Broken pipe, 浪费 token
- 只看 wrapper log / raw_log 判方向 → 错!权威指针是 LLM 服务端 log
- 派青龙修 LLM 后端配置 → 错!根因不在 LLM, 在 hermes SDK

## 关联 incident

- `incidents/2026-06-18-I003-hermes-sdk-keep-alive-broken-pipe.md` (立项文档, status=open)
- `incidents/2026-06-18-I002-wiki-compile-router-sigkill-batch.md` (同 dispatcher 家族但根因不同)

## 关联 skill pitfall

- hermes-cron-ops Pitfall 21 = "Broken pipe 误判为 LLM 后端问题"
- hermes-cron-ops Pitfall 22 = "ps -o etime 误读陷阱" (zhuque I-002 7h 误读 9 分钟实战)
- hermes-cron-ops Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"
- hermes-cron-ops Pitfall 20 = "手动 cronjob run 不更新 jobs.json"
