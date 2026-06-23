# 从 `.env` 提取 API Key 给后台进程

## 问题

Hermes 的 `.env` 存储了 API Key（如 `GLM_API_KEY`、`ZHIPUAI_API_KEY`），但直接在前台 terminal 中做 `export KEY=*** ` 会被 bash 的 glob 展开 (`*** ` → 当前目录所有文件)，导致以下错误：

```
bash: export: `600': not a valid identifier
```

同样，`ZHIPUAI_API_KEY=*** <command>` 也会被展开。

## 方案：自包含 Shell 脚本

写一个临时脚本，在内部用 `grep` + `cut` 读取 `.env`，避免 bash 展开：

```bash
#!/usr/bin/env bash
set -euo pipefail

cd "$HOME/.hermes"

# 从 .env 提取 API Key
KEY=$(grep '^GLM_API_KEY=' .env | cut -d= -f2-)
export ZHIPUAI_API_KEY=***  # KEY 的值在脚本内，不会被展开
echo "ZHIPUAI_API_KEY set (len ${#ZHIPUAI_API_KEY})"

# 用 exec 使脚本成为目标进程（PID 继承，kill 正确）
exec timeout 900 gbrain embed --stale --batch-size 128 --max-concurrent 4 2>&1
```

### 关键点

| 要点 | 说明 |
|------|------|
| `grep '^KEY=' .env \| cut -d= -f2-` | 精准取 key=value 的值，不会因 `*** ` 被展开 |
| `set -euo pipefail` | 早期失败：grep 未匹配立即退出 |
| `exec command` | 替换当前进程为目标命令，PID 继承、信号正确穿透 |
| 前台先测试 | 先用 `timeout 60 script.sh` 在前台跑，确认进度输出正常 |
| 再后台 | 确认正常后 `terminal(background=true, notify_on_complete=true)` |

## 适用场景

- gbrain embed（一次性大量 API 调用，>5 分钟）
- 批量数据处理脚本（数据抓取、去重、入库）
- 任何需要 API Key 且运行时间 >3 分钟的后台进程
