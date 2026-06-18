# syspolicyd Memory Leak → Cascading SIGKILL (2026-06-18)

> 实测：macOS 26.5.1 syspolicyd 内存泄漏导致系统范围 SIGKILL，两个互不相关 cron 同时被杀。

## 症状特征（鉴别模板）

| 指标 | 值 |
|---|---|
| exit_code | -9 (SIGKILL) |
| run_log | 0 字节（OS 杀进程前没来得及 flush） |
| 同时间跨 cron | ✅ 多个 cron 在同一秒开始，同一秒被 SIGKILL |
| 跨 cron 关联性 | 无（互不依赖，共享同一 OS） |
| health_check | 单个 cron 的 health_check 输出 OK（stderr 有内容） |
| mktemp 模板 | 不涉及（或已根治） |

## 诊断步骤（看到 exit -9 + 0 字节 + 多 cron 同时被杀时必跑）

```bash
# 1. 确认跨 cron 同时性
ls -lat ~/.hermes/logs/cron/no_agent/huben-forward-regular_*.log | head
ls -lat ~/.hermes/logs/cron/no_agent/fusion-pending-drain_*.log | head

# 2. 查内存大块头（syspolicyd 正常 <100MB，异常时 >10GB）
ps auxc | sort -k4 -rn | head -10

# 3. 确认系 syspolicyd
ps auxc | grep syspolicyd
# RSS 预期：
#   正常: <100MB
#   异常: >5GB（本次实测 16GB = 23.8% 总内存）

# 4. 看系统 jetsam 事件（辅助证据，不是必须）
log show --predicate 'eventMessage CONTAINS "jetsam" OR (process CONTAINS "runningboardd" AND eventMessage CONTAINS "Ignoring")' --style compact --last 30m 2>/dev/null | head -20
```

## 根因

**macOS syspolicyd 进程内存泄漏**，正常 <100MB 的进程膨胀到 16GB（占 64GB 总量 23.8%），导致系统级内存紧张 → kernel 通过 launchd 频繁 SIGKILL 其他进程回收内存。

可能原因：
1. macOS 26.5.1 系统 bug
2. syspolicyd 数据库损坏
3. 安全策略数据量异常大

## 根因（2026-06-18 11:01 第二次 incident 后定位，H1 85% 置信度）

**重启不能修复**——这个结论直接推翻了原 §修复方案 中"重启（推荐）"的推荐。**第二次 incident 证据**：

- 主公在第一次 incident 后重启 macOS
- 重启后仅 2 小时（syspolicyd PID 679, started 09:18 → 11:01 之前），syspolicyd RSS 已从基线窜到 17GB
- 触发者：Codex Desktop / Cursor / Chrome 等启动时反复触发 Gatekeeper 评估
- 评估缓存不命中 → 评估结果（CDHash + YARA 扫描）在 syspolicyd 进程堆持续累积永不释放

**真正的根因（macOS 26.5.1 特定）**：

- syspolicyd 对某些经常访问的二进制反复执行 `stat64 → access → getattrlist` 循环（Codex 已确认 GitHub #25719，Cursor 论坛 #151601 报告相同模式）
- 每次评估不命中缓存 → 评估数据持续累积
- XProtect YARA 规则从 218 → 381 条（每次评估的计算/内存成本大幅上升）
- **重启只清 RAM，不清代码路径**——触发进程（Codex/Cursor/Chrome）重启后立刻又运行，评估循环立刻复现

## 修复方案（**2026-06-18 11:30 三步走，已主公实测验证**）

**第一步：禁用 Gatekeeper（打破评估循环根因）**

```bash
sudo spctl --master-disable
# ⚠️ macOS 26.5.1 新增 System Settings 确认门禁：
# 命令行会提示 "Globally disabling the assessment system needs to be confirmed in System Settings"
# 必须手动操作：系统设置 → 隐私与安全性 → 开发者工具 → 确认
spctl --status
# 预期: "assessments disabled"
```

**第二步：清零 syspolicyd（launchd 自动重启）**

```bash
sudo killall syspolicyd
sleep 5
ps -eo pid,rss,etime,comm | grep syspolicyd | grep -v grep
# 预期: 新 PID + RSS <500MB + etime <10s
# launchd 1-2s 内自动拉起新进程，新进程按"assessments disabled"启动
```

**第三步：cron 侧防护（即便 syspolicyd 再漏也保证 cron 不被 SIGKILL）**

参照 `huben-forward-final.sh` 已有模式，给其他 cron wrapper 加 mem_pressure 前置检查：

```bash
# 在 run_log 初始化后、health_check 之前插入：
_mem_lvl="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
if [ "$_mem_lvl" -ge 4 ] 2>/dev/null; then
  echo "[$(date -Iseconds)] SKIP forward: mem_pressure=$_mem_lvl (critical) — deferring" > "$run_log"
  exit 0
fi
if [ "$_mem_lvl" -ge 3 ] 2>/dev/null; then
  echo "[$(date -Iseconds)] WARN high memory pressure (level=$_mem_lvl), soft-degrade" >> "$run_log"
  export FORWARD_ZSXQ_LIMIT=80
fi
```

**已落地 commits**：
- `fc1be9b0` — huben-forward-regular.sh + fusion-pending-drain.sh 加 mem_pressure 防护
- 验证：dry-run 模拟 mem_pressure=1/3/4 三档全部正确（level=4 skip / level=3 cap / level=1 正常）

**旧方案修正**（对比"修复方案"原版本）：

| 旧方案 | 状态 | 备注 |
|---|---|---|
| ~~重启（推荐）~~ | **撤销** | 重启 2h 后复现到 17GB，证明是临时止血不是根治 |
| 仅杀 syspolicyd | **保留但非主路径** | killall 释放内存后 launchd 拉起新进程会按相同配置启动，仍会被触发者打回泄漏 |
| 升级 macOS | **保留为长期** | 苹果可能修也可能不修；不阻塞主路径 |

## 不变量

- syspolicyd 17GB = **触发者反复触发的循环累积**，**不是**一次性问题；重启不修复
- 多个 cron 同时 SIGKILL + 0 字节 log = **系统问题信号**，不是 wrapper 或业务代码问题
- post-mortem memory_pressure level=1 / vm_stat free pages 充足 ≠ 运行期无压力（同 pitfall 13）
- **macOS Tahoe (26.x) 安全类问题通用规律**：重启无效，必须切断触发源（disable Gatekeeper / 杀触发者进程 / xattr 隔离触发者）
- **spctl --master-disable 在 26.5.1 已不再纯 CLI 可执行**：必须 + System Settings 确认；老教程/老经验在这里失效
- 本 fingerprint 偶发（重启后不复发）不升级立项；1 周内 ≥3 次复发 = 立项排查 macOS 26.5.1 兼容性

## 实战案例

2026-06-18 11:00:43:
- huben-forward-regular: 0 字节 run_log，health_check OK，SIGKILL
- fusion-pending-drain: 0 字节 run_log（fusion 已跑完 auto_confirm 4 条，死在 retry_pending），SIGKILL
- ps auxc: syspolicyd RSS = 16GB (23.8%)，2 倍 > 第二名 Codex (0.9%)

---

## 2026-06-18 12:19 第三次 incident 重大更新：增长率翻倍 + 整机重启可能由 syspolicyd 触发

**新数据点**（**比前两次 incident 严重一个数量级**）：

| 指标 | 11:00 第一次 | 12:19 第三次 | 变化 |
|---|---|---|---|
| 触发场景 | 单点累积（2h 17GB） | **整机突然重启** | 升级 |
| syspolicyd 启动到 17GB 时间 | 2h | **未知**（被强重启） | 不可比 |
| **重启后 9 min 内 syspolicyd RSS** | n/a | **4.5GB**（80MB → 4,650,240 KB = 4.43GB in 9 min） | **极快增长率** |
| 重启前 grace shutdown 日志 | n/a | **空** | 强信号 |
| locationd unclean shutdown 报 | n/a | ✅ 12:19:20.831 报 | 强信号 |
| kernel panic 日志 | n/a | **空** | 不是 panic |
| 11:01 incident 后已执行的修复 | n/a | spctl --master-disable + sudo killall syspolicyd（11:30 主公实测） | 三步根治已执行 |

**关键结论**：

1. **三步根治不解决根因**（**新数据印证**）：11:30 主公执行 spctl + killall 后仅 ~49 min（11:30 → 12:19），syspolicyd 再次涨到临界（推测已超 5GB 触发系统看门狗强重启）。**killall 只是 reset 计数器**——触发者（Codex/Cursor/Chrome 等）持续运行，评估循环立刻复现。

2. **12:19 重启很可能由 syspolicyd 触发**（**强假设，未立项验证**）—— 证据链：
   - `unclean shutdown` 报（OS 强杀指纹）
   - 无 `previous shutdown` 日志（非 graceful）
   - 无 kernel panic
   - 重启后 syspolicyd 9 min 内 4.5GB（**增长极快**——之前观察 17GB in 2h 已经很快，本次更快）
   - 之前的 11:00 incident 已经有 17GB syspolicyd 病史

3. **增长率在加速**（**最严重信号**）：
   - 11:00 incident: 2h 17GB（基线 100MB → 17GB = 170 倍 / 2h = 85 倍/小时）
   - 12:19 incident: 9 min 4.5GB（基线 80MB → 4.5GB = 56 倍 / 9 min = **373 倍/小时**）
   - **增长率 4.4 倍加速** → 表明触发者评估循环的累积速度在变快（Codex 进程持续运行 / XProtect 规则增加 / 系统状态累积）

4. **不要轻易相信"已修复"**（**重要不变量**）：
   - 三步根治后 49 min 即复发 → 之前文档中"三步根治 = 主公实测验证"的措辞需降级
   - 真正的根治需要切断触发者（kill Codex/Cursor/Chrome 进程 + 禁止自启）或等待 macOS 26.x patch
   - **本 reference 中"修复方案"段的有效性**现在需加上前置条件：仅在 49 min 内有效

**更新后不变量**（**原不变量之上**）：

- syspolicyd 17GB = **触发者反复触发的循环累积**，**不是**一次性问题；重启不修复
- **三步根治只 reset 计数器，49 min 内复发**（新数据）—— 真正根治需切断触发者
- **增长率在加速**（11:00 85 倍/小时 → 12:19 373 倍/小时）—— 表明 root cause 在恶化，不是稳定
- **12:19 整机重启可能由 syspolicyd 触发**（强假设，待朱雀立项验证）—— 大象见 unclean shutdown + 9 min 4.5GB 必查

**大象 12:19 应急检查清单**（**新增 4 步**）：

```bash
# 1. uptime（确认刚重启）
uptime

# 2. 重启根因定位 4 步（避免误判为软件更新触发）
log show --predicate 'eventMessage CONTAINS "previous shutdown"' --last 24h --style compact 2>/dev/null | head -5
log show --predicate 'eventMessage CONTAINS "unclean shutdown"' --last 24h --style compact 2>/dev/null | head -5
log show --predicate 'eventMessage CONTAINS "panic"' --last 24h --style compact 2>/dev/null | head -5

# 3. syspolicyd 当前 RSS（确认根因家族 + 增长率）
ps -o pid,rss,etime,command -p $(pgrep syspolicyd | head -1)
# 9 min < RSS < 5GB = 极快增长 = 12:19 重启极可能是 syspolicyd 触发

# 4. 触发者进程（Codex / Cursor / Chrome / 其他反复触发 Gatekeeper 评估）
ps auxc | sort -k4 -rn | head -10
# 看除了 syspolicyd 外其他高内存进程，可能是触发者
```

**强假设立项条件**（满足任一即派朱雀）：

- syspolicyd 增长率持续加速（本次 4.4 倍）
- 12:19 重启 fingerprint 一周内出现 ≥ 2 次
- 主公明示"立项查根因"
- 触发者进程被识别（Codex 反复评估循环确认）

**实战背景**（2026-06-18 12:19-12:30）：

- 12:19 机器重启（uptime 1 min，load 29.87）
- 12:20 syspolicyd 80MB 启动（基线）
- 12:30 syspolicyd 4.5GB（**9 min** 内涨 56 倍）
- 主公说"我自己来查" → 大象让出调查权，未立项
- 大象同时报告 syspolicyd 4.5GB 紧急状况 + 给出 A/B/C 选项（killall / 立项 / 不动）
