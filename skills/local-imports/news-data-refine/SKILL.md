---
name: news-data-refine
description: 从 news_data 提取、LLM 摘要、按来源/分类路由、写入 macraw/finance/daily-info/ 目录的提炼管道。覆盖 postcrawl_refine.py 运维、积压清理、路由规则修改、模型选型、cron 调度。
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

> ⚠️ **Phase 2 (2026-07-06)**: 输出路径从 `raw/` → `daily-info/`。`raw/` 已 Frozen，所有新写入走 `daily-info/`。

## 管道架构

```
爬虫 (多个 cron) → news_data (PostgreSQL)
                → postcrawl_refine.py (每轮爬虫后触发)
                → macraw/finance/daily-info/{子目录}/*.md
                → wiki compile (xuanwu)
```

**核心脚本**: `skills/rainevo/scripts/postcrawl_refine.py` (1360+ 行，持续演化中)

**macraw 根目录**: `skills/rainevo/memory/macraw/finance/daily-info/`

**marker 文件**: `state/refine/marker.json` — 记录已处理的最大 news_data.id，增量模式。

**5 个 refine cron**（均在 profile=xuanwu 上运行）:
| cron id | 调度 | 说明 |
|---|---|---|
| refine-crawl-01-midnight | 03:35 CST | 午夜提炼 |
| refine-crawl-02-morning | 08:20 CST | 早间提炼 |
| refine-crawl-03-noon | 12:00 CST | 午间提炼 |
| refine-crawl-04-post-market | 16:20 CST | 盘后提炼 |
| refine-crawl-05-evening | 20:25 CST | 晚间提炼 |

每个 cron 用 no_agent 模式执行 `scripts/cron/no_agent/postcrawl-refine-crawl-XX.sh`，默认 limit=500。 <!-- REPLACED by ~/.hermes/scripts/review_gate.sh -->

## 路由规则 (`route_category()`)

路由决策基于 source + llm_preprocess.category，4 步优先级链:

```
Step 1: FALLBACK_SUBDIRS          — source 关键词匹配 (retail/emotion → retail-sentiment)
Step 2: ROUTING_MATRIX            — 精确 (source_set, category_set) → subdir 映射
Step 3: 遗留来源硬编码            — jinfutou→其他新闻, 发现报告变体→宏观研究
Step 4: DEFAULT_FALLBACK_SUBDIR   — "其他新闻"（非 "每日信息汇总"）
```

ROUTING_MATRIX 匹配逻辑（2026-07-07 v2 扩展）:
- `cat_set = set()` 表示「匹配任何 category」，作为该 source 的兜底
- `cat_set != set()` 时只匹配**精确** category 值（不是前缀/包含）
- 同一 source 的精确匹配行排前，兜底行（`set()`）排后

### ROUTING_MATRIX（25 条规则，2026-07-07 扩展）

| Source | Category 匹配 | 路由到 daily-info/ |
|---|---|---|
| zsxq/知识星球 | AI算力/AI板块/算力/芯片/半导体/GPU/光模块/光通信/CPO/HBM/AI服务器 | ai-computing/ |
| zsxq/知识星球 | 宏观研究/宏观经济/市场热点/行业资讯/政策宏观/金融/政策/经济/市场 | 宏观研究/ |
| zsxq/知识星球 | 个股分析/股票分析/个股/股票 | 个股分析/ |
| zsxq/知识星球 | 散户情绪/情绪/散户 | retail-sentiment/ |
| zsxq/知识星球 | 新能源/光伏/锂电/储能/风电/电动车/电池 | new-energy/ |
| zsxq/知识星球 | 消费医药/消费/医药/白酒/食品/CRO/创新药 | consumer-healthcare/ |
| zsxq/知识星球 | 高端制造/机器人/军工/航天/低空经济/自动化 | market-hotspots/ |
| zsxq/知识星球 | 周期行业/化工/有色/钢铁/煤炭/石油/材料/期货 | cyclical-industries/ |
| zsxq/知识星球 | 金融地产/银行/券商/保险/地产 | market-hotspots/ |
| zsxq/知识星球 | 方法论/投资体系/框架/策略 | methodology/ |
| zsxq/知识星球 | 交易规则/交易制度/QMT/实盘 | trading-rules/ |
| zsxq/知识星球 | **（任意空/其他）** | 每日信息汇总/ |
| xueqiu/雪球 | 宏观研究/宏观经济/市场热点/行业资讯/政策宏观/金融/市场 | 宏观研究/ |
| xueqiu/雪球 | 散户情绪/情绪/散户/股民 | retail-sentiment/ |
| xueqiu/雪球 | **（默认）** | 个股分析/ |
| eastmoney_news/东方财富 | AI算力/AI板块/算力/芯片/半导体 | ai-computing/ |
| eastmoney_news/东方财富 | 个股分析/个股/股票 | 个股分析/ |
| eastmoney_news/东方财富 | 新能源/光伏/锂电/储能/风电/电动车 | new-energy/ |
| eastmoney_news/东方财富 | 消费医药/消费/医药 | consumer-healthcare/ |
| eastmoney_news/东方财富 | 高端制造/机器人/军工 | market-hotspots/ |
| eastmoney_news/东方财富 | 周期行业/化工/有色/钢铁 | cyclical-industries/ |
| eastmoney_news/东方财富 | 散户情绪/情绪/散户 | retail-sentiment/ |
| eastmoney_news/东方财富 | **（默认）** | 宏观研究/ |
| 发现报告/fxbaogao | **（全部）** | 宏观研究/ |
| 韭研公社/jiuyan | **（全部）** | 个股分析/ |

**macraw/finance/ 目录 vs daily-info/ 子目录的区别**:
- macraw/finance/ 顶层是历史遗留（en/cn 混用）：ai-computing/ consumer-healthcare/ cyclical-industries/ macro-analysis/ market-hotspots/ methodology/ new-energy/ policy/ retail-sentiment/ stock/ stock-analysis/ trading-rules/ xueqiu/ zsxq/
- Phase 2 (2026-07-06) 后所有新写入走 **macraw/finance/daily-info/{subdir}/**
- subdir 使用原本的**英文目录名**以保持目录名一致性（ai-computing/ consumer-healthcare/ 等）
- 注意：目录 `market-hotspots/` 并非 `高端制造` 或 `金融地产`，而是作为无对应纯净目录时的**聚合兜底**

### ⚠️ 路径陷阱：runtime 自动创建不存在的目录

`write_macraw_file()` 有 `subdir_path.mkdir(parents=True, exist_ok=True)`，会**自动创建不存在的目录**。添加新路由规则前必须验证目标目录已存在于 `macraw/finance/daily-info/` 下，否则可能产生野目录。

验证当前 daily-info 子目录：
```bash
ls -d ~/.hermes/skills/rainevo/memory/macraw/finance/daily-info/*/
```

### ✅ 已修复：默认 fallback 不再污染每日信息汇总（2026-07-07）

`DEFAULT_FALLBACK_SUBDIR` 已从 `"每日信息汇总"` **改为 `"其他新闻"`**，避免未知来源内容误入每日信息汇总的编译位置。

**修复内容**：
- `DEFAULT_FALLBACK_SUBDIR = "其他新闻"` — 兜底不再指向每日信息汇总
- jinfutou/金斧头 → 其他新闻（原→每日信息汇总）
- jiuyan/韭研公社 → 个股分析（原→category 匹配或每日信息汇总）

**验证方式**（2026-07-07 实测 500 条）：
```bash
cd ~/.hermes && python3 -c "
from skills.rainevo.scripts.postcrawl_refine import route_category, ROUTING_MATRIX, DEFAULT_FALLBACK_SUBDIR
# 检查默认值
print('DEFAULT:', DEFAULT_FALLBACK_SUBDIR)
# 测试路由
for src, cat, exp in [('zsxq', '宏观研究', '宏观研究'), ('zsxq','AI算力','ai-computing'),
                       ('zsxq','','每日信息汇总'), ('jinfutou','','其他新闻'),
                       ('unknown','','其他新闻')]:
    r = route_category(src, cat)
    ok = '✅' if r == exp else '❌'
    print(f'{ok} src={src} cat={cat} → {r} (exp {exp})')
"
```

### 已修复的路由条目历史

| 日期 | 修复 | commit |
|---|---|---|
| 2026-07-02 | 发现报告精确路由 | 92d64265 |
| 2026-07-07 | ROUTING_MATRIX 扩展 6→25, DEFAULT_FALLBACK→其他新闻 | 本次 |

## ROUTING_MATRIX 扩展规程

当新增爬虫 source 或需要调整路由时：

1. **确认目标目录存在**：`ls -d ~/.hermes/skills/rainevo/memory/macraw/finance/daily-info/*/`
2. **确定 category_set**：检查 news_data 中该 source 的 llm_preprocess.category 值分布
   ```sql
   SELECT llm_preprocess->>'category', COUNT(*)
   FROM news_data WHERE source = '你的source' AND extended_fields::jsonb ? 'llm_preprocess'
   GROUP BY 1 ORDER BY 2 DESC;
   ```
3. **添加条目**：精确匹配行在前，兜底行（`set()`）在后，插入到对应 source 分组区
4. **验证**：运行单元测试模式检查路由结果
   ```bash
   cd ~/.hermes && python3 -c "
   from skills.rainevo.scripts.postcrawl_refine import route_category
   tests = [('你的source', '你的category', '预期dir')]
   for src, cat, exp in tests:
       r = route_category(src, cat)
       assert r == exp, f'{src}/{cat} → {r} != {exp}'
   print('ALL OK')
   "
   ```

## 模型选型

`call_llm_summary(item, difficulty)` 根据 difficulty 分类调用不同模型。

### 多模型路由（2026-06-27 修正）

> ⚠️ **2026-06-27 朱雀根因研究结论**：此前认为 `reasoning_effort:none` / `thinking:disabled` 能关闭 reasoning 的判断是错误的。
> 各 provider 实际表现、根因和修复方案见下方「关键发现」段。完整朱雀研究方案见 `~/.hermes/plans/llm-provider-fix-2026-06-27.md`。

| difficulty | 判断条件 | 模型 | 端点 | timeout | max_tokens | thinking 控制 |
|---|---|---|---|---|---|---|
| skip_llm | llm_preprocess 有 summary | 跳过 LLM | — | — | — | — |
| easy | 内容 < 200 字 | 讯飞 astron-code-latest | maas-coding-api.cn-huabei-1.xf-yun.com/v2 | 30s | **1200** | `reasoning_effort:none` 无效，见下方#1 |
| medium | 内容 200-1000 字 | glm-5-turbo (via zai coding plan) | open.bigmodel.cn/api/coding/paas/v4 | 60s | **1200** | 去掉 reasoning_effort，见下方#2 |
| hard | 内容 > 1000 字 | deepseek-v4-flash | api.deepseek.com/v1 | 30s | 自定 | **必须** `thinking:{type:"disabled"}`，见下方#3 |
| fallback | 主 provider 失败 | deepseek-v4-flash non-thinking | api.deepseek.com/v1 | 30s | 自定 | `thinking:{type:"disabled"}` |

### 关键发现（2026-06-27 朱雀根因研究修正）

#### 1. 讯飞 `astron-code-latest`

**旧认知**（错误）：`reasoning_effort:none` 可关闭 reasoning，`max_tokens=200` 够用。

**根因**：endpoint/model/key 都可用。但内部有 hidden reasoning **无法通过 API 参数关闭**。`reasoning_effort:none` 和 `thinking:{type:"disabled"}` 均无效。当 `max_tokens=200` 时，reasoning 消耗掉大部分输出预算，`message.content` 为空或严重截断（如仅剩"公司公告显示"6 字）。

**修复**：
- `max_tokens` 从 200 提到 **1200**（主公 2026-06-27 明确允许再提高）
- 不依赖 reasoning 控制参数
- 日志记录 `content_len/reasoning_len/finish_reason/usage`

**Live probe 证据**：
- `max_tokens=10`：HTTP 200, content_len=0, reasoning_len=16（所有 token 在 reasoning）
- `max_tokens=200`：content_len=6（严重截断）
- `max_tokens=800`：content_len=51（正常摘要）
- 推荐 1200 保证 content 充足

#### 2. GLM `glm-5-turbo` via ZAI coding plan

**旧认知**（错误）：需 `reasoning_effort:none` 关 reasoning，timeout 不够。

**根因**：auth.json `credential_pool.zai` 的 base_url/token 正确。但 `reasoning_effort:none` **实际未关闭 reasoning**，且显著增加延迟（最小请求 3.69s → 28.06s）。HTTP 400 来自用 `zhipuai-coding-plan/glm-5-turbo`（wrapper 前缀）—— raw coding endpoint 只能用 `glm-5-turbo`。普通 paas endpoint（`/api/paas/v4` + env GLM/ZHIPU key）当前 429 余额不足。

**修复**：
- 保持 `base_url=https://open.bigmodel.cn/api/coding/paas/v4`
- 保持 raw `model=glm-5-turbo`
- **去掉 `reasoning_effort:none`**（不传该参数）
- `max_tokens` 提到 **1200**
- 不使用 `zhipuai-coding-plan/glm-5-turbo`（会 400 code 1211）
- timeout 留 60s，但 healthcheck 超 20s 视为 degraded 并 fallback

**Live probe 证据**：
- 最小请求 + `reasoning_effort:none`：28.06s，content="OK"，reasoning_len=246
- 最小请求 **无 reasoning_effort**：3.69s，content="OK"，reasoning_len=267（去掉无效参数后快 7.6x）
- `zhipuai-coding-plan/glm-5-turbo`：HTTP 400 code 1211 模型不存在
- 普通 paas endpoint：429 余额不足

#### 3. DeepSeek `deepseek-v4-flash`

**旧认知**（错误）："无 thinking 问题，稳定主力"。

**根因**：端点/model/key 都正常。但 V4 Flash **默认 thinking enabled**。`max_tokens` 较小时，reasoning 吃掉所有输出预算，`message.content` 为空而 `reasoning_content` 非空。脚本只读 `message.content`，所以判为失败。

**修复**：
- 保持 `base_url=https://api.deepseek.com/v1`
- 保持 `model=deepseek-v4-flash`
- 请求体 **必须**加 `"thinking": {"type": "disabled"}`
- 不要传 `reasoning_effort:none`（V4 只允许 high/max；关闭 thinking 用 `thinking.type=disabled`）
- `deepseek-chat` 可作为临时 fallback（当前映射到 V4 non-thinking），但 2026-07-24 deprecate

**Live probe 证据**：
- 不加 `thinking:disabled`：HTTP 200, content_len=0, reasoning_len=16, finish_reason=length
- 加 `thinking:{type:"disabled"}`：HTTP 200, content="OK", 0.61s, has_reasoning=False
- `deepseek-chat` 兼容 model：也返回 content="OK"（临时兜底）

### 恢复优先级（朱雀建议）

| 优先级 | Provider | 预计时间 | 做法 |
|---|---|---|---|
| **A 最快** | DeepSeek non-thinking | 15-30 min | 加 `thinking:disabled`，作为 hard/fallback 主路由 |
| **B 质量高** | GLM glm-5-turbo | 30-60 min | 去掉 reasoning_effort，max_tokens 提至 1200 |
| **C 补充** | 讯飞 astron | 30-60 min | max_tokens 提至 1200 |

双保险策略：每 run 开始先 provider healthcheck → healthcheck fail 的 provider 本 run 禁用 → 全部 down 时 fail-fast/stall marker（不写无摘要文件）。

### provider healthcheck

修复后新增 `--healthcheck-only` 模式。每 run 开始时执行一次 provider healthcheck：

```python
# DeepSeek 验证：thinking disabled 后 0.6s 返回 "OK"
payload = {'model':'deepseek-v4-flash','messages':[{'role':'user','content':'请只输出：OK'}],
           'max_tokens':10,'temperature':0,'thinking':{'type':'disabled'}}
# 验收：content="OK", has_reasoning=False

# GLM 验证：不传 reasoning_effort
payload = {'model':'glm-5-turbo','messages':[{'role':'user','content':'请只输出：OK'}],
           'max_tokens':10,'temperature':0}
# 验收：HTTP 200, content 非空, elapsed <20s

# 讯飞验证：用 postcrawl-style 长输入避免 OK-only 假阳性
content = '长文本摘要请求...'[:1500]
payload = {'model':'astron-code-latest','max_tokens':1200,..., 'messages':[
    {'role':'user','content':'为以下新闻写20-80字中文摘要：'+content}]}
# 验收：content 非空，完整摘要（不是 3-10 字截断）
```

healthcheck 判定：HTTP 2xx + `choices[0].message.content.strip()` 非空。healthcheck fail 的 provider 本 run 初始禁用。
healthcheck 输出 `provider_health`，不打印 token。

### `--fallback-summary` 模式

当所有 LLM provider 都 disabled 时：
- **默认**：fail-fast，stall marker，不写文件，exit 非零
- **`--fallback-summary content-prefix`**：用 content 前 200 字做摘要，写入 macraw，推进 marker（主公选的 B 方案，用于旧数据批量追赶）

### credential 解析策略

`call_llm_summary()` 中各模型的 API key 获取方式不同:
| 模型 | key 来源 | 获取方式 |
|---|---|---|
| deepseek | env / .env 文件 | `_load_env_var("DEEPSEEK_API_KEY")` |
| 讯飞 | workspace/.env | `_load_env_var("XUNFEI_API_KEY")` |
| glm-5-turbo | auth.json credential_pool.zai | 读取 auth.json，遍历 zai credentials，找 `access_token` 存在且 base_url 含 `open.bigmodel.cn` 的条目 |

`_load_env_var()` 搜索顺序: `os.environ` → `skills/SupremeFormless/.env` → 工作区根目录 `.env`

**zai credential 关键结构**（auth.json）:
```python
for cred in auth_data["credential_pool"]["zai"]:
    token = cred.get("access_token")
    base = cred.get("base_url", "")
    if token and "open.bigmodel.cn" in base:
        # 使用此 credential 调用 glm-5-turbo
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
# 测试 glm-5-turbo (从 auth.json 拿 credential)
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
for f in Path('skills/rainevo/memory/macraw/finance/daily-info').rglob('*.md'):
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
./venvs/no-agent-runtime/bin/python skills/rainevo/scripts/postcrawl_refine.py --window manual-backlog --limit 1000 --dry-run
```

### 正式跑（B 方案：积压 >5000 时推荐）

**B 方案** — 使用 `--fallback-summary content-prefix`，LLM 成功时正常摘要，失败时用 content 前缀写入，不 stall marker：

```bash
cd /Users/loyuruan/.hermes
python3 skills/rainevo/scripts/postcrawl_refine.py --window backlog-catchup --limit 30000 --fallback-summary content-prefix
```

**⚠️ 每日 session reset 杀进程**：Hermes 每日重置会终止上一会话启动的 `terminal(background=true)` 进程。超长 catchup（>1h）可能中途被 SIGTERM（exit 143）。已写入的文件不丢（后续重跑时已存在→duplicate_skipped），但 marker 不更新。检测：
```bash
grep -E "exit code.*SIGTERM|exit code 143" <logfile> 2>/dev/null
find skills/rainevo/memory/macraw/finance/daily-info -name "*.md" -newer state/refine/marker.json | wc -l
```
恢复：`rm -f /tmp/hermes-postcrawl-refine.lock` 后重新启动 catchup。或在 session 不易重置的时间窗口启动。

**非 B 方案（正常 LLM 摘要）**：
```bash
./venvs/no-agent-runtime/bin/python skills/rainevo/scripts/postcrawl_refine.py --window manual-backlog --limit 1000
```

### 执行顺序铁律（2026-06-27 主公明确）

先修 LLM provider → review gate + commit → 再执行 B 方案清积压。LLM 不可用时跑 B 方案是浪费——等 provider 修好后再清积压可获得正常摘要质量。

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
find skills/rainevo/memory/macraw/finance/daily-info -name "*.md" -newer state/refine/marker.json | wc -l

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

### 10. 每日 session reset 杀死长期后台进程

**症状**：`--limit 30000` 的 manual-backlog 进程运行中途突然被 SIGTERM（exit code 143），files 已写入但 marker 未更新。

**2026-06-27 实测**：09:13 启动 B 方案 catchup（`--limit 30000 --fallback-summary content-prefix`），约 10:02 被每日 Hermes session reset 杀掉。已写入 863+ 文件，marker 停在 65582（来自上一轮 refine-02 cron）。后续 cron 跑 500 条全部 `duplicate_skipped`（文件已存在），推进 marker 但不再调用 LLM。

**根因**：Hermes 每日重置会话时会终止上一轮会话启动的所有后台进程（`terminal(background=true)`）。这不是 refine 独有，而是 Hermes 平台行为。用 `cronjob` 创建的 no_agent 型任务不受影响（因为不由当前 session 进程管理），但大象手动派工启动的后台进程都会被杀。

**检测**：
```bash
# 进程是否被 kill
grep -E "exit code.*SIGTERM|exit code 143" <logfile>

# 检查实际最新写入的文件（比 marker 更新）
find skills/rainevo/memory/macraw/finance/daily-info/ -type f -name "*.md" -newer state/refine/marker.json | wc -l

# 检查未来 cron 是否重复处理
# refine-03/04/05 会从 marker 开始拉 500 条，发现文件已存在 → duplicate_skipped
```

**恢复步骤**：
1. 确认无 refine 进程在运行：`ps aux | grep postcrawl_refine | grep -v grep`
2. 清理锁文件：`rm -f /tmp/hermes-postcrawl-refine.lock`
3. 重新启动 catchup（同一入参，已有文件会被跳过）：
   ```bash
   cd /Users/loyuruan/.hermes
   python3 skills/rainevo/scripts/postcrawl_refine.py --window manual-backlog --limit 30000 --fallback-summary content-prefix
   ```
4. 如果 kill 发生在 session 切换时，需要手动重跑——cron 仅 500/次，无法替代全量 catchup

**预防**：
- 超长 manual-backlog（>1h 的那种）最好在**无 session reset 风险**的时间窗口启动
- 或者把任务注册为 cron job（但限制 500/tick 速度慢）
- 启动后周期性 poll 检查进度：`process(action='log', session_id='<id>') | tail -10`
- 如果被 kill, **不需要修正 marker**——已有文件被新 run 发现即为 duplicate_skipped，等价于已处理

### 11. review_gate.sh 是 shell 脚本，不是 Python

**错误操作**：
```bash
python3 ~/.hermes/scripts/review_gate.sh
# 报 SyntaxError: invalid syntax
```

**正确操作**：
```bash
bash ~/.hermes/scripts/review_gate.sh --path skills/rainevo/scripts/postcrawl_refine.py
```

`review_gate.sh` 是 bash shell 脚本，不是 Python 脚本。Hermes 的 review_gate 文件是 `.sh` 后缀，必须用 bash 运行。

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

## 按需引用

| 需要 | 文件 |
|---|---|
| LLM provider 空 content 根因诊断（DeepSeek/讯飞/GLM thinking 问题） | `references/llm-provider-thinking-empty-content-2026-06-27.md` |
| 2026-06-26 多模型无声失效 + 并发手动进程事故 | `references/multi-model-silent-failure-2026-06-26.md` |
| 2026-07-07 ROUTING_MATRIX 扩展详情（25 条规则、目录映射 gotcha） | `references/routing-expansion-2026-07-07.md` |
| 路由规则演化历史 | `references/routing-model-history.md` |
| 编译管道写入模式审计（覆盖 vs 追加排查，2026-07-02） | `references/compile-pipeline-write-mode-2026-07-02.md` |
