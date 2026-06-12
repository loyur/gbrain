# exec → agentTurn prompt 转换实录（2026-06-12）

## 背景

主公发现"没看到任务摘要"——6个重要的 cron 报告任务产出 `[SILENT]`。

## 诊断流程

1. `cronjob(action='list')` → 55 个任务全部 active，last_status=ok
2. 读 `~/.hermes/cron/output/` 下各任务的输出文件 → 6 个任务返回 `[SILENT]`
3. 读 `jobs.json` → 发现这些任务的 `payload.message` 是 `exec:...` 格式而非 LLM prompt
4. 读已有 prompt 的任务（自动进化、白虎审查）→ 确认正确格式是 `payload.kind="agentTurn"` + `payload.message` 为纯文本 prompt

## 任务分类

由朱雀研究产出三层分类（55 个任务全部审查）：
- 🔴 **必须有摘要**（9 个）：6 个需修复 + 3 个已有 prompt 不动
- 🟡 **可以有摘要**（8 个）：已有 prompt 或 shell exec 保持现状
- ⚪ **不需要摘要**（38 个）：系统维护/数据同步/爬虫

## 修复的 6 个任务及其 prompt

### 1. trading-day-summary (交易日 16:00)
- job_id: `ed38ffb5-def6-474c-8872-4c1c2de426e3`
- prompt 结构：执行 SQL 查询当日行情 → 格式化输出 → 注意降级方案
- prompt 长度：1763 字

### 2. daily-a-share-review (交易日 19:30)
- job_id: `d4886774-5ece-4feb-a92c-5b990d7b3962`
- prompt 结构：运行复盘脚本 → 读输出提取关键数据 → 格式化报告
- prompt 长度：825 字

### 3. supremeformless-four-dimension-evening (每日 21:00)
- job_id: `3387f249-b906-4486-ba55-e230aa627aa5`
- prompt 结构：运行 evening_report_fused.py → 读 stdout+日志 → 结构化报告
- prompt 长度：852 字
- agentId 修正：qingshe → main

### 4. 每日信息汇总-早间 (每日 08:45)
- job_id: `68f17d30-5b09-471a-94bd-9087b67428e8`
- 执行 wiki_manager daily-info-incremental --window morning
- prompt 长度：436 字

### 5. 每日信息汇总-中午 (每日 12:25)
- job_id: `d2a1df47-44d2-4515-83e0-b865140cec4f`
- 执行 wiki_manager daily-info-incremental --window noon
- prompt 长度：426 字

### 6. 每日信息汇总-晚间 (每日 20:30)
- job_id: `97ed15dc-c3c7-4617-84ed-433c7228e8aa`
- 执行 wiki_manager daily-info-incremental --window evening
- prompt 长度：677 字

## 修复后主公飞书可收到的报告时间线

| 时间 | 报告 | 任务 |
|------|------|------|
| 08:45 | ☀️ 每日信息汇总-早间 | 每日信息汇总-早间 |
| 12:25 | 🌤️ 每日信息汇总-中午 | 每日信息汇总-中午 |
| 16:00 | 📅 交易日摘要 | trading-day-summary |
| 18:00 | 🔄 回望闭环节康检查 | 回望闭环节康检查 (已有) |
| 19:30 | 📋 A股每日复盘 | daily-a-share-review |
| 20:30 | 📰 每日信息汇总-晚间 | 每日信息汇总-晚间 |
| 21:00 | 🕘 大象无形晚间报告 | supremeformless-four-dimension-evening |
| 21:30 | 📊 评分效果验证 | 评分效果验证-闭环 (已有) |
| 周日10:30 | 📈 评分质量周报 | 评分质量周报-闭环 (已有) |

## 验证陷阱：`cronjob(action='run')` 不保证立即执行

修复后尝试用 `cronjob(action='run', job_id='68f17d30...')` 手动触发验证。调度器 `tick()` 运行后：

- ✅ `advance_next_run()` 执行，`next_run_at` 被推到明天 08:45
- ❌ `run_job()` 未实际启动，output 目录无新文件，`last_run_at` 未更新

原因：调度器 tick 的 `advance_next_run` 优先于 `run_job` 执行，防止崩溃后重复触发。手动触发不经过正常调度窗口。

**修复确认只需验证 `jobs.json` 中 prompt 正确 + `next_run_at` 指向未来时间，等下一周期自动生效。**

## 关键决策点

- 主公说"一些重要的任务才需要生成摘要报告" → 不是全部 55 个都需要，只选重要的
- 朱雀研究 → 主公确认"没问题，按朱雀方案落地" → 大象派工/自执行
- prompt 中嵌入了 shell 命令（terminal 执行）+ 降级方案（SQL 直接查询）

## 验证结果

修复后验证确认：
- agentId 全部修正：3 个 main、3 个 xuanwu
- 移除了 toolsAllow/lightContext 限制
- timeout 统一为 1800s
- 临时文件（fix_cron_prompts.py、hermes_cron_report.md）已清理
