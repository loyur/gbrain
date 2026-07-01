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

## 2026-07-01 真实根因分析：两次缺陷叠加

2026-06-29 起连续 3 天 guard 报告 "connected 但 doctor 失败"。2026-07-01 朱雀排查发现两个叠加的代码缺陷：

### 缺陷 1：D1 段杀 extension-host 主动制造断连窗口

原 wrapper 开头有 "D1: 预防性扩展重启"：

```bash
echo "[maintenance] 强重启 Chrome 扩展..."
opencli daemon restart 2>/dev/null || true
for pid in $(ps aux | grep -E "[C]odex for Chrome|[e]xtension-host" | grep -v grep | awk '{print $2}'); do
  kill -9 "$pid" 2>/dev/null || true
done
sleep 5
```

**问题**：每次 cron 主动杀死 extension-host 进程。Chrome 扩展在后台无法立即重连 service worker → guard 检测到 disconnected → 需要跑完整 3 轮修复逻辑。**D1 与 guard 互相打架**：D1 制造问题，guard 尝试修复。

**修法**：删除 D1 段（commit `8bf7deb3`）。

### 缺陷 2：guard 验证标准误用 doctor（Bash 命令替换陷阱）

```bash
test2=$(opencli doctor 2>&1 && echo "OK" || echo "FAIL")
if [ "$test2" = "OK" ]; then
```

`$()` 捕获的是 opencli doctor 的完整 stdout + echo "OK"。即使 doctor 成功，test2 是多行报告 + "OK"，**永远不等于纯 "OK"** → 每次 repair loop 都进 false negative 分支。

**修法**（commit `8bf7deb3`）：验证标准改为仅 `daemon status connected`，doctor 只写日志不做 gate。

### 修复效果

commit `8bf7deb3`（+8/-54 行）：
- 删除 D1（杀 extension-host）
- guard 仅检查 daemon status connected 即通过
- Python 层 `has_usable_data()` 兜底保留

### 关联知识：opencli doctor vs daemon status 语义

| 命令 | 语义 | 爬虫是否依赖 |
|---|---|---|
| `daemon status` | 检查 daemon 进程 + extension 注册状态 | ✅ 是 |
| `doctor` | 创建真实 BrowserSession → `page.evaluate('1+1')` → closeWindow | ❌ 否（比实际请求更重） |

guard 只需要 `daemon status Extension: connected`，doctor 只作诊断参考。

### 正确 guard 模板（2026-07-01 终版）

```bash
chrome_guard() {
  if command -v opencli &>/dev/null; then
    local status_before
    status_before=$(opencli daemon status 2>&1)
    echo "[guard] 初始状态: $(echo "$status_before" | grep 'Extension:' || echo 'unknown')"

    if echo "$status_before" | grep -q "Extension: connected"; then
      echo "[guard] 扩展已连接 ✓"
      return 0
    fi

    echo "[guard] 启动修复流程..."
    open -a "Google Chrome" "chrome://extensions/" 2>/dev/null || true
    sleep 2
    opencli daemon restart 2>/dev/null || true
    sleep 5

    for i in 1 2 3; do
      sleep 3
      local st
      st=$(opencli daemon status 2>&1)
      echo "[guard] 第${i}轮状态: $(echo "$st" | grep 'Extension:' || echo 'disconnected')"
      if echo "$st" | grep -q "Extension: connected"; then
        echo "[guard] 扩展已重连 ✓"
        return 0
      fi
      opencli daemon restart 2>/dev/null || true
    done
    echo "[guard] 所有修复尝试失败，继续执行（脚本会 graceful 降级）"
  fi
}
chrome_guard
```
