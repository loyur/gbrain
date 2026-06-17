# 爬虫共享脚本执行权限丢失（`+x` 丢失）

> 适用症状：系统 crontab（HERMES_CRON_* 机制）报 `script is not executable: .../run_all.sh`；no-agent Hermes cron 运行成功（通过 `zsh -lc` 读取文件内容执行），但 HERMES_CRON_* 直接试图 exec 该文件。

## 1. 现象签名

| 证据 | 含义 |
|---|---|
| `cron/output/<job-id>/*.md` 显示 `Script exited with code 1` | 脚本失败 |
| 日志尾部含 `HERMES_CRON_FAILED ...: script is not executable: <sh-path>` | runner 直接 exec 时权限不足 |
| 同一 job 在其他时段（通过 no-agent 脚本）运行正常 | no-agent 机制通过 `zsh -lc "..."` 读取文件内容，不需要 `+x` |
| `ls -l <sh-path>` 显示 `-rw-r--r--`（无 x） | 权限确实丢失 |
| 其他爬虫 job（午夜/早间/午间）运行正常 | 通常只有单个脚本受影响 |

## 2. 根因

爬虫作业存在两套调度机制：

| 调度机制 | 调用方式 | 是否需要 `+x` |
|---|---|---|
| **HERMES_CRON_* 系统 crontab** | 直接在 launcher 中 exec `<path>/run_all.sh` | **是** — 需要 `chmod +x` |
| **no-agent Hermes cron** | 通过 `zsh -lc "bash -c '...run_all_cron_launcher.sh...'"` | **否** — zsh 读取文件内容，不依赖 exec bit |

当 `run_all.sh` 由于 `git checkout`、文件复制、版本回滚、权限漂移等原因丢失 `+x` 时，**只影响系统 crontab 通路**。no-agent cron 继续成功，造成"部分成功"的混淆表象。

## 3. 诊断流程

```bash
# 1. 确认是权限问题
rg 'script is not executable' /Users/loyuruan/.hermes/cron/output/crawl-*/2026*.md

# 2. 查看文件权限
ls -la /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_all.sh
# -rw-r--r--  → 缺 x

# 3. 确认同一文件 no-agent 机制可以运行（通过 no-agent wrapper 的 run_log）
cat /Users/loyuruan/.hermes/logs/cron/no_agent/crawl-04-post-market_20260616_*.log
# 应显示 HERMES_CRON_STARTED ...（系统 crontab 通路正常）

# 4. 检查同目录其他脚本是否也有权限问题
ls -la /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/*.sh
```

## 4. 修复

```bash
chmod +x /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_all.sh
```

**不必 git add/commit**——`skills/SupremeFormless/` 在 `.gitignore` 中。直接 `chmod +x` 即可，下次系统 crontab 调用时会自动通过。

## 5. 自愈模式

此问题通常会在 1-2 个调度周期内**自动自愈**：

1. **16:00** `crawl-04-post-market` 失败 — `script is not executable`
2. **~16:42** 某机制（系统 crontab launcher 的 retry 逻辑、或手动运维）执行 `chmod +x`
3. **17:55** 重跑成功 — 即使在 Hermes cron 中显示为 "silent (empty output)"，只要 `last_status="ok"` 即确认修复

```mermaid
timeline
    title 自愈流程
    16:00 : 首次失败 (not executable)
    16:00-16:42 : 系统 crontab retry 机制生效
    16:42 : chmod +x 自动修复
    17:55 : 重跑成功
```

**不重复派工**：如果 `last_status` 已是 `"ok"`，说明已自愈。

## 6. 与已有 pitfall 的关系

- **不是** `no_agent 工作目录陷阱`（相对路径解析错）——本场景是 exec bit，不是路径
- **不是** `no_agent 嵌套子进程超时`（孤儿 pgrp）—— exit code 不为 124/137
- **不是** `编码错误字节级诊断`（bash 3.2 吞字节）—— 错误消息不涉及 UTF-8 decode
- **独立问题**：只在 `HERMES_CRON_*` 系统 crontab 通路出现，no-agent 不受影响

## 7. 给下次 session 的提醒

1. **看到 `script is not executable` 直接看 `ls -l`**，不要追 complex shell 逻辑。文件存在但没 `x` 是最短诊断路径。
2. **检查同目录下其他共享脚本**——`run_all.sh` 和 `run_all_cron_launcher.sh` 可能同时丢权限。
3. **`chmod +x` 后不 git commit**——该路径在 `.gitignore` 中，`+x` 是本地文件系统属性，git 只跟踪模式的一部分。
4. **自愈后不派工**——如果 `last_status` 已是 `"ok"`，说明系统已自行处理。
