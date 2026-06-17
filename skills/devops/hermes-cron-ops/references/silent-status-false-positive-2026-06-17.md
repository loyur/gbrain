# silent (empty output) 状态文件误报实战

**日期**：2026-06-17
**主公问题**："下午的散户情绪任务和每日信息汇总任务跑了吗？"
**实际状态**：两个任务**都跑成功了**，但 status file 误标 `silent (empty output)`

## 背景

主公每天下午会问"今天的任务跑了吗"，默认期望：
- 任务成功 → 飞书推送（如果他没收到推送就怀疑没跑）
- 任务失败 → 飞书报错

今天两个关键 no_agent 任务都"silent"——主公怀疑没跑。但实际：

1. **每日信息汇总 12:25（玄武增量-中午）`d2a1df47-...`**：
   - status: silent (empty output)
   - 实际产出：37 KB compiled 报告（12 章节），路径 `/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/每日信息汇总/2026-06-17.md`
   - stderr 飞书卡片：完整 12 章节概览 + 完整日报路径
   - 步骤状态：preprocess ✅ / append_raw ✅ / compile ✅ / finality_scan ✅ / deepseek_audit ❌（审计模块失败，不影响产出）
   - `last_delivery_error: null`（飞书已发成功）

2. **散户情绪 17:00（晚间）`retail-sentiment-a-share-1700`**：
   - status: silent (empty output)
   - 实际产出：50 KB compiled 报告，全板块情绪
   - stderr JSON：`{"ok": true, "raw_path": ..., "compiled_path": ..., "llm_ok": true}`
   - 100% 步骤成功
   - `last_delivery_error: null`（飞书已发成功）

## 根因

**cron runner 写 status file 时只看 stdout**，但这两个任务的设计是把内容写到：
- **stderr**：飞书卡片 JSON / 任务结果 JSON（飞书推送走这个）
- **文件**：wiki compiled / raw / state（持久化）
- **stdout**：空（任务设计如此，输出都走 stderr）

runner 把"stdout 空"标 `silent (empty output)`，但实际上 silent ≠ 失败——silent 也可能成功。

## 排查步骤（5 分钟内确认任务成功 vs 失败）

当看到 `silent (empty output)` 时，**不要直接判失败**，按顺序：

### 1. 查实际产出文件

```bash
# 每日信息汇总
ls -la "/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/每日信息汇总/$(date +%Y-%m-%d).md"

# 散户情绪
ls -la "/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/散户情绪/$(date +%Y-%m-%d).md"
```

文件存在 + mtime 在 cron 跑的时间范围内 = 任务成功。

### 2. 查 jobs.json `last_delivery_error`

```bash
grep -A 2 "retail-sentiment-a-share-1700\|每日信息汇总" ~/.hermes/cron/jobs.json | grep "last_delivery_error"
```

`null` = 飞书已发；非 null = 投递失败。

### 3. 查 stderr/run_log

```bash
LOG=$(ls -t ~/.hermes/logs/cron/no_agent/<job_id>_$(date +%Y%m%d)_*.log | head -1)
cat "$LOG"
```

stderr 段会有：
- 飞书卡片 JSON（每日信息汇总）：`{"msgtype": "interactive", "card": {...}}`
- 任务结果 JSON（散户情绪）：`{"ok": true, "raw_path": ..., "compiled_path": ..., "llm_ok": true}`

### 4. 查 raw 数据

```bash
ls -la ~/.hermes/skills/rainevo/memory/MacClaw/finance/raw/散户情绪/$(date +%Y-%m-%d)_evening.json
cat ~/.hermes/skills/rainevo/memory/MacClaw/finance/raw/散户情绪/$(date +%Y-%m-%d)_evening.json
```

看 `ok` / `llm_ok` / `compiled_path` 字段确认成功。

## 修复建议（未实施，立项阈值后考虑）

### 短期：silent 时快速排查（已有方法）

按上面 4 步排查，5 分钟内确认任务成功 vs 失败。

### 长期：cron runner 改进（立项后做）

runner 改 status file 判定逻辑：

```python
def determine_status(run_log_path, last_delivery_error, expected_outputs):
    """综合判定 silent vs error vs success"""
    if last_delivery_error is not None:
        return "error", last_delivery_error
    
    # 检查产出文件
    for path in expected_outputs:
        if os.path.exists(path) and os.path.getmtime(path) > job_start_time:
            return "success", None
    
    # 检查 stderr 有飞书卡片 / ok=true
    with open(run_log_path) as f:
        content = f.read()
    if '"ok": true' in content or '"msgtype": "interactive"' in content:
        return "success", None  # 静默成功（任务设计如此）
    
    return "silent (empty output)", None  # 真没产出
```

**实施风险**：涉及 runner 核心逻辑 + 5 profile cron 输出格式统一 + 兼容性测试——属 L4 立项，派朱雀出方案。

## 升级阈值

- 每周 silent 误报主公反馈 ≥ 3 次 → 立项派朱雀
- 单独一次（今天这次）→ 只排查 + 解释 + 写 reference（已做）
- 今天的 reference 就是这个升级路径的"前哨记录"

## 关联

- `hermes-cron-ops` SKILL.md Pitfall 12（主索引）
- `references/mktemp-residual-file-exists-2026-06-17.md`（cron output 0 字节的另一种根因）
- `references/launchd-sigkill-0byte-run-log-2026-06-17.md`（cron output 0 字节的另一种根因）

silent 误报 vs mktemp/launchd 是**两种独立**的 silent 模式：
- silent 误报：任务成功，输出走 stderr
- mktemp 坑：任务真没跑（wrapper 早退，run_log 0 字节）
- launchd SIGKILL：任务真没跑（macOS 杀进程，run_log 0 字节）

区分方法：**先 `ls -la run_log`**：
- run_log > 0 字节 + stderr 有内容 = silent 误报（任务成功）
- run_log = 0 字节 = mktemp 或 launchd（任务真没跑）
