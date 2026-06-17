---
incident_id: 2026-06-17-I001
title: 形态选股 cron SIGKILL — 立项登记
created_at: 2026-06-17T19:13+08:00
created_by: 大象(main)
status: open
severity: P2 (数据准确性受损 — 当日形态池产出延迟 ~10 分钟)
job_id: 9552b781-3306-4561-b86e-0ee6cb573aa5
job_name: 形态选股
next_owner: 朱雀(zhuque) — 出根因 + 治理方案
---

# 形态选股 cron SIGKILL — 立项

## 1. 一句话结论

形态选股 no_agent cron 在 06-17 18:45 调度后被 SIGKILL（exit -9），同一 wrapper 在 18:55 再次启动成功并产出完整结果（5530 → 827 → 10 入选）。**当日数据完整**，但失败 fingerprint 与已知 mktemp 坑高度相关，根因待朱雀确认。

## 2. 事实链（已验证）

| 时间 | 事件 | 证据 |
|---|---|---|
| 18:45:00 | cron 触发（`45 18 * * 0-4`） | `jobs.json` schedule |
| 18:45:14 | wrapper `9552b781...sh` 启动 | `logs/cron/no_agent/9552b781_20260617_184514.log` mtime |
| 18:47:24 | wrapper 退出 exit_code=-9（duration 130s） | `cron/output/9552b781/2026-06-17_18-47-24.md` |
| 18:47:24 | bash 报告 `86608 Killed: 9`（Python 子进程 SIGKILL） | `20260617_184514.log` 339 字节 |
| 18:55:16 | wrapper 二次启动（来源待确认 — 自动补跑 / cron-heal-watcher / 其他） | `20260617_185516.log` mtime |
| 18:57:13 | wrapper 退出 exit_code=0，status=ok | `20260617_18-57-13.md` |
| 18:57:13 | `logs/pattern_selector/cron.log` 写入完整结果：全市场 5530 → 形态匹配 827 → TOP 10 入选 + 板块推荐 | `cron.log` 34952 字节 |

### 关键命令输出（原始）

```
/var/folders/x7/lvsbvx9j7q37z_7lcyp38w4h0000gn/T//hermes-cron-9552b781-3306-4561-b86e-0ee6cb573aa5.XXXXXX.sh: line 1: 86608 Killed: 9               PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python skills/SupremeFormless/stock_pool/pattern_selector.py >> logs/pattern_selector/cron.log 2>&1
```

- `/var/folders/.../XXXXXX.sh` 中的 X **未被 mktemp 替换**（macOS BSD mktemp 在 `template.XXXXXX.suffix` 模式下不替换 X，路径是字面字符串）。
- 这意味着 cmd_file 路径不是随机的 → 跨多次 cron 启动可能产生残留/冲突（但本次 log 有 339 字节输出，说明 cmd_file 内容已被 cat heredoc 写入并执行 — **mktemp 字面路径不是本次失败的直接原因**）。

## 3. 已排除的假设

| 假设 | 验证方式 | 结果 |
|---|---|---|
| OOM jetsam 杀进程 | `sysctl kern.memorystatus_vm_pressure_level` | **1（正常，非 critical）**；`log show ... 'jetsam' --last 2h` 无 Python 相关 jetsam 记录 |
| mktemp File exists 导致 cmd_file 空 | log size 检查 | log 339 字节，cmd_file 内容已被 cat heredoc 写入并执行 |
| 调度配置错误 | jobs.json 检查 | schedule `45 18 * * 0-4`、agent=qingshe、timeout=1200s 均正常 |
| Python 脚本逻辑崩溃（assert / exception） | log 内容 | log 仅一行 bash 报告 "Killed: 9"，无 Python traceback |

## 4. 待朱雀评估的假设

1. **macOS RunningBoard / launchd 偶发 SIGKILL（非 OOM）**
   - log show 中可见多个非内存压力 SIGKILL 记录（"is not RunningBoard jetsam managed"）
   - macOS Sonoma 在 launchd-managed 进程启动期偶发 SIGKILL
   - 命中条件：Python 子进程在 130s 内被杀（与 cron 启动窗口重叠）

2. **psycopg 连接被强制断开**
   - pattern_selector.py 用 psycopg 连 DB；DB 长连接 idle 超时可能触发 SIGKILL
   - 但 wrapper 是 1200s timeout，130s 内被 SIGKILL 不符合 idle 超时模式

3. **mktemp 字面路径引发的次生影响**
   - X 未替换导致每次 cron 启动都用同一路径 → wrapper 启动时 trap 删上次的 cmd_file → 在 cleanup 时间窗口内可能触发 bash signal forwarding
   - 需要进一步证据（当前 trap `cleanup EXIT` 应该安全）

4. **同日其他 cron 启动干扰**
   - 18:45 同时段有 `hindsight-verified-score-calc`（17:00）、`hindsight-s73-auto-close-loop`（16:30）已结束
   - 需要查同时段 18:40-18:50 所有 cron 启动记录，看是否有资源争抢

5. **scripts/cron/no_agent/*.sh ~30 个 wrapper 共用 mktemp 字面路径模式**
   - skill `hermes-cron-ops` 已记录此为**已知根因**（坑 8a）
   - 但本次失败**不直接由 mktemp 引起**（cmd_file 内容已写入）
   - 这意味着 SIGKILL 与 mktemp 坑可能同时存在但独立触发

## 5. 历史 fingerprint（最近 7 天）

| 日期 | 时间 | exit_code | log_size | 备注 |
|---|---|---|---|---|
| 06-11 | 18:50 | ok | 2694 | 正常产出 |
| 06-14 | 18:45 | ok | 536 | 正常产出 |
| 06-15 | 18:47 | ok | 537 | 正常产出 |
| 06-15 | 20:28 | ok | 537 | 正常产出 |
| 06-15 | 20:31 | ok | 537 | 正常产出 |
| 06-16 | 18:47 | silent/empty | 32 | Python stdout 空（被重定向到 cron.log），wrapper echo OK |
| **06-17** | **18:47** | **-9** | **339** | **本次失败 — bash Killed: 9** |
| 06-17 | 18:57 | ok | 32 | 重跑成功，cron.log 完整产出 |

**频率**：本周（06-11 ~ 06-17）共 8 次执行，1 次 SIGKILL（本次）。**未达到 skill 文档"一周 ≥3 次同 fingerprint"立项阈值**，但主公 2026-06-17 19:13 明确指令立项，按主公指令升格处理。

## 6. 派工 Brief（待主公确认后派朱雀）

**目标 profile**: 朱雀 (zhuque)
**任务级别**: L4（特难 — 根因 + 治理方案）
**入口命令**（草稿，等主公确认）:
```bash
hermes --profile zhuque chat -q "$(cat <<'BRIEF'
你是朱雀。任务：分析形态选股 cron SIGKILL 根因 + 输出治理方案。

事实摘要：
- 06-17 18:45 cron 启动 → 18:47 Python 子进程 SIGKILL（exit -9，duration 130s）
- 同 wrapper 18:55 重跑成功（exit 0）
- log 文件路径：`/Users/loyuruan/.hermes/logs/cron/no_agent/9552b781-3306-4561-b86e-0ee6cb573aa5_20260617_184514.log`
- log 内容：bash 报告 `86608 Killed: 9`，无 Python traceback
- wrapper：`/Users/loyuruan/.hermes/scripts/cron/no_agent/9552b781-3306-4561-b86e-0ee6cb573aa5.sh`
- Python 脚本：`/Users/loyuruan/.hermes/skills/SupremeFormless/stock_pool/pattern_selector.py`
- 系统状态：kern.memorystatus_vm_pressure_level=1（非 OOM），log show jetsam 无 Python 相关
- mktemp 模板：`hermes-cron-9552b781...XXXXXX.sh`（X 不在末尾，macOS BSD mktemp 不替换 X）

需交付：
1. 根因诊断（区分 mktemp 字面路径 / launchd SIGKILL / psycopg 断连 / 其他）
2. 治理方案 A（最小改动：补日志 + 加重试）/ 方案 B（结构性：批量修 wrapper + Python 内部捕获信号 + 资源限制）/ 方案 C（兜底：cron 调度前置 watchdog）
3. 验证设计：如何复现 + 如何证伪
4. 派青龙执行清单（按你选定方案细化）

立项文档：/Users/loyuruan/.hermes/incidents/2026-06-17-I001-pattern-selector-sigkill.md
主公期望：朱雀方案默认落地（按 rules/routing.md），大象派青龙执行。
BRIEF
)" --yolo --cli -Q
```

## 7. 大象自检（不执行，仅汇总）

- ✅ 不写代码、不改配置、不跑业务脚本 — 仅事实勘察 + 立项登记
- ✅ 证据完整：log 路径、时间戳、原始输出、系统状态快照均已采集
- ✅ 未派工：等待主公确认 Brief 是否派朱雀
- ✅ 不假设根因：未自行判定 SIGKILL 原因，留给朱雀

## 8. 下一步（建议主公决策）

**朱雀建议**：派朱雀走 L4 流程 — 朱雀出根因 + A/B/C 方案 + 验证设计 → 大象收方案 → 派青龙执行。

- A 派朱雀（推荐）：完整根因 + 治理方案，预计 30-60 分钟
- B 仅补日志加重试（最小改动）：跳过朱雀，大象直接派青龙（青龙需 10-15 分钟），但**不解决根因**，下次同 fingerprint 还会出现
- C 不立项、仅标记观察：等同下次 SIGKILL 一周 ≥3 次后再立（skill 默认阈值）

主公 2026-06-17 19:13 明确"立项"，大象默认走 A 路径，请确认是否派朱雀。
## §9. 执行回执

| 阶段 | 角色 | commit | 文件数 | 内容 | 验证 |
|---|---|---|---|---|---|
| silent 误报消除 | 青龙 | 55b4f8ae | 45 wrapper | success 路径 echo status=ok | bash -n 全过 |
| B-mktemp 根治 | 青龙 | 97c6f78d | 41 wrapper + 1 skill + 1 jobs.json | .XXXXXX.sh → .XXXXXX | grep 干净 |
| A1/A2/A3 韧性 | 青龙 | 7e3d7857 | 1 wrapper + 1 py | SIGKILL 重试 + 阶段日志 + SIGTERM | review_gate PASS |
| 大象验收 | 大象 | — | — | bash 语法 + grep + review_gate | PASS 19:46 |
| Crystallize 收口 | 青龙 | 783b7a60 | SKILL.md | §7/§8a 根治状态更新 + §12 wrapper 层缓解注记 | review_gate PASS |

## §10. 观察期（1 周 / ≥5 个交易日）

- **起算**：2026-06-17 19:46（验收 PASS）
- **截止**：2026-06-24 18:57（第 5 个交易日形态选股执行后）
- **交易日**：06-18(四) / 06-19(五) / 06-22(一) / 06-23(二) / 06-24(三)
- **跟踪对象**：形态选股 job_id=9552b781
- **跟踪机制**：大象人工巡检（每日收盘后问"今天形态选股跑了吗"时查）
  - 1. `ls -lt ~/.hermes/cron/output/9552b781*/ | head -2` → 今日有无执行
  - 2. 读最新 output .md → status 是否 ok
  - 3. 若 status=ok → 检查 `tail -5 logs/pattern_selector/cron.log` 有无 `[STAGE]` 行（A2 日志）
  - 4. 若 status=failed → 按 SKILL.md 诊断表分诊

## §11. 关闭条件

满足以下**全部**条件 → status 改 closed：
1. 观察期内形态选股 ≥5 次执行，0 次 exit=-9 **或**偶发 exit=-9 被 A1 自愈（cron output status=ok）
2. 观察期内无 mktemp File exists 失败（`grep mktemp.*File.exists` 在 cron output 无命中）
3. 观察期内无 silent 误报（形态选股 cron output 非 silent，因 55b4f8ae echo status=ok）
4. A2 阶段日志数据已采集（cron.log 有 `[STAGE]` 行），可用于 R1 vs R2 判定

## §12. 本次未做但需跟踪的事项

| 事项 | 触发条件 | 升级路径 |
|---|---|---|
| **B-perf（缩窗）** | A2 日志显示 RSS 峰值高（偏向 R2） | 立项 I-002 → 朱雀出 B-perf 方案（原型模型缓存 + 批量扫描）→ 青龙执行 |
| **A1 推广** | 形态选股单点验证 ≥1 周 + 0 次 SIGKILL / 自愈无误伤 | 按 §14 可推广条件，推广到其他长跑 cron（需逐个评估，非批量） |
| **C watchdog** | 观察期内 ≥3 次 SIGKILL 且 A1 自愈失败 | 立项 → 朱雀评估 C 的 pre-flight + auto-retry daemon |
| **dtrace 复现实验** | 需精确锁定 signal 发送者（R1 vs R2） | 需 sudo；在 18:45 时段手动跑 + dtrace 捕获；非紧急，可择期 |
| **runner 层 silent 根治** | §12 silent 误报在其他 wrapper 仍出现 | 立项 → 朱雀出 cron runner status 判定改进方案 |
