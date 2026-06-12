# wiki-review-notify Broken pipe → no_agent script 修复

**日期：** 2026-06-12
**Job ID：** `f8cfe63e-ea12-46d2-9be4-1ebd35e11040`
**Schedule：** `30 22 * * *`（每日 22:30 CST）
**AgentId：** `xuanwu`

## 症状

Cron job 运行成功但 cron-heal-watcher 汇总显示：

```
⚠️ Cron job 'wiki-review-notify' failed:
RuntimeError: [Errno 32] Broken pipe
```

`last_status: "error"`，`last_error: "RuntimeError: [Errno 32] Broken pipe"`。

## 旧配置

```json
{
  "payload": {
    "kind": "agentTurn",
    "message": "这是确定性 cron 执行任务。只调用 exec 工具一次...\n\n```bash\n/bin/zsh -lc 'cd /Users/loyuruan/.hermes && /Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20 2>&1 || echo \"No pending reviews\"'\n```\n\n完成后汇报结果。",
    "thinking": "off",
    "timeoutSeconds": 7200,
    "lightContext": true,
    "toolsAllow": ["exec"]
  },
  "deliver": "weixin"
}
```

## 诊断

1. 命令在终端直接执行成功（返回 JSON report, exit code 0）
2. 错误仅在 cron runner 的 `lightContext` + `exec` 模式下复现
3. 根因：runner 通过 pipe 捕获子进程 stdout，pipe 提前关闭 → 子进程 SIGPIPE

## 修复

1. 创建 wrapper 脚本 `scripts/wiki_review_notify.sh`：
   ```bash
   #!/bin/bash
   cd /Users/loyuruan/.hermes
   /Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python -m skills.rainevo.wiki_manager notify-review --days 14 --limit 20 2>&1 || echo "No pending reviews"
   ```

2. 更新 cron job 为 no_agent script 模式：
   - `no_agent: true`
   - `script: "wiki_review_notify.sh"`
   - `deliver: "feishu"`（同步按主公要求更新投递渠道）

3. 验证：直接运行确认 exit code 0，输出正确 JSON。

## 新配置

```json
{
  "script": "wiki_review_notify.sh",
  "no_agent": true,
  "deliver": "feishu"
}
```

## 教训

- `lightContext + exec` 模式有 Broken pipe 风险，对确定性脚本任务应优先用 `no_agent=True` + `script` 模式
- 终端直接执行成功 ≠ cron 模式无问题（pipe 处理方式不同）
- 验证命令 `cd ~/.hermes && scripts/wiki_review_notify.sh` 确认 wrapper 本身正确
