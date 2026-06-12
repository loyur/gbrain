# Weixin 投递限速 — 2026-06-12 实测与处理模式

> 补入 hermes-config-mgmt skill 的 references/，供 cron 健康巡检时参考。

## 2026-06-12 收盘后实测

**时间：** 2026-06-12（周五）16:07–16:08 CST

**涉及 job：**

| Job | agentId | 运行时间 | last_status | last_error | last_delivery_error |
|-----|---------|----------|-------------|------------|-------------------|
| wiki-review-notify | baihu | 2026-06-11T22:49 | ok | null | Weixin send failed: iLink sendmessage rate limited; cooldown active for 30.0s |
| 爬虫-盘后 (crawl-04-post-market) | qinglong | 2026-06-12T16:07 | ok | null | Weixin send failed: iLink sendmessage rate limited; cooldown active for 30.0s |

**产出物验证：**
- 爬虫-盘后：`~/.hermes/cron/output/crawl-04-post-market/2026-06-12_16-07-28.md` 存在 — 输出正常
- wiki-review-notify：`~/.hermes/cron/output/` 下该 job 的历史记录存在

**结论：** 两个 job 的执行均成功，Weixin 限速仅影响通知投递。`bestEffort: true` 模式下被限速是预期行为。

## 限速表现特征

```
delivery error: Weixin send failed: iLink sendmessage rate limited; cooldown active for 30.0s
```

- `cooldown active for 30.0s` — 触发频率太密，被 Weixin 服务端限速
- Hermes 框架标记为 `last_delivery_error`，**不影响 last_status 和 last_error**
- 同一 bot 短时间内投递多条通知时容易触发（如 16:03 trading-day-summary + 16:07 crawl-04-post-market 连续投递）

## 处理原则

| 条件 | 动作 |
|------|------|
| 单 job ≤ 2 次限速，last_status 有效 | 不报警 — best-effort 预期行为 |
| 同 job ≥ 3 次连续限速 | 关注 — 可能需要降低该 job 投递频率或换渠道 |
| 单轮限速但跨多个 job 同时出现 | 不报警 — 系统限速保护。一两个周期后恢复 |
| 投递限速 + job 本身失败 | 立即报告 — 任务和通知双丢 |

## 大象 cron 会话中如何避免重复报告

当大象在健康巡检中看到 Weixin 限速的 `last_delivery_error`：

1. **先看 last_status 和 last_error** — 两者正常则限速无害
2. **检查该 job 此前是否已被报告过** — 如果上一轮健康巡检（15 分钟内）已报告，本轮 [SILENT]
3. **检查是否为跨 job 连锁限速** — 多个 job 同时限速通常是同一 bot 的限速保护，不是单一 job 的问题
4. **报告标准**：只在首次发现 或 连续 3+ 轮限速 或 用户问到时才报告
