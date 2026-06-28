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

## 手动修复（实时诊断时用）

```bash
# 方法 A（推荐，最简洁）：打开 Chrome extensions 页触发扩展重连
open -a "Google Chrome" "chrome://extensions/"
sleep 5
opencli daemon restart
opencli doctor
# → [OK] Extension: connected
# → [OK] Connectivity: connected

# 方法 B（Chrome 未启动时）：指定 --load-extension 启动
ls ~/.opencli/extensions/opencli-extension-*/manifest.json
nohup /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --no-first-run --no-default-browser-check \
  --load-extension=/Users/loyuruan/.opencli/extensions/opencli-extension-v1.0.15 \
  about:blank > /dev/null 2>&1 &
sleep 8
opencli doctor
```

> ⚠️ 方法 A 要求扩展已安装且 Chrome 曾加载过它（已安装的扩展在 `chrome://extensions/` 页打开时自动恢复连接）。方法 B 用于首次安装或 Chrome 从未加载过该扩展的场景。

## 自动化防护（2026-06-28 已落地）

两个散户情绪爬虫 cron wrapper 均内置 Chrome 保活守卫：

```
scripts/cron/no_agent/retail-sentiment-a-share-{1210,1700}.sh
```

守卫在脚本跑爬虫前自动执行：
1. 检测 `opencli daemon status | grep "Extension: connected"`
2. 未连接 → 打开 Chrome（`chrome://extensions/`）→ 每 5s 重连一次 daemon，最多 3 轮
3. 重连成功继续执行，失败则照常跑（Python 脚本内置 graceful 降级）

`83a5f9ba` on main。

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

两个散户情绪爬虫 cron wrapper 已内置自动 Chrome 保活守卫（`retail-sentiment-a-share-{1210,1700}.sh`，commit `83a5f9ba`），每次运行前自动检测并重连 Browser Bridge。

对于其他使用 opencli 的 cron 任务，可按同样模式在 wrapper 脚本开头添加保活守卫。参考实现：

```bash
chrome_guard() {
  if command -v opencli &>/dev/null && ! opencli daemon status 2>&1 | grep -q "Extension: connected"; then
    echo "[guard] Browser Bridge 未连接，启动 Chrome 并等待扩展重连..."
    open -a "Google Chrome" "chrome://extensions/" 2>/dev/null || true
    for _ in 1 2 3; do
      sleep 5
      opencli daemon restart 2>/dev/null || true
      opencli daemon status 2>&1 | grep -q "Extension: connected" && break
    done
  fi
}
chrome_guard
```
