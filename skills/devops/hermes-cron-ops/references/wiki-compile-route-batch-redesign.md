# Wiki Compile Route Cron: Batch Sharding Redesign

> 2026-07-07 排查：6 个看似"从未触发"的 cron job 实际正常运行，但所有 job 跑完全相同的命令，无分片。

## 场景

Wiki 增量路由编译 cron（`scripts/rainevo.py compile route`）被拆成 6 个时间窗口的 cron job，声称"分批降低每次编译量"：

| 窗口 | Schedule |
|------|----------|
| 01:20 | `20 1 * * *` |
| 05:20 | `20 5 * * *` |
| 13:20 | `20 13 * * *` |
| 21:20 | `20 21 * * *` |
| 17:20→22:20 | `20 22 * * *`（与下面重复） |
| 22:20 全等级 | `20 22 * * *`（重复） |

## 问题 1：调度"不触发"的误判

外表症状：`cronjob action=list` 显示 `lastRunAt: "-"`（从未运行）。

**实际排查**：检查 `~/.hermes/logs/cron/no_agent/<job_id>_*.log` 发现存在大量历史运行日志，最后运行日志包含 `HERMES_CRON_OK`，说明脚本实际成功执行。

**根因**：`lastRunAt` 缺失 ≠ 没被调度过。调度器的 `get_due_jobs()` 只检查 `enabled` 和 `next_run_at` 两个字段。缺失 `state: "scheduled"` **不会**阻止调度。`mark_job_run` 在首次成功运行后会自动写入 `state`、`last_run_at`、`last_status`。

| 检查点 | 诊断意义 |
|--------|---------|
| `logs/cron/no_agent/<job_id>_*.log` 存在且含 `HERMES_CRON_OK` | ✅ 脚本确实成功执行 |
| `jobs.json` 中 `last_run_at` 缺失 | ⚠️ 可能是 `mark_job_run` 未写，或 `next_run_at` 尚未到达 |
| `cronjob action=list` 显示 `lastRunAt: "-"` | 🟡 显示层问题，最终来源同上 |

**排除项**：
- 缺失 `state` 字段 **不是** 调度被跳过的原因（调度器只读 `enabled` + `next_run_at`）
- wrapper 脚本格式与正常工作的 job 一致（模板相同）
- 7/6 全天的缺失可能是网关级别的抖动，非这批 job 独有

## 问题 2：全部跑相同命令，无真正分片

所有 6 个 wrapper 脚本的核心命令完全一致：
```bash
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python \
  scripts/rainevo.py compile route --domains all --tiers all --json
```

唯一区别是 wrapper 脚本末尾的 `HERMES_CRON_OK` 标签不同（如 `wiki-compile-low-0120` vs `wiki-compile-medium-0520`）。

**诊断命令**：提取所有 wrapper 的核心命令，逐行对比 `--domains` 和 `--tiers` 参数：
```bash
for f in ~/.hermes/scripts/cron/no_agent/4f870ad3*.sh \
          ~/.hermes/scripts/cron/no_agent/821e3498*.sh \
          ~/.hermes/scripts/cron/no_agent/bed995a5*.sh \
          ~/.hermes/scripts/cron/no_agent/9a016110*.sh \
          ~/.hermes/scripts/cron/no_agent/f0533c96*.sh \
          ~/.hermes/scripts/cron/no_agent/wiki-route-22-20-final.sh; do
    echo "=== $(basename $f) ==="
    grep -o 'python scripts/rainevo.py compile route.*' "$f" | head -1
done
```

**22:20 重复**：`f0533c96` 和 `wiki-route-22-20-final` 同一时间（22:20）、同一命令，完全冗余。

## `--since` 参数：真正分片的入口

`scripts/rainevo.py compile route --help` 显示支持 `--since` 参数：

```
--since SINCE  ISO8601 lower bound for source mtime
```

这意味着可以用 `--since` 按时间窗口真正分片：

| 窗口 | 命令示例 | 效果 |
|------|---------|------|
| 09:20 | `--since today 00:00 --domains finance --tiers parallel,high` | 编译 00:00-09:00 的增量 |
| 21:20 | `--since today 09:00 --domains finance --tiers parallel,high` | 编译 09:00-21:00 的增量 |
| 22:20 | `--since today 06:00 --domains all --tiers all` | 全量兜底 |

## 编译器增量幂等性

`skills/rainevo/wiki_manager/batch.py` 有完整的增量编译机制：

- **Manifest 检查**：compiled 目标文件旁有一个 `.xxx.manifest.json`，记录 `raw_files` 清单和 `last_compiled_at`
- **增量合并**：`llm_incremental_merge()` 函数将新 raw 内容与现有 compiled body 做差异合并
- **幂等跳过**：已有 manifest 且 raw 文件清单无变化时跳过
- **结论**：编译器本身已有增量幂等，多重相同命令的执行不会造成问题，但也是冗余的（存在不必要的开销）

## 设计原则

1. **真正分片**：用 `--since` 而不是靠同一命令多跑几次来"分批次"
2. **窗口配合内容节奏**：与每日信息汇总（09:00 + 20:50）节奏配合
3. **去重**：同一时间不能有两个 job 跑同一命令
4. **兜底保留**：晚间保留一个全量域兜底，但加 `--since` 避免全量空转

## 相关文件

- `~/.hermes/cron/jobs.json` — cron 引擎 job 定义
- `~/.hermes/scripts/cron/no_agent/` — wrapper 脚本
- `~/.hermes/scripts/rainevo.py` — compile route 入口
- `~/.hermes/skills/rainevo/wiki_manager/batch.py` — 增量编译核心
