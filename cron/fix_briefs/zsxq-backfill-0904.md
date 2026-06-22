# Fix Brief: zsxq 补抓 09:04 漏掉的高测股份消息（修复后回灌）

你是 **青龙 qinglong** profile 的执行角色。在 **preprocess_lock gate 修复已 commit** 之后，请补抓今天 09:04 漏掉的高测股份两条消息，并**单独 commit**。

## 触发条件（执行前确认）
- ✅ `git log -1 --oneline` 显示已存在 commit `fix(zsxq-cron): honor SF_CRAWLER_PREPROCESS_ENABLED gate in _preprocess_lock`
- ✅ `git status` 干净
- ❌ 若上一 commit 还没落地，**先 BLOCKED 返回**，不要自己重做修复

## 上下文
- 今天 (2026-06-22) 4 次 zsxq 抓取 cron：**2 次 420s 超时**（00:00:53, 08:00:05），**2 次成功**（11:40:57 saved=9, 16:00:35 saved=2）
- 09:04 那条基业长青春风（特斯拉光伏设备海关通过 / 磷化铟衬底切割对接三家头部衬底厂商）**未入库**
- 抓取脚本：`/Users/loyuruan/.hermes/skills/SupremeFormless/data/crawlers/zsxq_cli_crawler.py`
- group_id = `15285211418852`（基业长青，allowlist 内）
- 已知 env：`ZSXQ_MCP_API_KEY` 已在 `.env`

## 任务步骤

### 1. dry-run 试探（先看是否包含 09:04）
```bash
cd /Users/loyuruan/.hermes/skills/SupremeFormless
./venv/bin/python -m data.crawlers.zsxq_cli_crawler \
  --group-id 15285211418852 --group-name "基业长青" \
  --use-mcp --limit 20 --pages 3 \
  --dry-run --pretty 2>&1 | grep -E '"create_time"|"text"|"topic_id"|09:04|海关|磷化铟|三家|衬底' | head -40
```
期望：看到 ~60 条 topic 的时间戳，找到 09:04（2026-06-22 09:04 CST）附近的 2-3 条记录，含「海关通过 / 正式准备发货」「磷化铟」「对接三家头部衬底厂商」「单台 300-350 万元」等关键词。

### 2. 强制入库（用 --no-skip-existing）
```bash
cd /Users/loyuruan/.hermes/skills/SupremeFormless
SF_CRAWLER_PREPROCESS_ENABLED=0 SF_CRAWLER_PREPROCESS_BATCH_BACKEND=xunfei \
ZSXQ_MCP_TIMEOUT=60 \
./venv/bin/python -m data.crawlers.zsxq_cli_crawler \
  --group-id 15285211418852 --group-name "基业长青" \
  --use-mcp --limit 20 --pages 3 \
  --no-skip-existing 2>&1 | tee /tmp/zsxq-backfill-0904.log | tail -60
```
期望：saved 数量比 11:40 那次多 2-3 条（09:04 那两条 + 周边可能有的重复）。

### 3. 交叉验证 09:04 入库
```bash
# 找 09:04 那条是否在 wiki raw
grep -rl "海关.*通过\|正式.*准备.*发货\|磷化铟.*对接.*三家\|300-350.*万元\|独家测试" \
  ~/.hermes/skills/rainevo/memory/MacClaw/finance/raw/jych/ 2>/dev/null | head -5

# 或者查 gbrain
echo "查 Rainevo 中 09:04 那条"
```
期望：至少 1 个新 raw 文件路径，含 09:04 + 上述关键词。

### 4. 触发 Wiki 编译（如有新 raw）
```bash
# 如果有新 raw 入库，触发 finance wiki 增量编译
# 路径参考 compile cron 入口
cd ~/.hermes/skills/rainevo/memory/MacClaw
ls finance/compiled/基业长青/ 2>/dev/null | head
```
如未自动编译，手动跑一次：
```bash
cd ~/.hermes/skills/rainevo
python3 -m wiki.compile --source finance/jych --target finance/compiled/基业长青 --incremental 2>&1 | tail -30
```

### 5. 验证 wiki compiled 包含 09:04 关键短语
```bash
grep -E "海关.*通过|正式.*准备.*发货|磷化铟.*对接.*三家|300-350.*万元|独家测试" \
  ~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/基业长青/*.md 2>/dev/null | head -20
```
期望：至少 3 个关键短语命中。

### 6. 走门禁 + commit
- 跑 `~/.hermes/scripts/review_gate.sh`，无阻断 findings 才继续
- commit message: `fix(zsxq): backfill 09:04 high-test stock message after preprocess lock fix`
- 必须**单独 commit**
- 不要触碰 `cron/no_agent/crawl-XX.sh`、`jobs.json`、`data/crawlers/zsxq_cli_crawler.py` 业务逻辑

## 边界与约束
- ❌ **不要改** preprocess_lock 修复本身（B 已 commit，不要二次修改 `data/crawlers/llm_preprocess.py`）
- ❌ **不要改** cron schedule / jobs.json
- ❌ **不要新增** env var
- ❌ **不要碰** 高测股份个股 wiki 页（那是另外的工单）
- ✅ 仅做：dry-run 探查 → 强制入库 → 交叉验证 → 触发编译（如需）→ commit
- ✅ 中文回复
- ✅ 默认静默

## 产出（精简回报，默认静默）

1. commit SHA（一行）
2. 状态关键词：`DONE` / `DONE_WITH_CONCERNS` / `BLOCKED`
3. 09:04 那条入库确认（raw 路径 + compiled 页关键短语命中数）
4. 如 BLOCKED：阻塞原因 + 所需确认（精简）
5. 如 DONE_WITH_CONCERNS：concerns 1-3 行

**不要回报**：完整 diff、log 尾巴、命令输出。
