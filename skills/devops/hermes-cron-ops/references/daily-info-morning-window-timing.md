# Daily Info Morning Window — 数据源时间编排盲区

## 故障特征

cron `每日信息汇总-08:45（玄武增量-早间）` (job `68f17d30-5b09-471a-94bd-9087b67428e8`) 报 `last_status=error`，但：

| 步骤 | 结果 | 关键日志 |
|---|---|---|
| ✅ preprocess | rc=0 | `row_count: 0, part_count: 0` |
| ✅ append_raw | rc=0 | `row_count: 0` |
| ✅ compile | rc=0 | **`No items to compile`** — 什么都没写 |
| ❌ finality_scan | rc=1 | 对**已存在的** `2026-07-02.md` 检查，发现 `missing_llm_provenance`（该文件是凌晨自动摄入的单篇研报，非 compile 产物） |
| ❌ deepseek_audit | rc=1 | 结构审计报 blocking：H2 超 10、禁止章节、START marker 重复等（同样是对错误目标文件的检查） |

**exit code 整体 = 1**，但 compile 本身 rc=0 且未覆盖目标文件。

## 根因：时间线错位

```
                 refine-crawl-02-morning (07:35) ← 处理 00:00 凌晨爬虫数据
                                   │
                   daily_info_daily_cron morning (07:45) ← 查 morning 窗口数据
                                   │
                      crawl-02-morning (08:00) ← 真正爬当天早上的数据
                                   │
                   refine-crawl-02-morning 下次 (07:35 next day) ← 处理 08:00 的数据
```

**关键时间点**：
- `daily_info_daily_cron.py --window morning`：**07:45**
- `crawl-02-morning`（综合爬虫-早间）：**08:00**
- `refine-crawl-02-morning`（提炼-早晨）：**07:35**（但处理的是 00:00 午夜爬虫的数据）

07:45 的 morning compile 跑在 08:00 的 morning crawl **之前**，永远收不到当天早上的新数据。preprocess 找不到 morning 窗口的数据源 → row_count=0 → compile "No items to compile" → 整体失败。

## 为什么最终文件没被更新

compile 步骤虽然 rc=0，但因为 `No items to compile`，**没有写入目标文件** `finance/每日信息汇总/2026-07-02.md`。后续 finality_scan 和 deepseek_audit 检查的是**该路径上已经存在的文件**（可能是凌晨自动摄入的单篇研报，如 `发现报告(华泰期货)-batch`），发现格式不匹配（provenance 字段缺失、章节数超标、marker 重复等）——但这些是**错误目标**的问题，不是 compile 输出的问题。

## 为什么不是 LLM 故障

从日志看初始报错 `zai/glm-4.7 failed: local provider failed`，但这只是 audit 步骤的 LLM 调用降级尝试，**不是根因**。即使所有 LLM 调用成功，preprocess row_count=0 仍然会导致 compile 空转。把错误归因到 LLM provider 会误导排查方向。

## 污染恢复：当 compile 空转但文件已被其他管道写入

### 典型场景

`daily_info_daily_cron.py --window morning` 运行时 compile 成功（rc=0）但 `No items to compile`，而 finality_scan / deepseek_audit 对**已存在的文件**报 blocking 错误（missing llm provenance、章节超标、START marker 重复等）→ 说明文件不是本 pipeline 写的，而是被其他管道（如 wiki_manager 自动编译单篇研报）污染了。

### 恢复步骤

```bash
# 1. 备份被污染文件
cp .../macwiki/finance/每日信息汇总/2026-07-02.md \
   .../macwiki/finance/每日信息汇总/2026-07-02.md.backup_<原因>

# 2. 写入干净的模板占位（参考 2026-07-01.md 格式）：

# ---
# type: compiled
# title: 2026 07 02
# domain: finance
# status: published
# category: 每日信息汇总
# tags:
#   - 每日信息汇总
# ---
```

### 3. 验证下一个窗口有数据

中午 midday (12:25) 或晚间 evening (20:30) 窗口会重新编译覆盖占位。执行前检查数据可用性：

```bash
cd ~/.hermes && . venvs/no-agent-runtime/bin/activate
python3 -c "
import psycopg
from psycopg.rows import dict_row
from skills.SupremeFormless.core.settings import get_db_url
with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
    with conn.cursor() as cur:
        cur.execute('''
            SELECT source, COUNT(*) as cnt
            FROM public.news_data
            WHERE pub_date >= %s AND pub_date < %s
              AND source IN (''知识星球'', ''韭研公社'')
            GROUP BY source
        ''', (''2026-07-02 00:00'', ''2026-07-02 12:30''))
        for r in cur.fetchall():
            print(f''{r[\"source\"]}: {r[\"cnt\"]} 条'')
"
```

如果 midday 窗口有数据（如 52 条），模板会正常被覆盖。

### 4. 确认最终恢复

等窗口运行后检查文件 mtime 和大小。

### 与早晨时序盲区的关联

污染问题常与 morning 窗口时序盲区叠加出现：
- morning 窗口（07:45）因时序盲区收不到数据 → compile 空转
- 凌晨其他管道（wiki_manager auto-compile）的单篇内容恰好写入了同一路径
- 两故障叠加：compile 空转 × 错误的目标文件 → finality_scan + deepseek_audit 连锁报错

**区分诊断**：
- 污染本身：备份文件显示为单篇内容（如单个研报的 frontmatter 和 body）
- 时序盲区：preprocess row_count=0，compile stderr `No items to compile`
- 两者同时成立 → 两种问题都须修复

## 修复方向

### Option A：移动 morning compile 时间窗（推荐）
将 `每日信息汇总-08:45` 改到 **08:30 或 08:45 之后运行**，确保 crawl-02-morning (08:00) 和 refine-crawl-02-morning (07:35→处理凌晨数据) 的数据已可用。

**优点**：最直接的修复，不需要改 pipeline 逻辑
**缺点**：需确认新的 cron 时间不与高峰时段冲突（工作日 09:00-12:00 是 LLM 高峰，08:45 跑 compile 可能需要 5-10min，刚好在 09:00 前收尾有风险）

### Option B：修改 morning window 的数据回溯范围
让 `--window morning` 回溯前一日晚间至今日凌晨的数据（而不是只查当天早上的数据）。这样即使 crawl-02-morning 还没跑，也能从 crawl-01-midnight 和 crawl-05-evening 的存量数据中编译。

**优点**：不依赖时间编排，无论 crawl 何时跑都能有数据
**缺点**：需改 `daily_info_preprocess.py` 的 window 语义

### Option C：合并窗口
放弃独立的 morning 窗口，将早间数据合并到 midday (12:25) 或 evening (20:30) 窗口。

**优点**：简化 pipeline
**缺点**：主公在上午看不到当日汇总

## 诊断命令

```bash
# 确认 preprocess 空数据
cat ~/.hermes/state/daily_info/2026-07-02/morning.daily_cron_summary.json \
  | python3 -c "import json,sys;d=json.load(sys.stdin);[print(s['name'], s['ok'], s.get('stdout_tail','')[:120]) for s in d['steps']]"

# 确认文件未被更新（mtime 早于 cron 运行时间）
stat -f "%Sm %N" ~/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总/2026-07-02.md

# 确认 preprocess row_count
python3 -c "
import json
d=json.load(open('/Users/loyuruan/.hermes/state/daily_info/2026-07-02/morning.daily_cron_summary.json'))
for s in d['steps']:
    if s['name']=='preprocess':
        print(s['stdout_tail'][:300])
"
```

## 与相关故障模式的区分

| 故障模式 | 相似点 | 区别 |
|---|---|---|
| LLM provider 级联失败 | 同样报 `last_status=error`，audit 失败 | 本模式的 compile rc=0 + stderr `No items to compile`，无 LLM 超时链 |
| LLM 瞬时超时 + retry 自愈 | 同样 compile 步骤 rc=0 | 本模式的 stderr 无 `attempt N/M` retry 记录，preprocess 明确 row_count=0 |
| 脚本编码错误 | exit_code 非 0 | 本模式所有步骤都正常完成（rc=0），只是数据为空 |

## 参考

- 首次发现：2026-07-02 mornig 窗口，job `68f17d30-5b09-471a-94bd-9087b67428e8`
- 关联 cron：`crawl-02-morning` (08:00), `refine-crawl-02-morning` (07:35), `每日信息汇总-12:25` (12:25), `每日信息汇总-20:30` (20:30)
