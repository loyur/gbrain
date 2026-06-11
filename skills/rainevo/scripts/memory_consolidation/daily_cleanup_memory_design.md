# daily_cleanup_memory.py — memory/ 目录日清理方案

> 设计者：白起 | 日期：2026-04-25
> Verdict: pass-with-note

## 1. 概述

当前 `memory/` 目录 598 个文件，17MB，缺乏自动化清理机制。
本脚本通过设定保留期对超期文件进行归档或删除。

## 2. 清理策略矩阵

| 目标子目录 | 匹配模式 | 保留期 | 处理方式 | 备注 |
|-----------|---------|--------|---------|------|
| `memory/daily/` | `*.md` | 30 天 | 归档 | 核心日记，含任务收口与事实 |
| `memory/debate/backfill/` | `*.md` | 7 天 | 删除 | 临时结果回填，无长期保留价值 |
| `memory/debate/results/` | `*.md` | 90 天 | 归档 | 晨会辩论决策报告，具中长期复盘价值 |
| `memory/dreaming/*/` | `*.md` (deep/light/rem) | 14 天 | 归档 | 梦境反思，保留两周供近期对比 |
| `memory/sessions/` | `*.md` | 30 天 | 删除 | 子会话摘要，保留一个月 |
| `memory/obsidian-export/wiki/*/` | `compiled_backup_*/` 目录 | 7 天 | 删除 | Wiki 编译产生的目录级备份 |
| `logs/` | `*.log` | 7 天 | 删除 | 系统运行日志，保留一周 |
| `memory/topic/` | `*.md` | 14 天(静默) | 归档 | 长期未修改的专题记录 |

**不需要处理的：** `memory/archive/`（已归档）、`memory/obsidian-export/wiki/compiled/`（核心知识）、`skills/rainevo/memory/wiki/ai/raw/`（原始数据）

## 3. 技术要点

### 3.1 归档逻辑
- 目标：`memory/archive/{子目录名}/{文件名}`
- 冲突：若目标已存在，重命名为 `{文件名}_{timestamp}.md`

### 3.2 判定规则
1. **日期优先**：从文件名正则解析 `YYYY-MM-DD` 或 `YYYYMMDD`
2. **修改时间兜底**：`os.path.getmtime()`

### 3.3 幂等性
- 重复运行不对已归档文件再次处理
- 清理后自动删除空目录（保留 archive/）

### 3.4 CLI 参数
- `--dry-run`：仅输出清单不执行
- `--force`：跳过确认直接执行

## 4. Cron 配置

```cron
0 3 * * * cd /Users/loyu/.hermes && /Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python skills/rainevo/scripts/memory_consolidation/daily_cleanup_memory.py >> logs/daily_cleanup_memory_cron.log 2>&1
```

## 5. 实现参考

```python
POLICIES = {
    "memory/daily": {"days": 30, "action": "archive"},
    "memory/debate/backfill": {"days": 7, "action": "delete"},
    "memory/debate/results": {"days": 90, "action": "archive"},
    "memory/dreaming": {"days": 14, "action": "archive"},
    "memory/sessions": {"days": 30, "action": "delete"},
    "logs": {"days": 7, "action": "delete"},
    "memory/topic": {"days": 14, "action": "archive"},
}
```
