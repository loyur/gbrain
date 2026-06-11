# Cron 路由异常案例：虎贲发帖-常规轮 (2026-06-11)

## 现象

`huben-forward-regular` job 配置 `agentId: "qingshe"`，但 Hermes cron dispatcher 将其路由到 **大象 (main/default)** profile，而非青蛇 (qingshe)。

## 证据

- **jobs.json 配置正确**：`agentId: "qingshe"`, `schedule: "0 7-23 * * *"`, `payload.kind: "agentTurn"`, `payload.message` 包含完整 shell 命令和日志路径
- **实际到达大象**：2026-06-11 18:02、19:08、21:00 三次运行均在 main profile 触发，大象输出 [SILENT]
- **日志文件缺失**：`/Users/loyuruan/.hermes/logs/system_crontab/huben-forward-regular.log` 不存在 → shell 脚本从未被调用
- **cron-heal-watcher 报告**：`cron-heal-watcher`（agentId: xuanwu）在 18:05 运行并检测到此问题，报告显示 `consecutive_failures: 1`, `total_heals: 4`, `last_success_time: 2026-06-10T22:04:14Z`

## 影响

- 当日 09:00~23:00 所有轮次（约 8 轮）的知识星球/韭研内容转发未执行
- 末轮补发 `huben-forward-final`（23:00, agentId: qingshe）也可能受同样影响

## 根因推测

Hermes cron dispatcher 的路由逻辑未能按 `agentId` 将 job 分发到对应 profile。可能的根因：

1. **Dispatcher 路由表未更新**：profile 精简后（config.yaml → ~30 行 override-only），dispatcher 可能仍使用旧的 profile 路径来解析 agent
2. **gateway 未重启**：profile config 变更后 gateway 未完全刷新，路由表仍为缓存
3. **agentId 解析逻辑缺陷**：dispatcher 对 `agentId: "qingshe"` 的解析可能回退到 main

## 恢复操作

- 2026-06-11 下午同步进行的 Hermes 配置清理（P1-Batch2）涉及 qingshe profile 精简 → 重启 gateway 后路由可能恢复正常
- 次日应验证 huben-forward-regular 的 07:00 轮次是否按预期到达青蛇

## 诊断命令

```bash
# 检查 jobs.json 中 huben 配置
python3 -c "
import json
data = json.load(open('/Users/loyuruan/.hermes/cron/jobs.json'))
for j in data.get('jobs', []):
    if 'huben' in j.get('id','').lower():
        print(f\"{j['name']}: agentId={j['agentId']}, last_status={j.get('last_status')}, last_run={j.get('last_run_at')}\")
"
```

```bash
# 检查日志文件是否存在
ls -la /Users/loyuruan/.hermes/logs/system_crontab/huben-forward-*.log 2>&1
```

```bash
# 查看 cron 输出文件
ls -lt /Users/loyuruan/.hermes/cron/output/huben-forward-regular/
```