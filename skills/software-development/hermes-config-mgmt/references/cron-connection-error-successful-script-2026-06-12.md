# Case: crawl-03-noon "RuntimeError: Connection error" on successful script

## 症状
- Cron job `crawl-03-noon`（爬虫-午间）last_status=error
- last_error="RuntimeError: Connection error."
- 但底层日志显示所有子爬虫都跑完了，最终 `HERMES_CRAWLER_EXIT crawl-03-noon rc=0`

## 配置
- job_id: `crawl-03-noon`
- agentId: `qinglong`（青龙 profile）
- payload: agentTurn with `toolsAllow: ["exec"]`, `timeoutSeconds: 1200`
- schedule: `40 11 * * *`
- 脚本：`run_all_cron_launcher.sh crawl-03-noon`（爬zsxq/eastmoney/jinfutou/xueqiu）

## 日志分析（`~/.hermes/logs/system_crontab/crawl-03-noon.log`）
```
zsxq          degraded   421s     # 知识星球超时回退后完成
eastmoney_news degraded   421s    # 东方财富超时后完成
jinfutou_zsxq ok          421s     # 金斧头成功
xueqiu        degraded   282s     # 雪球 partial 5/6
```
总执行时间：crawl 脚本从 11:41:23 到 11:53:07 = **~704s**
cron agent session 超时：**~600s**（默认）

## 根因
Hermes cron agent 会话默认超时约 600s。爬虫脚本实际执行 ~700s，超过阈值后被调度层杀掉，误报 "Connection error"——不是网络连接失败，是 agent 会话生命周期超时。

## 修复
青龙 profile `.env` 追加 `HERMES_CRON_TIMEOUT=1200`：
```bash
echo 'HERMES_CRON_TIMEOUT=1200' >> ~/.hermes/profiles/qinglong/.env
```
同时将青龙 config.yaml 的 model/provider 锁定为 zai/glm-5.1（防止 routing 变化引入新问题）。

## 验证
手动补跑 `cronjob(action="run", job_id="crawl-03-noon")`，监控 WeChat 推送确认正常。

## 关键教训
- **"Connection error" 不一定是网络问题**——优先检查 agent 会话超时
- **脚本 rc=0 ≠ cron last_status=ok**——cron 调度层在超时后杀死 agent，最后 error 状态会覆盖脚本的成功退出码
- **payload.timeoutSeconds 只控制 agent 内单个 tool call 的超时**，agent 会话总超时由 `HERMES_CRON_TIMEOUT` 控制
