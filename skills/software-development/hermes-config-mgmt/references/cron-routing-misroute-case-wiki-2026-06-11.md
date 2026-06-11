# Cron 路由异常案例：Wiki 编译-全等级路由 (2026-06-11)

## 现象

`wiki-route-22-20-final` job 配置 `agentId: "xuanwu"`，但 Hermes cron dispatcher 将其路由到 **大象 (main/default)** profile，而非玄武 (xuanwu)。

## 关键特征：false-positive `last_status: "ok"`

与 huben 案例不同，wiki-route 的 **前一次运行记录为 `last_status: "ok"`**，但实际是空跑（no-op）。这意味着：

| 项目 | 值 |
|---|---|
| `last_run_at` | `2026-06-11T22:21:36.941316+08:00` |
| `last_status` | `"ok"` ❌ **误导性** |
| `last_error` | `null` |
| 实际结果 | 大象无法执行脚本，未产生任何 compile plans 或日志 |

**教训：`last_status: "ok"` 不保证任务实际执行了。** 对于 `agentId` 非 `main` 的 cron job，必须额外验证产出。

## 证据

- **jobs.json 配置**：`agentId: "xuanwu"`，payload 是 `agentTurn` 类型，message 包含完整的 `python3 scripts/wiki_compile_router.py --domains all --tiers all --json` 命令、review gate、commit 步骤
- **实际到达大象**：2026-06-11 22:21 在 main profile 触发，大象无 exec 工具且不能跑业务脚本
- **产出缺失**：`logs/wiki_compile_router_cron.log` 不存在；`state/compile_plans/` 无 22:20 时段的计划文件
- **路有重试**：约 22:39 再次唤醒（可能是 Hermes cron 重试机制），大象通过 `delegate_task` 派工到含 terminal 的子代理，成功执行了编译

## 不同于 huben 案的关键差异

| 维度 | huben-forward-regular (2026-06-11) | wiki-route-22-20-final (2026-06-11) |
|---|---|---|
| 配置 agentId | `qingshe` | `xuanwu` |
| 前次状态 | 无 `last_status` / 异常 | **`last_status: "ok"`**（误导性） |
| 日志文件 | 不存在 | 不存在 |
| 恢复方式 | 等待 cron-heal-watcher / gateway restart | **大象 `delegate_task` 手动派工恢复** |
| payload 复杂度 | shell 命令执行 | shell 命令 + review gate + commit |
| 误判风险 | 低（大象直接 [SILENT]） | **中高**（`last_status: "ok"` 易误认为已执行） |

## 根因推测

与 huben 案例相同：Hermes cron dispatcher 的路由逻辑未能按 `agentId` 将 job 分发到对应 profile。`agentId` 字段在 cron jobs.json 中仅为**元数据标识**，不驱动实际的路由决策。

## 恢复操作

1. 检查 `last_status` 与 `output/` 目录证据是否一致
2. 如果 `last_status` 为 `"ok"` 但产出缺失，用 `delegate_task` 派工到含 terminal 的子代理执行
3. 如果 cron 凌晨窗口有依赖关系，需评估时间链是否断裂

## 诊断命令

```bash
# 检查 jobs.json 中 wiki 路由配置
python3 -c "
import json
data = json.load(open('/Users/loyuruan/.hermes/cron/jobs.json'))
for j in data.get('jobs', []):
    if 'wiki' in j.get('id','').lower():
        print(f\"{j['name']}: agentId={j['agentId']}, last_status={j.get('last_status')}, last_run={j.get('last_run_at')}\")
"

# 检查编译计划是否产生
ls -la /Users/loyuruan/.hermes/state/compile_plans/wiki-route-*-$(date +%Y%m%d)-22*.json 2>/dev/null
echo "---"
# 检查日志
ls -la /Users/loyuruan/.hermes/logs/wiki_compile_router_cron.log 2>/dev/null || echo "日志不存在 → 脚本未执行"

# 检查 lock 状态（脚本运行时不会出现）
ls -la /Users/loyuruan/.hermes/run/locks/wiki-compile-router.lock/ 2>/dev/null || echo "无锁 → 脚本未在运行"
```