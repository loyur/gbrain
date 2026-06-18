# Wiki 增量路由编译 5 窗口 Cron 集群 — SIGKILL 诊断 + 批量修立项参考

> **创建**：2026-06-18 05:20 窗口实战（大象首勘 + 补跑 + 收口）
> **触发条件**：wiki-compile 任何一个窗口 SIGKILL 失败 ≥2 次，准备派朱雀出 A1 wrapper 重试方案
> **价值**：直接给大象/朱雀一份"5 wrapper 集群 + 共享脚本"完整背景，免去每次重新勘察

---

## 1. 5 窗口 Cron 集群概览

5 个 wiki 增量路由编译窗口（cronjob list 中）共享同一脚本 `scripts/wiki_compile_router.py --domains all --tiers all --json` + 相同 wrapper 模板：

| schedule | job_id | wrapper path |
|---|---|---|
| `20 1 * * *` | `4f870ad3-cf6e-427f-b49b-37b17f24196a` | `scripts/cron/no_agent/4f870ad3-cf6e-427f-b49b-37b17f24196a.sh` |
| `20 5 * * *` | `821e3498-85a2-40e3-b145-5a3b8e78c292` | `scripts/cron/no_agent/821e3498-85a2-40e3-b145-5a3b8e78c292.sh` |
| `20 9 * * *` | `715139d4-f863-432c-9686-c764148425ed` | `scripts/cron/no_agent/715139d4-f863-432c-9686-c764148425ed.sh` |
| `20 13 * * *` | `bed995a5-962f-4a80-933e-7ba9b466f7e9` | `scripts/cron/no_agent/bed995a5-962f-4a80-933e-7ba9b466f7e9.sh` |
| `20 17 * * *` | `f0533c96-c285-4a78-a46f-5e5700b93e64` | `scripts/cron/no_agent/f0533c96-c285-4a78-a46f-5e5700b93e64.sh` |
| `20 21 * * *` | `9a016110-cf1b-43c9-acd4-00afaff68588` | `scripts/cron/no_agent/9a016110-cf1b-43c9-acd4-00afaff68588.sh` |
| `20 22 * * *` | `wiki-route-22-20-final` | `scripts/cron/no_agent/wiki-route-22-20-final.sh`（全等级路由，单独） |

注意：`wiki-route-22-20-final` 是**全等级路由**（调 `--tiers all`），与上面 5 个**增量路由**同脚本但不同 wrapper 用途。SIGKILL 时 6 个 wrapper 可能同时裸奔，**立项时 brief 应包含全部 6 个**。

## 2. 2026-06-18 05:20 实战时间线

| 时刻 | 事件 |
|---|---|
| 05:24:09 | 05:20 cron 触发，run_log 0 字节，output .md `exit 1`（实际是 SIGKILL 后的 python exit code） |
| 05:24-07:56 | 大象首勘 → 诊断家族 B SIGKILL（wiki_compile_router_cron.log 2.3MB 全历史，4/6 子任务 rc=-9，finance/compiled mtime 6/17 22:24 = 0 新增） |
| 07:56:35 | 派补跑（`cronjob run`） |
| 07:56:55 | run_log 创建 0 字节，wrapper mktemp 模板合法 `2IY57U` 真随机串 |
| 07:58:06 | output .md `exit -9`（直接 SIGKILL 指纹），**finance/compiled 0 新增** |
| 08:00 | 大象收口汇报主公：2 次 SIGKILL + 朱雀建议"不再派第 3 次，等 09:20 自然触发" |

## 3. 真伪产出鉴别 recipe

```bash
# 1. 看 finance/compiled mtime（首推，权威指针）
ls -lt /Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/ | head -3
# mtime 早于 cron 触发时间 = 本次任务 0 真实产出
# mtime 接近 cron 触发时间 = 部分成功

# 2. 看 plan 文件是否完整（次推，SIGKILL 截断检测）
python3 -c "import json; d=json.load(open('/Users/loyuruan/.hermes/state/compile_plans/wiki-route-parallel-finance-raw-20260618-0756.json')); print('ok:', d.get('ok'), 'plan_summary:', d.get('plan_summary'))"
# parse err = SIGKILL 中途截断

# 3. 看本次 output .md（直接指纹）
cat /Users/loyuruan/.hermes/cron/output/<job_id>/<timestamp>.md
# 期望 silent (empty output) = 成功
# "Script exited with code -9" = SIGKILL 失败

# 4. **不可信**：run_log / wiki_compile_router_cron.log / state/compile_plans/*.json 字节数
# 累积模式，2.3MB / 1.66MB 全是历史，新任务 SIGKILL 时本次输出 0 字节
```

## 4. 立项批量修 Brief 模板（派朱雀出方案时用）

```markdown
## 目标
修 wiki-compile-router 6 wrapper 集群的 A1 SIGKILL 自动重试，**批量**修。

## 背景
- 6 个 cron 共享 scripts/wiki_compile_router.py --domains all --tiers all --json
- wrapper 列表（按 schedule 排序）：
  1. 01:20 4f870ad3-cf6e-427f-b49b-37b17f24196a.sh
  2. 05:20 821e3498-85a2-40e3-b145-5a3b8e78c292.sh
  3. 09:20 715139d4-f863-432c-9686-c764148425ed.sh
  4. 13:20 bed995a5-962f-4a80-933e-7ba9b466f7e9.sh
  5. 17:20 f0533c96-c285-4a78-a46f-5e5700b93e64.sh
  6. 21:20 9a016110-cf1b-43c9-acd4-00afaff68588.sh
  7. 22:20 wiki-route-22-20-final.sh（全等级路由，单独 wrapper）

## 失败模式
2026-06-18 05:20 cron 连续 2 次 SIGKILL（05:24 + 07:58）。真伪产出判定：
- finance/compiled mtime 早于 cron 触发时间 = 0 新增
- plan 文件 JSON parse err = SIGKILL 截断
- run_log 0 字节（wrapper 把 stdout 重定向到 wiki_compile_router_cron.log 累积文件）

## 修法
A1 wrapper 外层 SIGKILL 自动重试 1 次（pitfall 14 模板）：
```bash
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  echo "[RETRY] exit -9 (SIGKILL), retrying once in 30s" >> "$run_log"
  sleep 30
  /bin/bash "$cmd_file" >>"$run_log" 2>&1
  rc=$?
fi
```

## 验证
1. `bash -n` 每个 wrapper 语法检查
2. 抽样 `bash <wrapper>.sh >/tmp/stdout.txt 2>/tmp/stderr.txt` 验证 silent
3. `cronjob run <job_id>` 跑一次验证
4. commit + git log 对账

## 观察期
1 周（5 个交易日 cron 执行），≥3 次 SIGKILL 0 误伤才标志"批量修成功"

## 不变量
- 修法只动 wrapper，不动 wiki_compile_router.py
- 不写 wrapper while 循环（防叠跑）
- 一次只补 1 次（pitfall 14 A1 模板）
```

## 5. 5 wrapper 集群 vs 单 wrapper 立项的反作用

| 立项方式 | 后果 |
|---|---|
| 修 1 个 wrapper（如只修 05:20） | 其他 5 个仍裸奔，下次 SIGKILL 仍会发生 |
| 修 6 个 wrapper（正确） | 集群全覆盖，下次 SIGKILL 90%+ 自愈 |

派青龙时 brief 必须明确写"6 wrapper 批量修"，否则青龙可能按 brief 范围只修 1 个。

## 6. 关键不变量

- 6 个 wrapper 共享同一 SIGKILL 风险 → 立项必须**批量**修
- `>> file 2>&1` 累积模式 → 字节数不可信，看 mtime
- plan_summary JSON 完整性 → SIGKILL 截断最可靠指纹
- 2 次 SIGKILL 后停止连派 → 等自然触发做第 3 次观察（pitfall 2a）
- 立项阈值：同集群 ≥3 次 SIGKILL 失败（pitfall 19）
