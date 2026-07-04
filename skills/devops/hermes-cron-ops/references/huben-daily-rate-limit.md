# 虎贲发帖每日限额行为

> 2026-07-04 实战排查记录

## 现象

主公发现「早上10点后没新帖子发布了」。检查 cron 日志发现 huben-forward-regular 持续运行（status=ok），但 `forwarded: 0`、`api_posted: 0`、`queued: 0`，`total_posts_today: 30` 不变。

## 根因

虎贲平台每日发帖上限 **30 条**（跨来源合计）。当天 07:00~10:30 已发满 30 条后，后续所有轮次静默跳过（`forwarded: 0`），无错误日志。

## 时间线（2026-07-04）

| 时间 | 转发 | 累计 | 备注 |
|------|------|------|------|
| 07:00 | 20 | 20 | 早高峰密集 |
| 07:30 | 1 | 21 | |
| 08:00 | 0 | 21 | |
| 08:30 | 7 | 28 | |
| 09:30 | 0 | 28 | |
| 10:30 | 2 | **30** | ⛔ 达上限 |
| 11:00~16:00 | 0 | 30 | 后续全部 forwarded=0 |

## 诊断方法

```bash
# 看今日各轮次的转发量
for f in ~/.hermes/logs/cron/no_agent/huben-forward-regular_20260704*.log; do
  echo -n "$(basename $f) "; grep -o '"forwarded": [0-9]*' "$f"; done

# 看 total_posts_today
grep -o '"total_posts_today": [0-9]*' ~/.hermes/logs/cron/no_agent/huben-forward-regular_20260704*.log | sort -u
```

## 判断标准

| 条件 | 结论 |
|------|------|
| `total_posts_today: 30` + `forwarded: 0` + status=ok | 每日限额触顶，**非故障** |
| `total_posts_today < 30` + `forwarded: 0` + status=ok | 队列无新内容（等待爬虫+提炼） |
| `total_posts_today < 30` + `forwarded: 0` + status=failed | 真故障，需排查 |

## 处理

- **非故障**：不做任何操作，等待次日 00:00 额度刷新
- 已提炼未转发的 24+ 条内容在队列中，次日自动继续转发
