# Cron SIGKILL — Redundant `--compile` Flag Pattern

## 故障特征

cron `zsxq-jych-attachment-ingest-1630` (知识星球附件本地提取+LLM摘要) 每日失败：

| 指标 | 值 |
|------|-----|
| **exit code** | 137 (SIGKILL) |
| **耗时** | ~678 秒 (11 分钟) |
| **run_log** | 含 `Killed: 9`，无 `early_stamp` 行（被 wrapper 的 `> "$run_log"` 覆盖） |
| **Python stdout 日志** | 0 字节（块缓冲未 flush 就被 kill） |
| **残留** | `run/locks/wiki-compile-router.lock` 目录未被清理 |

## 根因

no_agent wrapper 中的 Python 脚本携带 `--compile` 参数，触发 `wiki_compile_router.py --domains finance --tiers all`。该子进程用 `subprocess.run(cmd, capture_output=True, timeout=7200)` 执行，全量捕获 stdout+stderr 到 Python 内存，同时处理 ~24000 组 Finance Wiki 文件。在大量编译过程中被 macOS 发送 SIGKILL。

## 关键判断

**专属 wiki 编译 cron 已在其他时间窗口独立运行**（09:20 / 21:20 / 22:20），wrapper 中的 `--compile` 是冗余的。去掉即根治。

## 修复清单

1. **去掉 `--compile`** — cron wrapper 命令字符串中移除该 flag
2. **修复 `>` → `>>`** — wrapper 中 `/bin/bash "$cmd_file" > "$run_log" 2>&1` 改为 `>>`，保留 cron_guard 的 `early_stamp` 输出
3. **加入 `run_with_sigkill_retry`** — 把执行体封装为 `_run_pipeline` 函数，用 `cron_guard::run_with_sigkill_retry` 包装，SIGKILL 时 30s 后自动重试一次
4. **清除残留锁** — `rm -rf /Users/loyuruan/.hermes/run/locks/wiki-compile-router.lock`
5. **补跑积压** — 手动跑 `python run_zsxq_notebooklm_ingest.py --mode ingest --limit 5 --pretty` 补回当日未 ingest 的已就绪 job

## 验证

```bash
# 1. 确认 --compile 已移除
grep -- '--compile' scripts/cron/no_agent/zsxq-jych-attachment-ingest-1630.sh
# 应返回空

# 2. 确认 >> 已生效
grep '>>"\\$run_log"' scripts/cron/no_agent/zsxq-jych-attachment-ingest-1630.sh

# 3. 确认 run_with_sigkill_retry 已启用
grep 'run_with_sigkill_retry' scripts/cron/no_agent/zsxq-jych-attachment-ingest-1630.sh

# 4. 手动触发验证
cd ~/.hermes && PYTHONPATH=. skills/SupremeFormless/venv/bin/python \
  skills/SupremeFormless/scripts/crawling/run_zsxq_notebooklm_ingest.py \
  --mode run --pretty
# 期望：完成 ingest（无 compile 步骤），exit 0，stdout 含 ingested 字段

# 5. 锁已清理
ls -la ~/.hermes/run/locks/wiki-compile-router.lock 2>&1 | grep -q "No such file"
```

## 2026-07-10 实战

| 项目 | 说明 |
|------|------|
| **cron** | `zsxq-jych-attachment-ingest-1630`（每日 18:30） |
| **脚本** | `scripts/cron/no_agent/zsxq-jych-attachment-ingest-1630.sh` |
| **Python** | `skills/SupremeFormless/scripts/crawling/run_zsxq_notebooklm_ingest.py` |
| **系统** | macOS 26.5.1, 64GB RAM (压力 level=1 正常) |
| **前任运行** | 2026-07-09 成功（5077 bytes 日志，含 compile 完成） |
| **今日** | 被 kill，0 bytes 日志 |
