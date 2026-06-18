# Incident I-004 — wiki-route-22-20-final wrapper SIGKILL 漏修补修（I-002 集群 pitfall 19 全覆盖补完）

> **状态**：closed（已修复并 commit）
> **创建时间**：2026-06-18 ~09:32
> **严重度**：P2（未触发过的 cron job，但同模板风险）
> **触发指令**：I-002 补修青龙 plan §3 漏修（22:20 wrapper）→ 今日 combined 任务
> **关联**：
> - I-002 `incidents/2026-06-18-I002-wiki-compile-router-sigkill-batch.md`（同 SIGKILL 集群）

---

## 1. 根因

青龙 I-002 plan §3 判断"形态不同"未覆盖 22:20 wrapper，**实测同模板**。

05:20 wrapper（`821e3498...sh`）与 22:20 wrapper（`wiki-route-22-20-final.sh`）的 diff 仅差：
- `JOB_ID`/`JOB_NAME`
- `COMMAND_SHA256`
- log path
- `HERMES_CRON_OK` 标签（`wiki-compile-medium-0520` vs `wiki-compile-all-tiers`）

**模板完全一致**（mktemp + bash + rc + if/else 摘要模式），同属 SIGKILL 家族 B 风险未覆盖。

## 2. 证据

### 22:20 wrapper 原始内容（49 行，无 A1 block）

```bash
#!/usr/bin/env bash
set -uo pipefail
JOB_ID='wiki-route-22-20-final'
JOB_NAME='Wiki 编译-全等级路由 窗口 22:20'
...
# 无 A1 SIGKILL retry 块
```

### 05:20 wrapper（62 行，含 A1 block lines 28-40）

```bash
# === A1 SIGKILL retry (pitfall 14, 2026-06-18 I-002) ===
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  echo "[A1-retry] $(date -Iseconds) exit -9 (SIGKILL) detected, retrying once in 30s" >>"$run_log"
  sleep 30
  start=$SECONDS
  /bin/bash "$cmd_file" >>"$run_log" 2>&1
  rc=$?
  ...
fi
```

## 3. 修复

- **commit hash**：见下方 commit
- **改动**：`wiki-route-22-20-final.sh` 插入 A1 SIGKILL retry 块
- **diff**：14 行增量（与 05:20 wrapper 完全相同）

## 4. 教训

跨 wrapper 集群治理，**必须 grep 全量 `cmd_file` 模板特征**（mktemp + bash + rc + 摘要模式），不能凭目测判定"形态不同"。

批量检查命令：

```bash
# 找所有不含 A1-retry 但匹配 cmd_file 模板的 wrapper
grep -l 'mktemp.*hermes-cron' scripts/cron/no_agent/*.sh | xargs grep -L 'A1-retry' 2>/dev/null
```

## 5. 后续

- 本例 22:20 窗口尚未触发过 SIGKILL，A1 为预防性插入
- 无新建批量检查的紧急必要（已无其他已知漏修）
