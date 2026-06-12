# Cron Health Report — `runs/` Directory Blind Spot

**发现时间：** 2026-06-12 17:21 CST
**触发场景：** 大象被 cron tick 唤醒，运行 `cron_health_report.py --window-hours 24` 做健康巡检。

## 现象

```
## Cron 健康报告 2026-06-12
| Job ID | 类型 | 24h 运行次数 | 成功/失败/skipped | 成功率 | duration p95 | 最近错误 |
|---|---|---:|---:|---:|---:|---|
| crawl-01-midnight | agentTurn | 0 | 0/0/0 | - | - | - |
| crawl-02-morning | agentTurn | 0 | 0/0/0 | - | - | - |
| ... 共计 53 个 job，全部显示 0 次运行 |
```

但实际上系统在正常运行——`cron/output/` 下有 39 个 job 目录，当日已有 27 个 job 执行记录。

## 根因

`cron_health_report.py` 内部的数据扫描路径（`scan_runs()` 函数）硬编码为 `cron/runs/*.jsonl`：

```python
def recent_run_files(runs_dir: Path, cutoff_ms: int) -> list[Path]:
    ...
    for path in runs_dir.glob("*.jsonl"):    # 只扫 .jsonl
        ...
```

但 `cron/runs/` 目录**根本不存在**——系统从未创建过这个目录。实际 cron 执行记录存放在：

```
cron/output/<job-id>/<timestamp>.md
```

每个 job 一个子目录，内部是 Markdown 格式的会话输出文件。

## 影响

- `cron_health_report.py` 在所有环境下都显示 0 runs → 报告完全无用
- 所有 53 个 job 被显示为"从未运行过"，掩盖了真实执行状态
- 连续失败检测、p95 耗时统计等功能全部失效
- 但 cron 系统本身运行正常——问题仅在**监控/报告层**

## 诊断确认

```bash
# 查看实际输出目录（确认 cron 在运行）
ls -lt ~/.hermes/cron/output/ | head -10

# 确认 runs/ 目录不存在
ls -la ~/.hermes/cron/runs/        # → "No such file or directory"

# 检查代码中的硬编码路径
grep -rn 'runs/\|\.jsonl' ~/.hermes/scripts/cron_health_report.py | head -10
# L167: scan_runs(runs_dir / "runs", stats_by_id, cutoff_ms)
# L154-164: runs_dir.glob("*.jsonl")
```

## 修复方向

两种方案：

### 方案 A：创建 `runs/` 目录并写 .jsonl（侵入性）
修改 `cron/scheduler.py`，在每次 job 完成后向 `cron/runs/<job-id>.jsonl` 追加一行结构化事件记录。兼容现有 `cron_health_report.py`。

### 方案 B：修改 health report 读取 `output/` 目录（低侵入）
将 `scan_runs()` 改为从 `cron/output/` 目录读取 `.md` 文件并解析 YAML frontmatter 或首部元数据。但现有 cron output 文件格式不统一，解析成本高。

## 状态

- 截至 2026-06-12，该问题**未修复**
- 紧急度：低（cron 本身运行正常，仅监控不可用）
- 不影响 `cron_wake_idle_diagnosis` 和会话级健康巡检——这些直接从 `cron/output/` 查看
