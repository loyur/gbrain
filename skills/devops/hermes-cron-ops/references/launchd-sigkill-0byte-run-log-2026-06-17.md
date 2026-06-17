# launchd 偶发 SIGKILL → 0 字节 run_log 诊断 Recipe (2026-06-17)

## 指纹 (fingerprint)

cron 任务失败时同时满足以下**全部**条件，可判定为 macOS launchd 偶发 SIGKILL（**非 mktemp 坑**）：

1. `cron output/<job_id>/<date>.md` 显示 `Status: script failed` + `Script exited with code -9`
2. `~/.hermes/logs/cron/no_agent/<job_id>_<stamp>.log` **0 字节**
3. **wrapper 不用 mktemp**（用 `date +%Y%m%d_%H%M%S` 命名 / 写 PID 文件 / 完全不创建临时文件）—— `grep -n mktemp <wrapper>.sh` 无结果
4. `sysctl kern.memorystatus_vm_pressure_level` 返回 `1`（最低，正常）
5. `log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h --style compact` **无输出**（非 OOM）

如果第 3 条**不成立**（wrapper 用了 mktemp），去查 mktemp 残留 recipe：`references/mktemp-residual-file-exists-2026-06-17.md`。

## 与 mktemp 坑的区分（重要）

| 维度 | mktemp 坑 | launchd SIGKILL（本文） |
|---|---|---|
| wrapper 是否用 mktemp | 是（`mktemp -u template.XXXXXX.sh`） | 否 |
| 残留临时文件 | 有（`/var/folders/.../T/hermes-cron-*.XXXXXX.sh`） | 无 |
| 失败时间分布 | 持续每次撞残留 | 偶发（一天可能成功 N 次、失败 1 次） |
| 同一 wrapper 多次失败指纹 | 完全相同（字面路径） | 可能同 fingerprint 也可能不同 |
| 应急处理 | 清残留 + 补跑 + 立项改 wrapper 模板 | 直接补跑；不修 wrapper |
| 根因 | BSD mktemp 模板 `.XXXXXX.sh` 不替换 X | launchd 资源竞争 / 上轮残留 / Python 启动期跟 daemon 冲突 |

**关键判别**：第一步**必须** `grep mktemp wrapper.sh`，不能从 cron output 的字面错误信息推断（历史 output 可能停留在未修版本的格式）。

## 根因（推测）

macOS launchd 偶发 SIGKILL 进程的可能原因（按概率排序，2026-06-17 主公机器上未深查）：

1. **资源竞争**：cron 同一时刻多个 job 并发（爬虫、crawl、huben-forward、fusion-pending-drain），launchd 在内存紧张时主动杀低优先级进程
2. **上轮 spawn 残留**：launchd 上一轮 spawn 异常退出时未完全清理，导致新一轮 spawn 立即被杀
3. **Python 启动期冲突**：Python 3.14 + 某些 macOS daemon 在启动瞬间的 fork 冲突
4. **macOS jetsam 早期触发**：jetsam 触发条件比 `vm_pressure_level=1` 更早更敏感

**大象不深查根因**（边界）。本文只教"如何识别 + 应急"，根因研究是朱雀/白虎的活。

## 应急流程（5 步）

```bash
# 1. 确认 wrapper 不用 mktemp（必须先做）
grep -n mktemp ~/.hermes/scripts/cron/no_agent/<wrapper>.sh
# 期望：无输出

# 2. 确认非 OOM
sysctl kern.memorystatus_vm_pressure_level
# 期望：1
log show --predicate 'eventMessage CONTAINS "jetsam"' --last 1h --style compact
# 期望：空输出

# 3. 手动跑同命令验证脚本 OK（5-30s 即可）
cd ~/.hermes && timeout 60 python3 <crawler>.py --window <X> 2>&1 | tail -50
echo "EXIT=$?"
# 期望：EXIT=0 或 1（爬虫 silent success = exit 0 无输出 = 正常）

# 4. 补跑（cronjob run 是 fire-and-forget，不要直接 bash wrapper）
cronjob action=run job_id=<job_id>

# 5. 等 30-60s 后核验
sleep 60 && cat $(ls -t ~/.hermes/cron/output/<job_id>/*.md | head -1)
# 期望：Status: silent (empty output) = 成功
# 同时跑日志文件应有内容（不是 0 字节）：
ls -la ~/.hermes/logs/cron/no_agent/<job_id>_*.log | head -1
# 期望：size > 0

# 6. 验证产物已写入
ls -lt <产物路径>/<job_id>/ | head -3
# 期望：有今天日期的新文件
```

## 实际案例：2026-06-17 12:10 retail-sentiment-a-share-1210

| 步骤 | 结果 |
|---|---|
| 失败首查 | `2026-06-17_12-10-56.md` `Status: script failed, exit -9` |
| run_log | 0 字节（wrapper 失败在 echo 之前） |
| wrapper 内容 | `cd "$HERMES_HOME"; python3 scripts/crawlers/retail_sentiment_a_share.py --window midday`（**无 mktemp**） |
| grep mktemp wrapper | **无匹配**（确认非 mktemp 坑） |
| memory_pressure | `1`（正常） |
| log show jetsam | 空（非 OOM） |
| 手动跑 `python3 scripts/crawlers/retail_sentiment_a_share.py --window midday` | `EXIT=0`（脚本 OK） |
| 补跑后 output | `2026-06-17_12-27-03.md` `Status: silent (empty output)` |
| 补跑后 run_log | 264 字节（`{"ok": true, "llm_ok": true, ...}`） |
| 今日产物 | `finance/compiled/散户情绪/2026-06-17.md` 22KB + `finance/raw/散户情绪/2026-06-17_midday.json` 77KB |

## 历史指纹（2026-06-16 同时段，验证偶发性）

```
-rw-r--r--  1 loyuruan  staff    0 Jun 16 15:28 ...retail-sentiment-a-share-1210_20260616_152847.log
-rw-r--r--  1 loyuruan  staff    0 Jun 16 15:31 ...retail-sentiment-a-share-1210_20260616_153154.log
-rw-r--r--  1 loyuruan  staff  264 Jun 16 15:36 ...retail-sentiment-a-share-1210_20260616_153255.log
-rw-r--r--  1 loyuruan  staff  264 Jun 16 17:59 ...retail-sentiment-a-share-1210_20260616_175556.log
```

15:28 / 15:31 连续两次 0 字节 + 15:36 之后恢复 264 字节——典型偶发指纹。wrapper 在 15:36 之后没改过、自愈。

## 升级阈值（**不是大象的活，要立项**）

**触发条件**（全部满足才立项）：

- 同 fingerprint（一周内 `exit -9 + 0 字节 run_log + wrapper 不用 mktemp`）**≥3 次**
- 同一 job_id 或同类型 job 反复触发
- 补跑后下次定时仍会偶发（不是补跑后自愈）

**不升级**（单点 fire-fight 就够）：

- 单次失败 + 补跑后自愈
- 同一周内同 fingerprint <3 次
- 不同 job_id 偶发失败（说明是 launchd 整体问题，单 job 改 wrapper 无效）

**立项 Brief 关键内容**（主公偏好：incident → 立项 → 朱雀出方案 → 青龙执行）：

- 现象：macOS launchd 偶发杀 cron 进程，run_log 0 字节，exit -9，memory_pressure 正常
- 边界：wrapper 已验证 OK（手动跑通），不是脚本 bug
- 排查方向：① launchd 上轮 spawn 残留清理 ② macOS jetsam 早期触发条件 ③ Python 启动期 fork 冲突 ④ cron 同一时刻并发数（cron 11:40 / 12:00 / 12:10 三个 job 重叠）
- 验证：补跑恢复 + 一周内同 fingerprint <3 次 = 暂不立项

**不要大象自己改 wrapper**（hermes-cron-ops 边界：不做代码修复、不做根因研究，那是青龙/朱雀/白虎的活）。大象只做：诊断 + 应急补跑 + 立项触发。
