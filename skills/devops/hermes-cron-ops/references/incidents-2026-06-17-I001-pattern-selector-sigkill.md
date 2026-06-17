# 形态选股 cron SIGKILL — 2026-06-17 I-001 完整案例研究

> 立项文档：`~/.hermes/incidents/2026-06-17-I001-pattern-selector-sigkill.md`
> 朱雀方案：`~/.hermes/incidents/2026-06-17-I001-pattern-selector-sigkill.zhuque-plan.md`
> Wrapper 备份：`~/.hermes/incidents/2026-06-17-I001-wrapper-backup/`
> 主公偏好：incident → 立项 → 朱雀出方案 → 青龙执行的链式治理（2026-06-15 固化）

## 0. 一句话总结

形态选股 no_agent cron（job `9552b781-3306-4561-b86e-0ee6cb573aa5`）2026-06-17 18:45 调度后 Python 子进程被 SIGKILL（exit -9，130s 后被杀），同 wrapper 18:55 重跑成功。**当日数据完整**（cron.log 写入 34952 字节）。通过立项 → 朱雀方案 → 青龙执行 派工链，落地 4 模块治理：A1 wrapper 重试 + A2/A3 阶段日志+SIGTERM + B-mktemp 全量改 41 个 wrapper。

## 1. 完整时间线

| 时间 | 事件 | 证据 |
|---|---|---|
| 18:45:00 | cron 触发（`45 18 * * 0-4`） | jobs.json schedule |
| 18:45:14 | wrapper 启动 | log mtime `9552b781_20260617_184514.log` |
| 18:47:24 | wrapper 退出 exit_code=-9，duration 130s | output `2026-06-17_18-47-24.md` |
| 18:47:24 | bash 报告 `86608 Killed: 9`（Python 子进程 SIGKILL） | run_log 339 字节 |
| 18:55:16 | wrapper 二次启动（来源：cron-heal-watcher 自动补跑 / 手动 / 其他） | log mtime `9552b781_20260617_185516.log` |
| 18:57:13 | wrapper 退出 exit_code=0，status=ok | output `2026-06-17_18-57-13.md` |
| 18:57:13 | cron.log 写入完整结果：5530 → 827 → TOP 10 入选 + 板块推荐 | cron.log 34952 字节 |
| 19:13 | 主公"立项"指令 | 飞书 |
| 19:14 | 大象 立项登记 + 派朱雀 | 立项文档 + brief 文件 |
| 19:40 | 朱雀方案 PLAN_READY（286 行） | zhuque-plan.md |
| 19:43 | 青龙落地 commit `7e3d7857`（A1/A2/A3）+ commit `97c6f78d`（B-mktemp 41 wrapper） | git log |
| 19:46 | 大象 2 件套验收（bash -n + ast.parse + grep 残留） | 派工后 fresh verification |

## 2. 失败指纹（家族 B，非家族 A）

```
run_log (339 bytes):
/var/folders/x7/lvsbvx9j7q37z_7lcyp38w4h0000gn/T//hermes-cron-9552b781-3306-4561-b86e-0ee6cb573aa5.XXXXXX.sh: line 1: 86608 Killed: 9               PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python skills/SupremeFormless/stock_pool/pattern_selector.py >> logs/pattern_selector/cron.log 2>&1
```

- **`Killed: 9` 中 X 未替换**（字面路径）= macOS BSD mktemp 已知行为（坑 8a）
- **86608 = Python 子进程 PID**，bash 报告其被 signal 9 杀 = 外部进程对 PID 86608 发 SIGKILL
- **无 Python traceback** = 进程被外杀，不是脚本逻辑崩溃
- **同 wrapper 10 分钟后重跑成功**= 一过性，不稳定

## 3. 根因三候选（按可能性排序）

### R1 macOS launchd/RunningBoard 机会性 SIGKILL（~45%）

- 证据：bash 报子进程被 signal 9 杀 + 无 Python traceback + 重跑即好 + 本机已有同类记录（`launchd-sigkill-0byte-run-log-2026-06-17.md` 是启动期 0 字节家族，本案是运行中段 339 字节家族——**同家族不同点**）
- 反驳：launchd 案例多为 0 字节启动期；本案是 130s 后被杀，更像"运行中被 OS 选中"而非"启动期冲突"
- 验证：dtrace 需 sudo，主公机器权限未确认；如可锁定 sender=kernel/jetsamd 即可坐实

### R2 运行期瞬时资源压力（~30%）

- **关键纠正**：大象初始判断"已排除 OOM"被朱雀纠正（见 `hermes-cron-ops` 坑 13）
- 证据：5530 只逐条 SELECT + 827 候选 × 2 字段单条查询 + `_build_prototype_model(conn)` **每个候选都重建一次** = bursty 内存模式
- 反驳：post-mortem 快照显示 ~13GB free + pressure_level=1
- **真相**：快照都是**进程死后、内存释放后**采的；130s 窗口内瞬时峰值不可见
- 验证：复现时写 `ru_maxrss` 到 cron.log（已落地 A2 修法）→ 一周后从数据区分 R1 vs R2

### R3 mktemp 字面路径（直接 ~10%，级联放大器 100%）

- 直接死因：本案 cmd_file 已被 cat heredoc 写入并执行（339 字节 log 证明）→ **本次不是经典 File-exists**
- 级联放大器：SIGKILL 不可 trap → 字面文件残留 → 下次 cron 启动必撞 File exists → 0 字节失败（**确定性**）
- 必修：所有 ~41 个 wrapper 模板 `XXXXXX.sh` → `XXXXXX`（X 末尾、去后缀）

### R4 / R5 基本排除

- R4 psycopg 断连：会抛 OperationalError + traceback，本案无
- R5 runner 杀进程：timeout=1200s，130s 远未超时

## 4. 治理方案 A / B / C（朱雀原方案，最终落地 A + B-mktemp）

| 方案 | 子项 | 改法 | 本期落地 |
|---|---|---|---|
| **A1** | wrapper 外层重试 | `if rc==-9 \|\| rc==137` 时 sleep 30s 重试 1 次 | ✅ 仅形态选股 1 个 |
| **A2** | 分阶段 RSS 日志 | 三处 `[STAGE] rss=...KB elapsed=...s` | ✅ pattern_selector.py |
| **A3** | SIGTERM handler | `signal.signal(SIGTERM, ...)` 写 `[KILLED] by SIGTERM` | ✅ pattern_selector.py |
| **B-mktemp** | 批量改 41 wrapper | 模板 `XXXXXX.sh` → `XXXXXX` + 清字面残留 | ✅ 41 个 wrapper |
| B-perf | 缩短窗口 | 原型模型缓存 + 批量扫描 | ❌ 留第二期（psycopg2/v3 兼容性陷阱） |
| C | 前置 watchdog | pressure_level 预检测 + 后置 retry daemon | ❌ 留观察期再评估 |

## 5. 派工链（完整实战范本）

### 5.1 大象 立项登记（19:14）

**立项文档五段式**（可复用模板）：
1. **一句话结论**（状态行）
2. **事实链**（表格 + 原始输出摘录）
3. **已排除假设**（带证据）
4. **待评估假设**（优先级排序）
5. **派工 Brief**（目标 profile + 入口命令草稿）
6. **大象自检**（不执行、仅汇总）
7. **下一步**（主公决策 A/B/C）

### 5.2 派朱雀（19:14 → 19:40）

```bash
hermes --profile zhuque chat -q "$(cat /tmp/zhuque_brief_pattern_selector.md)" --yolo --cli -Q
```

**朱雀 brief 必含**：
- 任务定位（朱雀只研究不执行）
- 背景（事实摘要）
- 关键证据（已采集、可直接读文件验证）
- 已排除假设
- 待评估假设
- 需交付的输出（4 项：根因 + A/B/C 方案 + 验证设计 + 派青龙清单）
- 不变量（5 项：朱雀不执行/可验证/可回滚/低风险/不假设 100% 修复）
- 输出位置 + 末行 `PLAN_READY` 标志

**朱雀主动纠正 Brief 的两点**（实战）：
1. "捕获 SIGKILL" 不可行——SIGKILL 不可捕获，只能捕获 SIGTERM
2. "已排除 OOM" 证据不严密——事后快照排除不了运行期瞬时峰值

### 5.3 派青龙（19:43 → 19:46）

```bash
hermes --profile qinglong chat -q "$(cat /tmp/qinglong_brief_pattern_selector.md)" --yolo --cli -Q
```

**青龙 brief 必含**：
- 派工决策（主公已确认的 A/B 选项）
- 4 模块清单（每模块：文件/改法/验证/回滚）
- 关键陷阱（psycopg2/v3 兼容、mktemp 清残留、A1 推广边界、RSS 单位）
- 收口要求（review_gate + commit + 汇报）
- 派工边界（可做/不可做）

**青龙 commit 链**：
- `97c6f78d` fix(cron): no_agent wrapper mktemp 模板根治 + heal_state 废弃标注（41 wrapper + skill 文档 + session-archive schedule 修复）
- `7e3d7857` fix(cron): 形态选股 SIGKILL 治理（A1 wrapper 重试 + A2/A3 阶段日志+SIGTERM）

**青龙顺手修**（brief 之外）：
- `55b4f8ae` fix(cron): wrapper success 路径 echo 状态，消除 silent 误报（命中 `hermes-cron-ops` 坑 12）

### 5.4 大象 2 件套验收（19:46）

- ✅ `bash -n` 形态选股 wrapper 通过
- ✅ `ast.parse` pattern_selector.py 通过
- ✅ `grep mktemp.*\.XXXXXX\.sh` 无残留
- ✅ 备份目录存在
- ✅ review_gate 两 commit 都 PASS
- ✅ path 抽查：commit `git show --stat --name-only` 实际改动 = brief 允许路径

## 6. 关键陷阱（未来 session 必看）

### 6.1 psycopg v3 vs psycopg2 兼容性

- `pattern_selector.py` 用 **psycopg v3**（`import psycopg`）
- `calc_pnl_score_detail` 期望 **psycopg2** 连接（类型标注 `psycopg2.extensions.connection`）
- **不可透传 conn**——版本/类型不兼容
- A2/A3 只插 print + signal handler，**不动业务连接** → 安全
- B-perf（缩窗）涉及跨边界 → 留第二期，先验证 psycopg 兼容性

### 6.2 mktemp 清残留必先做

- 本次 SIGKILL 后 wrapper trap `cleanup EXIT` **不执行**（SIGKILL 不可 trap）
- 字面文件 `hermes-cron-9552b781...XXXXXX.sh` 极可能已残留
- 批量改之前**必须** `find` + `rm`，否则下次启动会撞 File exists → 0 字节失败

### 6.3 A1 仅上 1 个 wrapper 推广边界

- 朱雀建议先验证一周，避免一次性改 N 个 wrapper 引入回归
- 一周后若 0 次 SIGKILL 或偶发自愈 → 主公决策推广

### 6.4 RSS 单位

- macOS `ru_maxrss` 单位是 **KB**（不是 MB）
- A2 print 输出格式必须显式标注 `rss={...}KB`

## 7. 验证设计

### 7.1 复现

- 18:45 时段手动跑 pattern_selector.py
- 并行监控：
  - `log stream --predicate 'eventMessage CONTAINS "jetsam" OR sender == "RunningBoard"' --info`
  - `sudo dtrace -n 'proc:::signal-send /args[1]->pr_pid == <python_pid>/ {...}'`（需 sudo）
  - 脚本内每阶段 ru_maxrss 输出（证伪/证实 R2）
- 判定：复现 + dtrace sender=kernel/jetsamd → 坐实 R1/R2；RSS 飙升 → 偏 R2

### 7.2 证伪

- R3：改模板后跑一周，SIGKILL 仍可能偶发 → 证明 mktemp 非直接因
- R2：加 A2 后多次运行 RSS 峰值远低于物理内存阈值 → 偏 R1
- R5：查 runner 源码 + 130s < 1200s timeout → 排除

### 7.3 回归

- A1 重试：人为 `kill -9` 模拟 → wrapper 日志 `[RETRY]` + 最终 ok
- B-mktemp 批量：改完 `mktemp -u "...XXXXXX"` 返回随机串；`find` 无残留
- 一周统计：cron exit_code / duration 分布；无 0 字节 File-exists 失败；偶发 SIGKILL 被 A1 自愈

## 8. 观察期（1 周 / ≥5 个交易日）

下次 cron 跑（**2026-06-18 18:45**）即可触发第一次观察：

| 结果 | 动作 |
|---|---|
| 0 次 SIGKILL 或偶发自愈（A1 触发） | 收口；主公决策是否推广 A1 到其他 ~41 个 wrapper |
| 多次 SIGKILL + A2 日志显示 RSS 飙升 | 第二期做 B-perf（原型模型缓存 + 批量扫描） |
| 多次 SIGKILL 但 RSS 平稳 | 偏 R1 外部杀进程；第二期评估 C 前置 watchdog |

## 9. 不变量（不重复犯的纪律）

- 大象不执行业务、不复核、不 commit（按 SOUL.md）
- 立项 → 朱雀 → 青龙 → 大象 派工链 4 步不可越级
- "已排除 OOM" 必须写明证据采集时点 + 持续时间窗口（坑 13）
- SIGKILL 不可 trap（坑 8a 级联放大器机理）
- A1 推广必须先单点验证 1 周（坑 14）
- mktemp 改前必清残留（坑 8a + 实战 6.2）

## 10. 相关引用

- `hermes-cron-ops/SKILL.md` 坑 8a（mktemp + R3 级联）/ 坑 8b（SIGKILL 家族 A/B）/ 坑 13（post-mortem 快照限制）/ 坑 14（A1/A2/A3 三件套）
- `hermes-cron-ops/references/mktemp-residual-file-exists-2026-06-17.md`（mktemp 完整 recipe）
- `hermes-cron-ops/references/launchd-sigkill-0byte-run-log-2026-06-17.md`（SIGKILL 家族 A 0 字节案例）
- `hermes-cron-ops/references/silent-status-false-positive-2026-06-17.md`（silent 误报坑 12）
- `hermes-routing-brain/SKILL.md` Pitfall 47（cron 失败派工不分析）/ Pitfall 55（研究派朱雀不直分析）/ Pitfall 64（立项派工链完整模板）
- 立项文档：`~/.hermes/incidents/2026-06-17-I001-pattern-selector-sigkill.md`
- 朱雀方案：`~/.hermes/incidents/2026-06-17-I001-pattern-selector-sigkill.zhuque-plan.md`
- 备份：`~/.hermes/incidents/2026-06-17-I001-wrapper-backup/`
