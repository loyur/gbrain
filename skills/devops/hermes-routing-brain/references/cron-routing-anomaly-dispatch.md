# Cron 路由异常 → 转派流程

> Cron job 的 `agentId` 指向非 main profile，但被 Hermes cron engine 错误地路由到 大象（main/default profile）时，大象应执行的检测—转派—记录流程。

## 检测

当 cron 任务以如下方式启动时（Session ID 形如 `cron_<job_id>_<timestamp>`）：

1. 立即检查 `~/.hermes/cron/jobs.json` 中该 job 的 `agentId`
2. 如果 `agentId ≠ main`（如 `baihu`/`qinglong`/`xuanwu`/`zhuque`），则确认是路由异常
3. 读取 job 的 `payload.message` 了解任务内容
4. 检查 job 的 `last_run_at` / `last_status` 确认上次是否正常

## 转派流程

不要在大象 profile 自行执行任务（SOUL 红线：大象不执行业务/不复核）。通过终端转派到正确的 profile：

```bash
hermes --profile <正确profile> chat -q "<任务描述，从 job.payload.message 提取>"
```

- 如果任务需要交互/执行，用 `pty=true` 确保 CLI 可用
- 设置 `timeout` 合适值（参考 job 的 `timeoutSeconds`，但注意 600s 硬上限）
- 如任务过长，先写入临时文件再 cat

## 已知路由异常 Job

| job_id | name | agentId | 转派目标 | 首次发现 |
|---|---|---|---|---|
| `huben-forward-regular` | 虎贲发帖-常规轮 | qinglong | 青龙 | 2026-06-12 |
| `wiki-route-22-20-final` | Wiki 编译-全等级路由 窗口 22:20 | xuanwu | 玄武 | 2026-06-12 |
| `4ea7577b` | cron-heal-watcher | baihu | 白虎 | 2026-06-12 |
| `44239524` | 白虎日常代码审查 | baihu | 白虎 | 2026-06-24 |

如发现新的路由异常 job，请追加到此表。

## 历史案例

### 案例 1：白虎日常代码审查（2026-06-24）

Job `44239524`（schedule `55 16 * * *`）在 main profile 触发。

**大象动作**：
1. 通过 `gateway.error.log` 确认 session 前缀 `cron_44239524...` → 匹配已知 job
2. 验证 jobs.json 中 `agentId: "baihu"` → 路由异常确认
3. 读取 `payload.message`（"Review 整个 hermes workspace未提交代码变动"）
4. 通过 `hermes --profile baihu chat -q "执行白虎日常代码审查任务..."` 转派

**baihu profile 执行结果**：
- 装载 baihu-self-check + requesting-code-review skill
- 审查 16 modified + 5 untracked 文件
- 发现 wiki_manager 代码改动导致分类测试失败 → revert
- 通过 CRG + 27B（medium tier）review gate → PASS_WITH_NOTE
- 14 个清理后的文件 auto-commit: `623df7b1`
- Rainevo crystallize done
- 总耗时 ~600s（接近 timeout，建议 future 转派时拆分或优化）

## 边界

- **不要在大象 profile 执行任务**—对于 白虎日常代码审查这类 code review + commit 任务尤其危险
- **不要混用**：cron 路由异常 ≠ 主动派工路由。前者是 engine bug，后者是 dispatch 决策
- **转派后不回大象验收**：baihu profile 有独立闭环能力（review_gate + commit + 飞书回报）
- **注意 600s 超时**：如果任务预计 >8min，考虑拆分为多次或使用 background 模式