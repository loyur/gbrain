# Cron 路由异常案例 3：cron-heal-watcher（exec: 负载，agentId: xuanwu）

> 2026-06-12 发现。与 huben、wiki 案例同源但负载形式不同。

## 任务信息

| 字段 | 值 |
|------|-----|
| job id | `4ea7577b-fdc6-4592-9a13-91c6a80fbdcc` |
| 名称 | cron-heal-watcher |
| agentId | `xuanwu` |
| 调度 | `0 */3 * * *`（每 3 小时整点，stagger 5min） |
| payload kind | `agentTurn` |
| payload message | `exec:/bin/zsh -lc 'set -euo pipefail; cd ... && .../cron_heal_watcher.py >> .../wiki_cron_heal_watcher.log 2>&1 && echo HERMES_CRON_OK cron-heal-watcher'` |
| toolsAllow | `["exec"]` |
| lightContext | `true` |
| 交付 | weixin |

## 路由异常表现

1. cron 系统将 `agentTurn` 派送到**主 profile（大象）**，而非 xuanwu。
2. 大象收到的不是一个直接的 shell 命令执行请求，而是一个**完整的 agent 会话**（在大象语境中醒来）。
3. `exec:` 前缀和 `toolsAllow: ["exec"]` 在大象的 cron 会话中无实际效果——大象不自动执行 shell 命令，而是进入对话模式。
4. 实际脚本 `cron_heal_watcher.py` **从未被调用**：日志文件 `wiki_cron_heal_watcher.log` 不存在或为空。

## 与 huben/wiki 案例的关键区别

| 维度 | huben / wiki | cron-heal-watcher |
|------|-------------|-------------------|
| payload 形式 | 文本 prompt（agent应主动解读执行） | `exec:` shell 命令前缀（设计为静默执行） |
| 预期工作模式 | agent 读取 prompt → 派工/执行 | shell 脚本后台运行 → 输出日志 |
| 路由失败后果 | agent 可能部分执行或[ SILENT ] | 脚本完全未运行，日志文件不存在 |
| 诊断信号 | 检查 cron 输出目录是否有执行记录 | 检查目标 log 文件是否存在 + 是否有 HERMES_CRON_OK 标记 |

## 错误日志证据

2026-06-12 各轮次 cron-heal-watcher 在 errors.log 中的记录：

```
# 03:07 轮 — zai token 过期 + 工具受限
06-12 03:05:45 deepseek 超时 (retry 1/3)
06-12 03:07:24 patch 被 Background review 拒绝 (non-whitelisted: patch)
06-12 03:07:24 last_status: ok (虚假正常：任务到大象但脚本未执行)

# 06:00 轮 — zai token 过期
06-12 06:00:48 HTTP 401 zai/glm-5.1 (token expired)
06-12 06:01:09-10 terminal 返回空 (grep 无匹配)
06-12 06:01:18 .tick.lock not found
06-12 06:01:54 terminal 返回空
```

## 诊断方法

与 huben/wiki 诊断一致（见 SKILL.md 主文），但增加一条：

```bash
# 检查目标日志是否存在（exec: 负载必须验证此文件）
ls -la ~/.hermes/logs/wiki_cron_heal_watcher.log 2>/dev/null
# 不存在 → 脚本从未执行
```

## 处理方式

已知问题（已持续多轮）。大象接收到该 cron-heal-watcher 任务时：
- 检查是否已有 cron-heal-watcher 之前的报告送达用户（weixin 渠道）
- 如果已有 → [SILENT] 避免重复通知
- 如果无 → 在报告中标注"脚本未执行"和"路由异常"

## last_status 陷阱

同 huben/wiki 案例：`last_status: "ok"` 不保证脚本执行。cron-heal-watcher 的
`last_run_at: 2026-06-12T03:07:04` 且 `last_status: "ok"`，但目标 log 文件不存在，
说明 `cron_heal_watcher.py` 未被调用。**验证产出文件才是唯一可靠的方式。**
