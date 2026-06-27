---
name: news-data-refine
description: 从 news_data 提取、LLM 摘要、按来源/分类路由、写入 macraw/finance/raw/ 目录的提炼管道。覆盖 postcrawl_refine.py 运维、积压清理、路由规则修改、模型选型、cron 调度。
triggers:
  - news_data 积压 backlog
  - postcrawl_refine 管道
  - 数据提炼/清理入库
  - macraw 写入路由
  - refine cron 运维
  - 韭研公社路由问题
  - news_data 到 macraw
  - refine 积压清理
---

# news_data → macraw 提炼管道运维

## 管道架构

```
爬虫 (多个 cron) → news_data (PostgreSQL)
                → postcrawl_refine.py (每轮爬虫后触发)
                → macraw/finance/raw/{子目录}/*.md
                → wiki compile (xuanwu)
```

**核心脚本**: `scripts/postcrawl_refine.py` (699+ 行，持续演化中)

**macraw 根目录**: `skills/rainevo/memory/macraw/finance/raw/`

**marker 文件**: `state/refine/marker.json` — 记录已处理的最大 news_data.id，增量模式。

**5 个 refine cron**（均在 profile=xuanwu 上运行）:
| cron id | 调度 | 说明 |
|---|---|---|
| refine-crawl-01-midnight | 03:35 CST | 午夜提炼 |
| refine-crawl-02-morning | 08:20 CST | 早间提炼 |
| refine-crawl-03-noon | 12:00 CST | 午间提炼 |
| refine-crawl-04-post-market | 16:20 CST | 盘后提炼 |
| refine-crawl-05-evening | 20:25 CST | 晚间提炼 |

每个 cron 用 no_agent 模式执行 `scripts/cron/no_agent/postcrawl-refine-crawl-XX.sh`，默认 limit=500。

## 路由规则 (`route_category()`)

路由决策基于 source + llm_preprocess.category，顺序:
1. **ROUTING_MATRIX** — 精确匹配 (source_set, category_set, subdir)
2. **source 关键词 fallback** — zsxq/eastmoney/xueqiu → 固定目录
3. **jiuyan/韭研公社** — 根据 llm_preprocess.category 精确匹配已有目录，否则→其他新闻
4. **jinfutou/金斧头** — 全部→其他新闻
5. **默认** → 其他新闻

### ⚠️ CRITICAL PITFALL: 路由到不存在的目录

`write_macraw_file()` 有 `subdir_path.mkdir(parents=True, exist_ok=True)`，会**自动创建不存在的目录**。添加新路由规则前必须验证目标目录已存在于 `macraw/finance/raw/` 下。

**已有目录列表**（2026-06-26 验证）:
AI板块, AI算力, QMT实盘, archive, auto_investing_learning, finance, learnings, procedures, stock, 个股分析, 交易规则, 其他新闻, 半导体板块, 参考杂项, 宏观分析, 宏观研究, 市场热点, 投资复盘, 散户情绪, 新能源, 新能源板块, 方法论, 材料, 消费医药, 知识星球, 研报政策, 系统运维, 群围观记录, 行业研究, 雪球

**已删除的硬编码路由**（历史原因不应重复添加）:
- `({"jiuyan"}, set(), "韭研公社")` — 改为 category 匹配路由
- `({"jinfutou_zsxq"}, set(), "金斧头")` — 改为→其他新闻

## 模型选型

`call_llm_summary(item, difficulty)` 根据 difficulty 分类调用不同模型。

### 多模型路由

| difficulty | 判断条件 | 模型 | 端点 | timeout | disable_reasoning |
|---|---|---|---|---|---|
| skip_llm | llm_preprocess 有 summary | 跳过 LLM | — | — | — |
| easy | 内容 < 200 字 | 讯飞 astron-code-latest | maas-coding-api.cn-huabei-1.xf-yun.com/v2 | 30s | ✅ |
| medium | 内容 200-1000 字 | glm-4.7 (via zai coding plan) | open.bigmodel.cn/api/coding/paas/v4 | 60s | ✅ |
| hard | 内容 > 1000 字 | deepseek-v4-flash | api.deepseek.com/v1 | 30s | ❌ |

### 关键发现（2026-06-26 session）

1. **讯飞 astron-code-latest**: 调用成功但有 `reasoning_content` 思考链输出，需要 `reasoning_effort: "none"` 禁用。API key 见 `_load_env_var("XUNFEI_API_KEY")`，在 `workspace/.env` 中。
2. **glm-4.7**: 需用青龙同款认证（auth.json → credential_pool.zai → zcode-coding-plan 的 access_token），base_url 为 `open.bigmodel.cn`。timeout 至少 60s（30s 不够）。同样需 `disable_reasoning=True`。
3. **deepseek-v4-flash**: 稳定主力，无 thinking 问题。

### credential 解析策略

`call_llm_summary()` 中各模型的 API key 获取方式不同:
| 模型 | key 来源 | 获取方式 |
|---|---|---|
| deepseek | env / .env 文件 | `_load_env_var("DEEPSEEK_API_KEY")` |
| 讯飞 | workspace/.env | `_load_env_var("XUNFEI_API_KEY")` |
| glm-4.7 | auth.json credential_pool.zai | 读取 auth.json，遍历 zai credentials，找 `access_token` 存在且 base_url 含 `open.bigmodel.cn` 的条目 |

`_load_env_var()` 搜索顺序: `os.environ` → `skills/SupremeFormless/.env` → 工作区根目录 `.env`

**zai credential 关键结构**（auth.json）:
```python
for cred in auth_data["credential_pool"]["zai"]:
    token = cred.get("access_token")
    base = cred.get("base_url", "")
    if token and "open.bigmodel.cn" in base:
        # 使用此 credential 调用 glm-4.7
```

### ⚠️ 模型可用性验证

**永远不要仅凭 API 响应码 200 判定模型可用**。必须检查 response body 中的 `choices[0].message.content` 是否为非空字符串。某些模型（如讯飞）会返回 200 OK 但 `content: ""`。

**验证模式**:
```python
result = _urllib_chat_completion(...)
if result:  # None 或空字符串都不可用
    return result  # ✅ 真实可用
```

### skip_llm 优化（最有效的加速手段）

已有 llm_preprocess.summary 的数据跳过 LLM 调用，直接路由入库。通常占积压数据的 37-46%。如积压 22,877 条，其中 ~10,554 条可跳过 LLM。

## 积压清理规程

当 news_data 积压时（marker 远小于 MAX ID）:

### ⚠️ 步骤 0：检查已有进程与锁文件

在启动积压清理前，先确认没有其他 refine 进程在运行：

```bash
ps aux | grep postcrawl_refine | grep -v grep
ls -la /tmp/hermes-postcrawl-refine.lock 2>/dev/null
```

**不要同时启动多个 manual-backlog 进程** — 两个进程争锁，各写 0 条，浪费资源 6h+ 且无声。

确认无进程后再清理锁文件：

```bash
rm -f /tmp/hermes-postcrawl-refine.lock
```

### ⚠️ 第一步必须先验证模型

全量处理前，先用单条数据测试各模型的调用链能正常返回内容（不仅仅是 API 响应 200）:

```bash
cd /Users/loyuruan/.hermes
python3 -c "
import json, urllib.request
# 测试 deepseek
...
# 测试 讯飞
...
# 测试 glm-4.7 (从 auth.json 拿 credential)
...
"
```

### 摸清现状
```sql
SELECT MAX(id), COUNT(*) FROM news_data;
SELECT source, COUNT(*) FROM news_data WHERE id > marker值 GROUP BY source ORDER BY 2 DESC;

-- 难度分布（用于预估处理时间）
SELECT 
    CASE 
        WHEN extended_fields::text LIKE '%"summary"%' THEN 'skip_llm'
        WHEN LENGTH(COALESCE(content, '')) < 200 THEN 'easy'
        WHEN LENGTH(COALESCE(content, '')) < 1000 THEN 'medium'
        ELSE 'hard'
    END as difficulty,
    COUNT(*) as cnt
FROM news_data WHERE id > marker值 GROUP BY 1 ORDER BY 1;
```

### 前移 marker 到已处理位置

避免重复处理已有文件的 ID 范围：

```bash
# 找到 postcrawl_refine 格式文件的最大 ID
python3 -c "
import re; from pathlib import Path
ids = []
for f in Path('skills/rainevo/memory/macraw/finance/raw').rglob('*.md'):
    m = re.match(r'\d{8}_\d{6}-.+-(\d+)\.md$', f.name)
    if m:
        i = int(m.group(1))
        if 1 <= i <= 200000: ids.append(i)
print(f'最大 ID: {max(ids)}')
"
# 设置 marker 到该值附近（留少量安全缓冲）
```

### 注意锁文件

```bash
rm -f /tmp/hermes-postcrawl-refine.lock
```

### 测试路由（如果改过规则）
```bash
./venvs/no-agent-runtime/bin/python scripts/postcrawl_refine.py --window manual-backlog --limit 1000 --dry-run
```

### 正式跑
```bash
./venvs/no-agent-runtime/bin/python scripts/postcrawl_refine.py --window manual-backlog --limit 30000
```

### 监控
- 检查 `state/refine/marker.json` 是否更新
- 检查 macraw 最新文件 ID 是否推进
- 检查 log 中模型调用是否正常（避免 silent fallback 链吃掉错误）

## 常见问题

### 1. 锁文件残留
```bash
rm -f /tmp/hermes-postcrawl-refine.lock
```

### 2. marker 被重置
marker 文件 `state/refine/marker.json` 可能被意外重置。备份在 `marker.json.bak`。

### 3. 重复处理已有文件（代码隐患）
`write_macraw_file()` 在写入前检查文件存在性（基于 id 等字段的确定文件名），存在则跳过。但 `call_llm_summary()` 调用在文件检查之前，导致已存在的文件仍会调 LLM。

**建议优化**: 将文件存在性检查移到 LLM 调用之前。

### 4. wiki compile 超时
`trigger_compile()` 有 600s 超时。不影响 marker 更新（marker 在 compile 之前保存），后续 cron 会补编。

### 5. cron 从未执行
检查 `jobs.json` 中对应 job 的 `no_agent` 字段、`command_sha256`、脚本路径。

### 6. 模型 fallback 链吞掉错误
当前代码使用逐级 fallback（讯飞→glm→deepseek），中间失败只打 WARNING。如果 deepseek 也无声失败，则返回 None。处理大量积压时难发现 silent failure。

**建议**: 在结果 JSON 中增加 `model_used` 字段记录每条数据实际用了哪个模型。

### 7. 进程输出被管道缓冲
直接 `2>&1` 时 Python stderr 可能被完全缓冲，process log 看不到实时进度。用 `python -u`（unbuffered）或 `PYTHONUNBUFFERED=1` 可绕过。

**建议**: 正式跑时加 `PYTHONUNBUFFERED=1` 环境变量。

### 8. 所有模型同时不可用导致管道无声失效

**症状**：marker 持续推进，但 macraw 目录无新文件写入。fetched 数很大，written_files=0，所有模型 fallback 链都返回空内容。

**2026-06-26 实测**：27,874 条从 news_data 拉取，0 条写入 macraw，marker 被推进到 53800（大幅前移但零产出）。进程空转 6h+。

**检测方式**：
```bash
# 检查最近运行结果——0 条写入即有问题
grep -c "Written:" /tmp/postcrawl_refine_run.log 2>/dev/null || echo 0
find skills/rainevo/memory/macraw/finance/raw -name "*.md" -newer state/refine/marker.json | wc -l

# 检查模型调用——如果全是 WARNING 则所有模型不可用
grep -E "WARNING.*returned no content|WARNING.*call failed" <logfile> | tail -20
```

**根因**：三条模型全部失效——讯飞返回空 content（200 OK 但 content=""），glm-4.7 read timeout（Z.AI Coding Plan），deepseek-v4-flash 空 content。fallback 链被无声消耗，每一条都等完三个超时/失败才跳过，最终产出 0。Pipeline 继续推进 marker，后续轮次直接跳过这批数据。

**恢复**：
1. 先修复模型链路（检查 API key、endpoint、quota）
2. 修复后才启动积压清理
3. 单模型验证通过后再全量跑
4. 如果有已跳过的大段数据，修正 marker 位置到实际已处理位置

**预防**：积压清理前必须先验证至少一个模型能正常返回非空内容。不要信任 fallback 链能自动绕过不可用模型。

### 9. 并发手动积压进程

**症状**：两个 `postcrawl_refine.py --window manual-backlog --limit 30000` 进程同时运行，入参相同，各写 0 条。

**2026-06-26 实测**：17:29 启动一个（nohup & 后台），19:31 再启动一个。第二个获取锁，第一个持续空转。锁文件 2h 后变 stale，但不会自动清理旧进程，两个进程在 OS 层都在消耗内存和 API 额度。

**预防**：
- 启动积压清理前 `ps aux | grep postcrawl_refine` 确认无已运行进程
- 启动后盯日志 `tail -f <logfile>` 确认有实际写入，而非花式 fallback
- 不要用 `nohup` + `&` 快速连续启动——确保上一个已结束或被杀再启动
- 锁文件 `rm -f /tmp/hermes-postcrawl-refine.lock` 只在确认无进程后执行

## 验证 SQL

```sql
-- 检查某条是否已处理到 macraw
SELECT id, source, title FROM news_data WHERE id = 某值;

-- 检查积压
SELECT COUNT(*) FROM news_data WHERE id > (
  SELECT (json_data->>'last_processed_id')::int 
  FROM (SELECT pg_read_file('state/refine/marker.json')::json AS json_data) sub
);

-- 路由检查：某 source 的未处理数据
SELECT source, COUNT(*) FROM news_data WHERE id > 某值 GROUP BY source ORDER BY 2 DESC;
```

## 不适用

- 数据输入（写入 news_data）→ 用 `news-data-ingest` skill
- Wiki 编译本身 → 玄武负责
- 爬虫调度 → 各爬虫 cron
