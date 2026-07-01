# no_agent cron 日志小文件无限积累

## 问题

`~/.hermes/logs/cron/no_agent/` 目录有大量小日志文件（每个 cron 执行产生一个子目录 + 个位数 KB 的 log 文件），**累积到 1800+ 子目录**。

根因：`housekeep_hermes.py` 的 `rotate_logs()` 阈值是 **单个文件 ≥10MB** 才触发压缩轮转，而 no_agent 每次 cron 执行产生的小文件（通常几 KB）远不到阈值，**永远不会被轮转**。

## 症状

- `ls -la ~/.hermes/logs/cron/no_agent/` 显示 1800+ 条目
- `du -sh ~/.hermes/logs/cron/` 显示 ~16MB（磁盘影响小，但 inode 和 ls 性能持续恶化）
- 各子目录结构：`logs/cron/no_agent/<job_id>/<timestamp>.log`

## 影响评估

| 指标 | 当前值 | 年化估算 |
|------|--------|---------|
| 子目录数 | ~1,808 | ~6,500+/年 |
| 总大小 | ~16MB | ~60MB/年 |
| 对磁盘影响 | 极小 | 低 |
| 对 ls/list 性能 | 已可感知 | 持续恶化 |
| 对 macOS 文件系统事件 | 无明确影响 | 无 |

## 建议修复

### 方案 A：改 housekeep_hermes.py

在 `rotate_logs()` 中加时间阈值：`logs/cron/no_agent/` 下超过 **30 天**的子目录，无论大小直接清理。

```python
# 在 rotate_logs() 末尾追加
CRON_NO_AGENT_DIR = LOG_DIR / "cron" / "no_agent"
if CRON_NO_AGENT_DIR.exists():
    cutoff = datetime.now() - timedelta(days=30)
    for entry in CRON_NO_AGENT_DIR.iterdir():
        if not entry.is_dir():
            continue
        try:
            mtime = datetime.fromtimestamp(entry.stat().st_mtime)
            if mtime < cutoff:
                shutil.rmtree(entry)
                self.actions.append(Action("prune_cron_log", str(entry), f"age={(datetime.now()-mtime).days}d"))
        except FileNotFoundError:
            continue
```

### 方案 B：在现有 cron 清理脚本加 find 命令

每日 03:15 的 cron 清理（`459a5d6c`）中加一条：

```bash
find ~/.hermes/logs/cron/no_agent -maxdepth 1 -type d -mtime +30 -exec rm -rf {} + 2>/dev/null || true
```

### 方案 C：新建专用 cron

独立 cron：每周日 04:00 清理超过 30 天的 no_agent 日志子目录。

## 发现日期

2026-07-01，例行日志轮转审计时发现。
