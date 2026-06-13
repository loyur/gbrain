# Huben-Forward 浏览器认证过期 — 2026-06-13

## 症状

`huben-forward-regular` cron job 正常触发（`last_status: ok`），找到待发内容（5+25 条），但全部失败：
```
browser page shows join/paywall instead of writable group
```

## 根因

浏览器会话的 ZSXQ access_token 过期。页面显示「加入星球 ¥500」付费墙，非可写编辑区。

## Cookie 文件信息

- 路径：`~/.config/zsxq_cookies.json`
- 来源：`chrome_cdp_9223_huben_profile`（Chrome DevTools Protocol 端口 9223）
- 提取时间：`updated_at` 字段
- 过期情况：2026-06-13 会话使用的 token 是 6 月 7 日提取的（6 天前）

## 诊断清单

```bash
# 1. 检查 Cookie 文件时间
stat -f "%Sm" ~/.config/zsxq_cookies.json

# 2. 检查 Chrome CDP 进程
lsof -i :9223

# 3. 检查 debug 截图
ls ~/.hermes/logs/zsxq_browser_fallback/*join_paywall*/
cat ~/.hermes/logs/zsxq_browser_fallback/*join_paywall*/body_text.txt
```

## 修复步骤

1. 用户打开 Chrome → 访问 `wx.zsxq.com` → 进入虎贲中郎将
2. 确认登录态正常（可以手动发帖）
3. 通过 Chrome DevTools 提取 `zsxq_access_token`（localStorage 或 Cookie）
4. 更新 `~/.config/zsxq_cookies.json`：
   - 更新 `zsxq_access_token` 字段
   - 更新 `updated_at` 为当前时间
5. 验证：`cd ~/.hermes && FORWARD_ZSXQ_LIMIT=5 bash skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh`

## 与日期窗口问题的关系

此 session 中两个问题同时出现：
1. 日期窗口问题：`--no-use-pub-date-window` + 无 `--created-since-date` → 爬虫周末暂停后 0 条命中
2. Cookie 过期：修复日期窗口后，Browser auth 失效阻塞发送

**日期窗口问题**先暴露（13:00 跑出 0 条），**Cookie 问题**后暴露（补跑时发现 5+25 条待发但发不出）。
