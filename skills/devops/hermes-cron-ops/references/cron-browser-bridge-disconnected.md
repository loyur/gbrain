# opencli Browser Bridge 断连修复

> opencli 爬虫（小红书、雪球）依赖 Chrome 中的 Browser Bridge 扩展。Chrome 进程退出后扩展自动断连，所有依托 opencli 的爬虫返回空数据，并报 exit code 3。

## 症状

### cron job 层面

- `last_status: "error"`，exit code 3
- 脚本日志输出（`.json`）含：

```json
{"ok": false, "no_usable_data": true, "causes": [{"source": "xiaohongshu", "stage": "search", "kind": "browser_bridge"}]}
```

- `retail_sentiment_a_share.py` 的 `has_usable_data()` 判定失败 → 写失败段到 Wiki + exit 3

### opencli 层面

```bash
opencli doctor
# → [MISSING] Extension: not connected
# → [FAIL] Connectivity: failed (Browser Bridge extension not connected)
```

### Chrome 层面

```bash
pgrep -fl -i "chrome\|chromium\|Google Chrome"
# → 空（Chrome 进程不存在）
```

## 根因

Chrome 进程意外退出（OOM / macOS jetsam / 手动关闭 / 重启）→ Browser Bridge 扩展失联 → `opencli daemon` 无法代理浏览器请求 → 所有爬虫（小红书搜索+正文+评论、雪球等）请求全部返回空。

## 修复

```bash
# 1. 确认 opencli 扩展路径
ls ~/.opencli/extensions/opencli-extension-*/manifest.json
# → /Users/loyuruan/.opencli/extensions/opencli-extension-v1.0.15/manifest.json

# 2. 启动 Chrome 并加载扩展（后台运行）
nohup /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=9222 \
  --no-first-run \
  --no-default-browser-check \
  --load-extension=/Users/loyuruan/.opencli/extensions/opencli-extension-v1.0.15 \
  about:blank \
  > /dev/null 2>&1 &

# 3. 等待扩展自动连接（5-8 秒）
sleep 8

# 4. 验证连接
opencli doctor
# → [OK] Extension: connected (v1.0.20)
# → [OK] Connectivity: connected in 0.1s
```

## 验证（dry-run）

跑爬虫的 `--dry-run` 参数确认恢复：

```bash
# 午间窗口（--window midday）
cd /Users/loyuruan/.hermes
PATH="/opt/homebrew/bin:/Users/loyuruan/.local/bin:$PATH" \
  python3 scripts/crawlers/retail_sentiment_a_share.py \
  --window midday --dry-run --xhs-limit 1 --xhs-detail-limit 1 --xueqiu-limit 3

# 成功输出示例：
# {"date": "2026-06-24", "window": "midday", "xhs_details": 1,
#  "xueqiu_hot": 3, "xueqiu_discussions": 24, "llm_ok": true}
```

## 受影响的爬虫

| 爬虫 | job_id | 脚本 |
|---|---|---|
| A股散户情绪爬虫-午间 | `retail-sentiment-a-share-1210` | `scripts/crawlers/retail_sentiment_a_share.py --window midday` |
| A股散户情绪爬虫-晚间 | `retail-sentiment-a-share-1700` | `scripts/crawlers/retail_sentiment_a_share.py --window evening` |
| 通用小红书/雪球爬虫 | — | 任何调 `opencli xiaohongshu` / `opencli xueqiu` 的脚本 |

## 内置的优雅降级

`retail_sentiment_a_share.py` 有 `has_usable_data()` 守卫（见代码第 478-489 行）：当小红书和雪球均无数据时，**不走 LLM 编译**（防幻觉），而是：

1. 写诚实失败段到 Wiki（标记 `⚠️ 采集失败`、注明 `browser_bridge` 原因）
2. 保留原始 raw JSON 供后续分析
3. **exit 3** 让 cron 上报异常

下次成功采集时，失败段会被自动覆盖。

## 预防

- 如果需要在 cron 环境中长期保持 Chrome 可用，考虑加 cron pre-hook 检查 Chrome 进程状态：
  ```bash
  pgrep -q -f "Google Chrome.*--remote-debugging-port=9222" || {
    echo "Chrome not running, starting..."
    # 启动 Chrome（见上方"修复"）
  }
  ```
- Chrome 重启后（系统更新/app 更新）会自动断连，需手动重连
