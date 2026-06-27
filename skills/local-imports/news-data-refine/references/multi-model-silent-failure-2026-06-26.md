# 多模型同时不可用的无声管道失效（2026-06-26）

## 背景

2026-06-26，news_data → macraw 的 postcrawl_refine.py 管道所有 3 个 LLM 模型同时不可用，但管道继续推进 marker，写入 0 文件，无声运行 6h+。

## 触发条件

主公问"news data 到 macraw 的任务进度"时发现。

## 发现链

### 步骤 1：读 marker 位置

```bash
cat ~/.hermes/state/refine/marker.json
# {"last_processed_id": 53800, "last_processed_at": "2026-06-26T11:28:00+00:00"}
```

### 步骤 2：查 news_data 积压（PostgreSQL）

```python
import psycopg
from skills.SupremeFormless.core.settings import get_db_url
url = get_db_url()
with psycopg.connect(url) as conn:
    with conn.cursor() as cur:
        cur.execute('SELECT COUNT(*) FROM news_data WHERE id > 53800')
        print(f'待处理: {cur.fetchone()[0]}')
        cur.execute('SELECT MIN(id), MAX(id) FROM news_data')
        print(f'ID 范围: {cur.fetchone()}')
```

结果：总量 28,933，待处理 22,403（77.4%），ID 范围 94 ~ 123,719。

### 步骤 3：检查最近 refine log

```bash
cat ~/.hermes/logs/cron/no_agent/postcrawl-refine-04_20260626_162046.log
```

发现：refine-04 fetched=500, written_files=0, skipped=500。refine-05 lock held。

### 步骤 4：发现并发手动进程

```bash
ps aux | grep postcrawl_refine | grep -v grep
# 两个 manual-backlog 进程在跑
# PID 26837: 17:29 启动 (nohup &)
# PID 44101: 19:31 启动
```

### 步骤 5：检查手动进程输出

```bash
head -5 /tmp/postcrawl_refine_run.log
# last_processed_id=4347, fetched 27874
grep -c "Written:" /tmp/postcrawl_refine_run.log
# 0 — 写入 0 条
tail -50 /tmp/postcrawl_refine_run.log
# 全是 WARNING: 讯飞返回空 content, glm-4.7 timeout, deepseek-v4-flash 空
```

## 诊断清单（通用模式）

```bash
# 1. marker 位置
cat ~/.hermes/state/refine/marker.json

# 2. DB 积压
python3 -c "
import psycopg
from skills.SupremeFormless.core.settings import get_db_url
url = get_db_url()
with psycopg.connect(url) as conn:
    with conn.cursor() as cur:
        cur.execute('SELECT MAX(id), COUNT(*) FROM news_data')
        max_id, total = cur.fetchone()
        print(f'MAX ID: {max_id}, 总量: {total}')
        # 提前面 marker
        cur.execute('SELECT (json_data->>\"last_processed_id\")::int FROM (SELECT pg_read_file(\"state/refine/marker.json\")::json AS json_data) sub')
        marker = cur.fetchone()[0]
        cur.execute('SELECT COUNT(*) FROM news_data WHERE id > %s', (marker,))
        pending = cur.fetchone()[0]
        print(f'marker: {marker}, 待处理: {pending}')
"

# 3. 最近 cron log
ls -lt ~/.hermes/logs/cron/no_agent/postcrawl-refine-*.log | head -3
cat $(ls -t ~/.hermes/logs/cron/no_agent/postcrawl-refine-*.log | head -1)

# 4. 存在进程级并发？
ps aux | grep postcrawl_refine | grep -v grep

# 5. 模型可用性验证
grep -c "Written:" /tmp/postcrawl_refine_run.log 2>/dev/null || echo "no log"
```

## 已记载的 pitfall

此案例已提炼为 `news-data-refine` SKILL.md 中常见问题第 8 条（所有模型同时不可用）和第 9 条（并发手动积压进程）。
