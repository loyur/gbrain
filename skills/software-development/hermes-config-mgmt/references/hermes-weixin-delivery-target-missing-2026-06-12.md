# hermes-weixin 投递目标缺失

> 发现于 2026-06-12 18:07 rainevo-maintain 健康巡检

## 现象

三个 main profile cron job 的 `delivery` 配置使用 channel `hermes-weixin`，但该投递目标未在 gateway 中注册，导致投递失败：

| Job ID | Name | Schedule | Delivery 配置 |
|--------|------|----------|--------------|
| `0b1d13eceee1` | 回望闭环健康检查 | 0 18 * * 1-5 | `channel: "hermes-weixin"`, `mode: "announce"` |
| `a8fc70e87d0d` | 评分效果验证-闭环 | 30 21 * * 1-5 | `channel: "hermes-weixin"`, `mode: "announce"` |
| `d24893ab9e12` | 评分质量周报-闭环 | 30 10 * * 0 | `channel: "hermes-weixin"`, `mode: "announce"` |

错误消息：
```
no delivery target resolved for deliver=hermes-weixin
```

## 根因

`hermes-weixin` 不是 gateway 注册的交付通道名称。对比正常 jobs 使用 `deliver: "weixin"`（直接字符串，无 `hermes-` 前缀），这些 job 的 delivery 配置中写了 `channel: "hermes-weixin"`。

## 影响范围

- Job 本身执行成功（`last_status: "ok"`）
- 仅投递失败 — 用户未收到报告
- 非信号丢失 — 输出文件已存在 `cron/output/<job-id>/` 目录中

## 修复建议

将三个 job 的 delivery channel 从 `"hermes-weixin"` 改为 `"weixin"`（去掉 `hermes-` 前缀）：

```bash
# 在 ~/.hermes/cron/jobs.json 中找到这三个 job 的 delivery 段，修改 channel
# "delivery": { "channel": "hermes-weixin", ... } → "delivery": { "channel": "weixin", ... }
```

## 验证

修改后可以手动触发测试：
```bash
hermes cron run 0b1d13eceee1
```
