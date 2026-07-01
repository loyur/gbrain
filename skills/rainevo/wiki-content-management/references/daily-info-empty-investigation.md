# Daily Info 空页面排查指南

当主公反馈"每日信息汇总的 wiki 怎么是空文档"时，按以下路径追溯根因。

## 排查步骤

### 第一步：确认 wiki 文件状态

```bash
WIKI="~/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总"
ls -lah "$WIKI/YYYY-MM-DD.md"       # 文件大小
wc -l "$WIKI/YYYY-MM-DD.md"          # 行数
head -30 "$WIKI/YYYY-MM-DD.md"       # 看 frontmatter + 正文开头
```

**阈值判别：**
- `< 2KB` / `< 50 行` → 仅编译记录 frontmatter，无实质内容
- `10K-500KB` / `100+ 行` → 正常有内容的编译页面
- **正常参考**：06-29 是 224KB/3800+ 行

### 第二步：检查编译产出状态

```bash
# 查看 compile 输出的 JSON report
STATE="~/.hermes/state/daily_info/YYYY-MM-DD"
cat "$STATE/evening.daily_cron_summary.json" | python3 -m json.tool | head -30
```

关注字段：
- `ok` — 整体是否成功
- `steps[].name` — preprocess / append_raw / compile 各步状态
- audit 若无 `blocking` 问题影响 deliver

### 第三步：追 preprocess 零数据原因

```bash
cd ~/.hermes
python3 -c "
from skills.SupremeFormless.core.settings import get_db_url
import psycopg
conn = psycopg.connect(get_db_url())
cur = conn.cursor()
cur.execute('''
    SELECT source, COUNT(*) as cnt
    FROM public.news_data
    WHERE pub_date >= %s::date AND pub_date < %s::date AND source = ANY(%s)
    GROUP BY source
''', ('YYYY-MM-DD', 'YYYY-MM-DD + 1 day', ['知识星球', '韭研公社']))
for r in cur.fetchall(): print(r)
conn.close()
"
```

- 若返回空 → 数据库当天没有知识星球/韭研公社的数据
- 若正常（338/40 等数字）→ preprocess 读取逻辑可能有问题

### 第四步：检查 crawler 是否实际产生了新数据

```bash
ls -lt ~/.hermes/logs/cron/no_agent/*crawl*YYYYMMDD*.log
cat ~/.hermes/logs/cron/no_agent/crawl-XX-*.log  # 随便看一个
```

**关键信号：** 若 crawler 日志含 `[SKIPPED] fingerprint match, no change`，说明爬虫被指纹跳过机制拦截（该机制已于 2026-07-01 移除，详见 `skills/devops/hermes-cron-ops/references/fingerprint-skip-bug-2026-07-01.md`）。正常情况下 crawler 日志应显示实际抓取过程，而非 SKIPPED。

### 第五步：检查 state 目录

```bash
ls -la ~/.hermes/state/daily_info/YYYY-MM-DD/
cat ~/.hermes/state/daily_info/YYYY-MM-DD/morning.summary.json
```

- `.jsonl` 文件 0 字节 → preprocess 无产出
- `row_count: 0` 在 `.summary.json` → 确认无数据

## 根因分类

| 现象 | 根因 | 行动 |
|------|------|------|
| DB 当天有数据，compile 产出空 | compile pipeline bug（覆盖写入等） | 按 empty-content protection 检查（commit `4bae0afd`） |
| DB 当天无数据，crawler 日志有 `[SKIPPED]` | ⚠️ 曾是指纹 bug 症状（爬虫被错误跳过，非数据源无内容）；机制已移除，若再现需排查 | 指纹机制已于 2026-07-01 移除；若仍见 SKIPPED 说明旧脚本残留，检查 wrapper 是否还有 FINGERPRINT 块 |
| DB 当天无数据，crawler 日志正常 | 爬虫本身失败/未执行 | 排查爬虫 cron 启动脚本 |
| DB 当天有数据，wiki 文件为空但 compile 日志显示写入成功 | gbrain `put_page` 外部覆盖 | 检查 frontmatter `source` / `captured_at` 字段 |

## 2026-07-01 实战案例

**现象**：07-01 每日信息汇总 1.1KB 空文件（下午主公看到有内容，实际是缓存或早先编译记录）

**排查过程**：
1. 文件存在但仅 1.1KB → 仅编译记录 ✅
2. `evening.daily_cron_summary.json` → preprocess row_count=0 ✅
3. DB 查询 → 知识星球/韭研公社当天零数据 ✅
4. crawler 日志 → 5 轮全部 `[SKIPPED] fingerprint match, no change` ✅
5. 结论：当天数据源无产出，空态正确 ✅

**⚠️ 后续订正（2026-07-01）**：上述结论当时被误判为「数据源无新内容的正常空态」。**真实根因是指纹跳过 bug**——爬虫脚本被指纹机制错误拦截（脚本 sha256 不变即跳过），根本没有执行抓取，所以 DB 无数据。这与「数据源当天确实无素材」是两回事。该机制已于 2026-07-01 彻底移除，详见 `skills/devops/hermes-cron-ops/references/fingerprint-skip-bug-2026-07-01.md`。排查此类问题时务必区分「爬虫跑了但数据源无内容」和「爬虫根本没跑」。

**教训**：爬虫运行成功（exit code 0）≠ 有新数据，但 `[SKIPPED]` 也不是「有意跳过」——它曾是一个严重 bug 的症状。判断空态是否正常，应以 crawler 日志显示实际抓取过程 + DB 当天数据量为准。
