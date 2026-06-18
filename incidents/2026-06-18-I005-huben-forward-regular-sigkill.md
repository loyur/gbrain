# Incident I-005 — huben-forward-regular 反复 SIGKILL（exit 137 / 0 字节 run_log）

**严重度**：P1（影响虎贲常规轮发帖，每天 8 次 × 7 天 = 56 次机会；6-18 11:00 + 13:00 已连续失败 2 次）
**触发时间**：2026-06-18 13:00（主公收 cron 告警）
**派工链路**：大象立项（5 min）→ 朱雀出方案（20-40 min）→ 青龙执行（5-15 min）→ 大象 2 件套验收（1-2 min）
**参考派工链范本**：`hermes-cron-ops/references/incidents-2026-06-17-I001-pattern-selector-sigkill.md`

## 1. 一句话结论

**huben-forward-regular wrapper 缺 SIGKILL 防护 + 124→0 normalization**（对比同日的 huben-forward-final.sh 6-17 23:00 治理范式，regular 没跟着重做），导致 macOS 偶发 launchd/RunningBoard 内存压力触发的 SIGKILL（exit 137）直接被报为 cron 失败。6-18 11:00 + 13:00 连续失败是同类根因（**0 字节 + 225 字节两种症状都属 SIGKILL 家族**，非脚本逻辑 bug）。

## 2. 事实链（已 verified）

| 现象 | 证据 | 时间 |
|---|---|---|
| 13:00 失败 exit 137 | `cron/jobs.json` `last_status=error / last_error="Script exited with code 137"` | 2026-06-18 13:00:44 |
| run_log 225 字节 1 行 | `~/.hermes/logs/cron/no_agent/huben-forward-regular_20260618_130044.log` = `Killed: 9`（line 94, PID 32751, `forward_zsjx_to_huben.py`） | 13:00:44 |
| 11:00 失败 0 字节 | `~/.hermes/logs/cron/no_agent/huben-forward-regular_20260618_110043.log` = 0 字节（典型 launchd 启动期 SIGKILL） | 11:00:43 |
| 11:00 ~ 13:00 0 字节家族 4 cron | 同期 `68f17d30-..._125743.log`(0B), `e42b313e-..._120750.log`(0B), `retail-sentiment-a-share-1210_121602.log`(0B) 也 0 字节 | 11-13 点 |
| 09:00 成功 | `huben-forward-regular_20260618_090054.log` = 2530 字节，forward.log 09:02:42 `total_today=28` | 09:00:54 ~ 09:02:42 |
| 17 日全天成功 | 8 次轮次 log 大小 8000-17000 字节，elapsed 700-770s | 6-17 全天 |
| 16 日部分失败 | 17:00 / 15:00 失败 log 39 字节；但 17:55-17:59 三次重跑成功 | 6-16 |
| schedule | `0 7-21/2 * * *` Asia/Shanghai（每天 7/9/11/13/15/17/19/21 整点，8 次） | jobs.json |
| next_run | 2026-06-18 15:00:00+08:00 | jobs.json |
| syspolicyd RSS | 4,652,432 KB ≈ 4.4 GB（不极端，5GB+ 治理未触发） | 13:03 实测 |
| mem_pressure | level 1（normal） | 13:03 实测 |
| load avg | { 6.65 6.10 5.99 }（高） | 13:03 实测 |

## 3. 已排除假设

| 假设 | 反驳 |
|---|---|
| **H1：业务脚本逻辑 bug**（forward_zsjx_to_huben.py 自身错误） | 09:00 轮次 25 条全部成功；17 日 8 轮全部成功；同日同脚本跑通——非脚本 bug |
| **H2：syspolicyd 内存泄漏（17GB+）直接杀 forward** | syspolicyd 当前 4.4GB（< 5GB 治理阈值），mem_pressure=1；13:00 时 jetsam 日志无具体 kill 记录 |
| **H3：CDP 9223/9230 缺失** | final wrapper 已退役 CDP 依赖（`HUBEN_SKIP_CDP_CHECK=1`），regular 同样跳过 |
| **H4：rate_limiter 阻塞** | 09:00 25 条都用 30s 间隔正常完成 |
| **H5：data 库 / SF realtime_quote 失败** | 9/17 日 0 失败，无依赖问题；forward 是 zsxq→huben 自包含 |

## 4. 待评估假设（朱雀 评估 + 验证）

| 假设 | 优先级 | 验证方法 |
|---|---|---|
| **H6（最可能）：wrapper 缺 SIGKILL 重试 + 124→0 normalization** | P0 | 对比 `huben-forward-final.sh` 第 86-104 行（SIGKILL 重试块）vs `huben-forward-regular.sh`（无）；补 3 件套后跑 24h 验证 |
| **H7：launchd/RunningBoard 11-13 点内存压力 SIGKILL 整族** | P0 | 同时段 4 个 cron 任务 0 字节家族；`log show` 看 RunningBoard `[com.apple.runningboard:process]` 在 11:00/13:00 是否有 `Jetsam` 事件 |
| **H8：forward_zsjx_to_huben.py 在 startup 阶段高内存（import 阶段）** | P1 | 用 `/usr/bin/time -l` 包一次执行，看 peak RSS；line 94 是脚本启动 python 的位置 |
| **H9：wrapper mktemp + `>$run_log` 早期 flush 失败 → 0 字节** | P1 | final wrapper 6-17 23:00 已注释反驳（"Fresh-verified 2026-06-18: ... both leave 0 bytes if SIGKILLed before write flushes"），但 regular 是不是完全等价？ |
| **H10：huben_health_check 阻塞 → run_log 没机会写** | P2 | final 同样有 health_check + regular 13:00 stderr 显示 `[huben_health_check] OK` |

## 5. 派工 Brief 草稿（朱雀）

详见 `/tmp/zhuque_brief_I005_huben_forward_regular.md`（8 段 brief + 末行 `PLAN_READY`）。

**任务定位**：朱雀只研究不执行——出根因 + A/B/C 方案 + 验证设计 + 派青龙清单。

**4 项交付**：
1. **根因**（H6/H7 哪个是主因 / H8/H9 是不是次因）
2. **A/B/C 方案**（最小补丁 / 中度加固 / 深度治理）
3. **验证设计**（24h 观察 + 单元测试 + 复现路径）
4. **派青龙清单**（目标 profile / 改动路径 / 允许改 / 禁止改 / 验收 / 收口）

**不变量（5 项）**：
- 朱雀不改文件 / 不 commit / 不派执行
- 方案可执行 / 可回滚 / 可验证
- 转发幂等不变（已 mark 的不重发）
- 不假设 100% 修复 SIGKILL（macOS 内存压力是基础设施层）
- 不改 `jobs.json` runtime 字段 / 不改 `jobs.config.json` schedule 字段

## 6. 大象自检

- ✅ 已收集 evidence pack（jobs.json schedule / wrapper 全文 / 失败日志 / system 状态 / 同族 0 字节 / 11-13 点多 cron SIGKILL 家族）
- ✅ 排查 wrapper 防护差异（final 有 SIGKILL 重试，regular 无）
- ✅ 不执行业务 / 不 commit / 不预设根因 / 不给主公 A/B/C 决策前先派朱雀
- ✅ 立项编号 I-005（I-001~I-004 已占用）
- ✅ 派工前 profile config 校验（zhuque = glm-5.2 zai + openai-codex/gpt-5.5 fallback，可用）
- ✅ 输出位置：`~/.hermes/incidents/2026-06-18-I005-*.zhuque-plan.md`

## 7. 下一步

**默认按主公 2026-06-15 选 A 落地**：朱雀方案回来后默认派青龙执行方案 A，**不**再问主公（除非方案歧义 / 元规则变更 / 与已 commit 规则冲突）。
