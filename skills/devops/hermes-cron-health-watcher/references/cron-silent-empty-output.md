# Cron 静默空输出模式：exit_code=0, errors=[] 但没干活

## 诊断背景

cron job `last_status=ok`、`exit_code=0`，output 显示 `Status: silent (empty output)`，run_log 内 JSON 报告 `errors=[]`，但 `queued: 0, forwarded: 0` 持续多轮。

**这不是"崩溃"型故障**（exit code、SIGKILL、路径报错、编码错误），而是 **静默退化型故障**：脚本每个小时都成功启动、健康检查通过、API 调用正常返回，但没有找到任何可转发的内容。

## 诊断链

### 第 1 步：发现异常（output 文件尺寸）

```bash
# 所有 output 文件大小几乎一致且很小（~166 bytes vs 正常 ~500+）
ls -la /Users/loyuruan/.hermes/cron/output/<job-id>/
# 样本：
# -rw-------  1 user  staff   166 Jun 24 15:00 2026-06-24_15-00-31.md   # ❌ 静默空
# -rw-------  1 user  staff   166 Jun 24 14:00 2026-06-24_14-00-22.md   # ❌ 静默空
# -rw-------  1 user  staff  1700 Jun 24 08:00 2026-06-24_08-00-26.md   # ✅ 正常（有内容）
```

### 第 2 步：读 output 文件确认 silent 状态

output 文件内容通常只有简单的 cron job header：
```markdown
# Cron Job: <job-name>
**Job ID:** <id>
**Run Time:** 2026-06-24 15:00:31
**Mode:** no_agent (script)
**Status:** silent (empty output)
```

### 第 3 步：读 run_log 提取业务 JSON

no_agent cron 的 run_log 在 `~/.hermes/logs/cron/no_agent/<job-id>_<stamp>.log`，通常末尾有一段 JSON：

```json
{
  "status": "success",
  "zsxq": {
    "source_groups": ["基业长青", "金斧头", "短评&信息"],
    "queued": 0,
    "forwarded": 0,
    "errors": []
  },
  "rate_state": {
    "total_posts_today": 196,
    "last_success_at": 1782266450.885737
  },
  "elapsed_seconds": 0
}
```

关键字段：**`queued`**（找到多少条待处理）、**`forwarded`**（实际处理了多少条）、**`total_posts_today`**（累计处理总数）、**`errors[]`**（错误列表，空=无错误）。

### 第 4 步：时间序列对比

对比正常轮次和异常轮次的 JSON 输出：

| 时间 | queued | forwarded | total_posts_today | elapsed | 判定 |
|------|--------|-----------|-------------------|---------|------|
| 08:00 | 20 | 20 | 172 | 289s | ✅ 正常 |
| 09:00 | 24 | 23 | 195 | 333s | ⚠️ partial_failure |
| 10:00 | 1 | 1 | **196** | 6s | ✅ 残留重试 |
| 11:00 | **0** | **0** | 196 | **0s** | ❌ 静默空 |
| 12:00 | **0** | **0** | 196 | **0s** | ❌ 静默空 |

关键信号：
- **`total_posts_today` 卡在同一个值不再增长** → 说明源端没有新内容被消费
- **`elapsed_seconds=0`** → 脚本秒回，说明根本没有进入业务循环
- **`queued=0` 且 `errors=[]`** → 无法区分"真无新内容"和"源端拉取失败但静默跳过"

## 根因分类

### 类型 A：源端确实无新帖（正常静默）

- 盘后时段、节假日、上午密集发文后下午间歇期
- 通过 DB 查询确认源表（如 `crawled_articles`）10:00 后确实没有新记录
- 验证：`SELECT count(*) FROM crawled_articles WHERE created_at > '2026-06-24 10:00:00'` → 0

### 类型 B：脚本"拉取新帖"环节静默失败（需修复）

- ZSXQ / 上游 API 返回空结果但脚本没有报错
- 去重逻辑（"already forwarded" 游标）异常前移，跳过了大段时间
- 源群组列表变化或权限失效但脚本仍以旧 group_id 请求
- JSON 中 `source_groups` 是否为空或缺失也需检查

### 类型 C：游标/状态文件损坏或异常

- 脚本依赖状态文件（如 `last_fetch_cursor.txt`）记录上次拉取位置
- 该文件在 10:00 轮被错误重置或前移到未来时间
- 验证：`stat ~/.hermes/state/<cursor-file>` + 读取内容

## 诊断命令（可手动执行）

```bash
# 1. 查 output 文件时间线
ls -lt ~/.hermes/cron/output/<job-id>/*.md

# 2. 读 run_log 的业务 JSON（提取最后 JSON 块）
tail -30 ~/.hermes/logs/cron/no_agent/<job-id>_latest.log | python3 -c "import sys,json; lines=[l for l in sys.stdin if l.startswith('{')]; print(json.dumps(json.loads(lines[-1]), indent=2) if lines else 'NO_JSON')"

# 3. 手动 dry-run（如果脚本支持）
cd ~/.hermes && FORWARD_ZSXQ_LIMIT=50 FORWARD_DRY_RUN=1 bash scripts/cron/no_agent/<job-id>.sh

# 4. DB 检查（psql）
psql -h 127.0.0.1 -d supremeformless -U loyuruan -c "SELECT count(*), date_trunc('hour', created_at) FROM crawled_articles WHERE created_at > '2026-06-24 00:00:00' GROUP BY 2 ORDER BY 2"
```

## 派工判定

| 判定 | 行动 |
|------|------|
| 类型 A（源端真无帖） | 不派工，自然观察下轮是否恢复 |
| 类型 B（拉取静默失败） | L2 → 青龙排查上游 API 调用逻辑 + 去重游标 |
| 类型 C（游标异常） | L2 → 青龙检查状态文件并修复 |
| 无法区分 A/B | **L4 → 朱雀研究**（当前 root cause 不明确的场景） |
| 连续 N 轮（N >= 5）类型 A | 考虑升级为类型 B 排查——长时间无新帖的概率递减 |
