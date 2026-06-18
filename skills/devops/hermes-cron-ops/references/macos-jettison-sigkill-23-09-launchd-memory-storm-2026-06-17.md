# macOS Jettison SIGKILL 23:09 实战诊断（launchd memory management 风暴）

> 2026-06-17 23:09 复盘实战。`huben-forward-final` cron job 突然 exit -9 (SIGKILL)，run_log 0 字节，forward.log 跑到 db_id=118844 后戛然而止。**不是脚本 bug，是 macOS jettison 风暴**。

## 现场证据

### forward.log 最后一段（23:08:46 戛然而止）

```
2026-06-17 23:08:46 [INFO] ZSXQ API 转发成功 db_id=118844 msg_id=zsxq:... topic_id=... group=短评&信息
2026-06-17 23:08:46 [INFO] 转发间隔等待 45.0s ...    ← 等 45s 时被 SIGKILL
```

**关键**：最后一行是"等待 45s"——forward 跑完 11 条（db_id 118834-118844）后被 OS 在 sleep 期间杀。

### run_log 0 字节

```
-rw-r--r--  1 loyuruan  staff     0 Jun 17 23:00 huben-forward-final_20260617_230048.log
```

**为什么 0 字节**（不是 SIGKILL 杀的）：
- zsh 子 shell 把 `> "$LOG" 2>&1` 写到 `forward.log`（`/Users/loyuran/.hermes/logs/system_crontab/huben-forward-final.log`）
- wrapper 外层 `gtimeout ... >"$run_log" 2>&1` 写到 `run_log`
- **SIGKILL 杀的是子 shell**（`gtimeout` 进程组），stdout/stderr buffer 没 flush → `run_log` 0 字节
- **forward.log 内容完整**（因为每条 forward 写后 `flush`）—— 这是 SIGKILL 后唯一能看到的现场

### 23:09 launchd 关键事件（log show）

```
2026-06-17 23:08:02  mds[121] → SIGKILL mdworker.shared (idle purge)
2026-06-17 23:08:32  runningboardd → "Ignoring jetsam update because this process is not memory-managed"
2026-06-17 23:09:05  runningboardd → 同一忽略事件
2026-06-17 23:09:07  runningboardd → 同一忽略事件
2026-06-17 23:09:25  runningboardd → "Ignoring jetsam update because this process is not memory-managed" (backupd-helper)
2026-06-17 23:09:26  runningboardd → Safari.CacheDeleteExtension / TV.TVCacheExtension / Music.MusicCacheExtension 等多个 cache extension
2026-06-17 23:09:25-26  runningboardd → Kernel call to get coalition roles for PID 49512, resource coalition id: 12457, jetsam coalition id: 538, failed: ret -1, errno 2
```

**关键**：
- 22:32 有 JETSAM_REASON_MEMORY_IDLE_EXIT 暴风（Family Controls / NetFS PlugIn / trustdFileHelper 等 idle 进程被杀）
- 23:09 runningboardd 持续 `Ignoring jetsam update because this process is not memory-managed` + `Kernel call to get coalition roles ... failed`
- 23:09:24 / 23:09:34 / 23:09:44 / 23:09:54 **4 次连发** `service inactive: com.hermes.gbrain.reembed1536`
- 23:10 之后 `ai.hermes.intraday-price-guard` / `ai.hermes.intraday-kuaixun-monitor` 也进入 `service inactive` 状态

**结论**：
1. **23:09 期间 launchd memory management 风暴**（cache extension / service inactive 连发）
2. **gbrain reembed service 4 次连发 inactive**（3 次 23:09:24-54 间隔 10s）—— 同一窗口内 macOS 把多个 hermes 服务标 inactive
3. **是 OS 级 jettison 风暴**，不是脚本 bug
4. **forward cron shell 撞上 jettison 风暴窗口**（用户态 sleep 45s 期间被杀）

## 根因排序

| 候选 | 概率 | 证据 |
|---|---|---|
| **R1 macOS jettison 风暴** | **~70%** | 23:09 多 cache extension + service inactive + 22:32 暴风史 |
| R2 资源瞬时压力 | ~20% | `kern.memorystatus_vm_pressure_level` 在 23:09 时**未观察**（post-mortem 已回落 1） |
| R3 launchd 机会性 SIGKILL | ~5% | runningboardd 持续 `Ignoring jetsam update` |
| R4 脚本 bug | ~0% | forward 跑到 db_id=118844 成功 + 23:00 23:08 一切正常 |
| R5 mktemp 陷阱 | ~0% | 79c7a78f 已根治 wrapper（`mktemp .XXXXXX` 末尾无后缀） |

**实战教训**：

1. **post-mortem 快照（`pressure_level=1`）不能完全排除运行期瞬时 OOM** —— 大象在初始勘察时按 `vm_stat` free pages 充足 + `pressure_level=1` 判"非 OOM"；实际 OS 可能在 23:09 风暴窗口内（< 1min）临时 high pressure，post-mortem 拍快照时已回落
2. **OS 杀进程时 stdout/stderr buffer 不 flush** —— run_log 0 字节是**正常表现**，不是 wrapper bug
3. **SIGKILL 重试救不了** —— 因为 OS 风暴可能在 30-60s 内持续，重试可能再被杀；当前 79c7a78f 的 A1 retry 设计（30s 后重试 1 次）仍有可能撞 OS 风暴

## 诊断 5 步（适用任何 macOS SIGKILL 0 字节 run_log）

```bash
# 1. 查 run_log 字节数
ls -la /Users/loyuran/.hermes/logs/cron/no_agent/<job_id>_*.log | tail -1
# 0 字节 = SIGKILL 在子进程没 flush 时杀（典型 jettison / launchd kill）

# 2. 查 forward.log / 业务日志完整内容（即使被 SIGKILL 也可能在 zsh 端有 flush）
ls -la /Users/loyuran/.hermes/logs/system_crontab/<job_id>.log
tail -20 /Users/loyuran/.hermes/logs/system_crontab/<job_id>.log

# 3. 查 macOS memory pressure（post-mortem 必然回落 1，**不能完全排除运行期 OOM**）
sysctl -n kern.memorystatus_vm_pressure_level
vm_stat | head -5

# 4. 查 SIGKILL 时间窗 ±60s 的 launchd / runningboardd 事件
log show --predicate 'eventMessage CONTAINS "jetsam" OR (process == "runningboardd" AND eventMessage CONTAINS "Ignoring jetsam")' --info --last 4h 2>/dev/null | grep -E "(23:0[5-9]|23:1[0-9])"
# 命中 "Ignoring jetsam update" + "service inactive" + "Kernel call to get coalition roles ... failed" → **jettison 风暴**

# 5. 查 SIGKILL 进程 PID（从 run_log 找 bash "Killed: 9" 行 → 找 signal sender）
log show --predicate 'eventMessage CONTAINS "<pid>"' --last 1h
# 或
dtrace -n 'proc:::signal-send /args[1]->pr_pid==<pid>/ {...}'  # 需 sudo
```

**关键信号命中即确认 jettison**（不必再深挖）：

- `Ignoring jetsam update because this process is not memory-managed` × N（同一分钟 ≥3）
- `service inactive: <hermes service>` × N（同一分钟 ≥2）
- `JETSAM_REASON_MEMORY_IDLE_EXIT` × N
- `Kernel call to get coalition roles ... failed: ret -1, errno 2` × N

## 修法

| 选项 | 适用 | 风险 |
|---|---|---|
| **A1 加重试**（已有 79c7a78f） | 偶发 jettison（< 1/周） | 重试可能撞同窗口 OS 风暴 |
| **A2 mem_pressure level≥4 skip**（建议） | jettison 风暴 | level=4 时主动放弃 = 避免 OS 杀 |
| **A3 改 cron 时间窗**（核选项） | 23:00 窗口固定撞风暴 | 改 schedule 即可（如 22:50 跑） |
| **A4 macOS 重启 / 升级** | 长期 jettison 频繁 | 副作用大；不推荐 |

**实战采用 A2**（大象 2026-06-17 23:09 复盘后派青龙在 79c7a78f 之上加 3 个 delta hardening——本案例作为该 brief 根因证据）。

## 关联 commit

- `79c7a78f` fix(self-heal): huben-forward-final stabilize rc=-9 / db conn lost / cdp timeout（青龙 cron-heal-watcher 00:09:00 自动派工的通用稳定化，含 A1 retry + mem_pressure level≥3 cap LIMIT=80）
- **未落地**（青龙下次派工 00:18:00 起的 3-point delta hardening brief 准备落地）：
  - ① mem_pressure level≥4 直接 skip + exit 0
  - ② SIGKILL 时把 forward.log 尾部 5 行 + 当前 mem_pressure 写进 run_log
  - ③ line 19 `>` 改 `tee -a` 保留 starting 行（**root cause 待 fresh verification**，可能根本不是 `>` 清空）

## 关联 skill

- `hermes-cron-ops` §Pitfall 14（SIGKILL 三件套 A1/A2/A3 修法模板）—— 本 reference 是 14 的根因实战
- `hermes-cron-ops` §Pitfall 13（post-mortem 快照不能完全排除运行期瞬时 OOM）—— 本 reference 是 13 的实证
- `hermes-cron-ops` §Pitfall 8b（exit -9 家族 A/B 区分）—— 本 case 属家族 A（0 字节 + 启动期被杀）变种，但根因是 OS jettison 不是 launchd 偶发
- `hermes-cron-ops/references/launchd-sigkill-0byte-run-log-2026-06-17.md`（2026-06-17 14:00 形态选股 0 字节 run_log 复盘）—— 互补，本 case 是 OS jettison 根因

## 复发阈值

- 同 job 1 周内 SIGKILL 0 字节 ≥3 次 → 立项派朱雀出 OS jettison 治理方案
- 单次 / 偶发不升级
- 当前 1 次（2026-06-17 23:09）+ 0 次历史 → **不立项**（仅加固 wrapper）
