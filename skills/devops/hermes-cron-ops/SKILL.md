---
name: hermes-cron-ops
description: 大象手动⽇常 cron 运维——故障排查、补跑、产出核验。与玄武的自动愈合不同，本 skill 是面对主公直接指令、主动按需执行的诊断-修复-验证闭环。覆盖场景：主公问"今天哪些未正常跑的补跑一次"、主公问"今天爬虫跑了多少数据"。
---

# Hermes Cron Ops — 大象手动运维

## Cron 调度周期调优：匹配内容产出节奏

当 cron 运行频率显著高于内容产出频率（如每 30min 运行但内容 1-2 轮就发完），会导致大量空跑浪费。**合理做法是将调度周期与内容产出节奏对齐**。

### 信号识别

| 信号 | 含义 | 操作 |
|---|---|---|
| `forwarded: 0, queued: 0` 连续 N 轮 + 当日已发满预期量 | 内容已耗尽，多轮空跑 | 降低调度频率 |
| `total_posts_today` 在 1-2 轮后不再变化 + `forwarded: 0` | 每日内容业务量远小于 cron 周期 | 对齐到每 2-4h |
| 周末 vs 工作日内容量差异显著（周末无盘后 crawl） | 结构性产出差异 | 保持当前频率但确认周末空跑可接受 |

### 诊断流程

```bash
# 1. 看 cron 日志：最近 10 轮的 forwarded 值
ls -lt ~/.hermes/logs/cron/no_agent/<job>_*.log | head -10 \
  | awk '{print $NF}' | while read f; do echo -n "$(basename $f) "; grep -o '"forwarded": [0-9]*' "$f" 2>/dev/null; done

# 2. 看 DB 当日可转发量（以 huben-zsxq 为例）
cd ~/.hermes && python3 -c "
from skills.SupremeFormless.core.settings import get_db_config
import psycopg
cfg = get_db_config()
conn = psycopg.connect(**cfg)
with conn.cursor() as cur:
    cur.execute('''SELECT COUNT(*) FROM news_data
        WHERE source = '知识星球'
          AND group_name IN ('基业长青','金斧头','短评&信息')
          AND COALESCE(extended_fields->>''forwarded_to_huben'',''false'') <> ''true''
          AND COALESCE(extended_fields->>''forward_skip_reason'','''') = ''''
          AND created_at >= CURRENT_DATE''')
    print(f'当日可转发: {cur.fetchone()[0]} 条')
"

# 3. 对比：N 轮 × 每轮限量的理论吞吐 vs 实际日产出
```

### 实战案例（2026-07-04：huben-forward-regular）

- **调度前**：`0,30 7-23 * * *`（每 30min，32 轮/天）
- **当日产出**：30 条知识星球内容，1.5 轮发完
- **多余**：30 轮空跑
- **调度后**：`0 7,9,11,13,15,17,19,21,23 * * *`（每 2h，9 轮/天）
- **FORWARD_ZSXQ_LIMIT**：40 条/轮，与用户期望的 40-50 条封顶一致

### 修改铁律

- 使用 **CLI** `hermes cron edit <job_id> [OPTIONS]` 修改（推荐），或 `cronjob(action='update', ...)` MCP 形式——**不要**直接编辑 `jobs.json`
- **⚠️ `cronjob` 不是一个 shell 命令**——`cronjob: command not found` 是常见误操作。正确 CLI 是 `hermes cron edit`；MCP 形式才用 `cronjob(action='update', ...)`
- `hermes cron edit` 支持的选项（常用）：`--no-agent` / `--agent`、`--deliver <target>`、`--script <path>`、`--prompt "<text>"`、`--schedule "<cron>"`、`--name "<name>"`、`--clear-skills`、`--skill <name>` / `--add-skill` / `--remove-skill`
- 修改后立即用 `hermes cron list` 校验 `schedule` 和 `next_run_at` 字段
- 周末 vs 工作日的产出差异通过调度周期包容（如 2h 窗口足够消化任何工作日峰值）

### Job ID 格式注意

Job ID 不统一——有的是完整 UUID（`4ea7577b-fdc6-4592-9a13-91c6a80fbdcc`），有的是短 ID（`a8fc70e87d0d`）。`hermes cron edit` 要求**完整匹配**（短 ID 会报 `Job not found`）。查询 jobs.json 获取完整 ID：

```python
python3 -c "
import json
with open('cron/jobs.json') as f:
    data = json.load(f)
jobs = data.get('jobs', data) if isinstance(data, dict) else data
if isinstance(jobs, dict):
    jobs = jobs.get('jobs', [])
for j in jobs:
    jid = j.get('id', '')
    if jid.startswith('<short_id>'):
        print(f'{j[\"id\"]} | {j.get(\"name\",\"?\")}')
"
```

## Cron 前向产能审计 — forward 是否吃得下上游爬虫产出（2026-07-08 实战）

Forward cron（如虎贲发帖）的产能必须与上游爬虫节奏匹配，否则即使 cron 全部成功运行（status=ok），也存在结构性积压和跨日数据丢失。

### 信号识别

| 信号 | 含义 |
|------|------|
| 主公问"能否把当天的信息发完"、"为啥今天还有这么多没发" | 用户明确触发 |
| cron 全部 ok 但 `total_posts_today` 远低于当日知识星球入库量 | 产能不足 — 常规轮不够发完 |
| 晚间 crawl/refine 窗口后无 forward 轮次（最后一轮与晚间窗口之间有空隙） | 时间编排缺口 |
| `huben-forward-final` 被暂停且当日有晚间爬虫 | 安全网拆除 |
| DB pending 分布中 20:00 后窗口有大量未转发数据 | 晚间窗口缺失 |

### 诊断流程（6 步）

#### 1. 建立完整时间线（crawl → refine → forward 匹配）

```bash
# 从 cron 列表提取所有爬虫/提炼/前向 job 的 schedule
cronjob(action='list')
```

绘制映射表：

| 时段 | crawl | refine | forward (regular) | 匹配？ |
|------|-------|--------|-------------------|--------|
| 午夜 00:00 | crawl-01 (00:00) | refine-01 (03:50) | 07:15 | ✅ |
| 早间 08:00 | crawl-02 (08:00) | refine-02 (08:30) | 09:15 | ✅ |
| 上午 10:00 | crawl-03 (10:00) | refine-03 (13:30) | 15:15 | ✅（跳过 13:15 因 refine 未就绪） |
| 盘后 16:00 | crawl-04 (16:00) | refine-04 (18:25) | 19:15 | ⚠️ 单轮 40 条够不够？ |
| 晚间 20:06 | crawl-05 (20:06) | refine-05 (20:45) | — | ❌ **无匹配轮次** |
| 兜底 23:30 | — | — | final（可能暂停） | ⛔ **安全网状态待确认** |

#### 2. 计算 forward 日理论吞吐量

常规轮总容量 = N 轮 × 每轮上限

如 `huben-forward-regular`：7 轮 × 40 条 = 280 条/天（含 final 轮则无上限，实为 drain all）

#### 3. 查 DB 当日产出总量（以知识星球源为例）

```python
import sys; sys.path.insert(0, '/Users/loyuruan/.hermes')
from skills.SupremeFormless.core.settings import get_db_url
import psycopg
with psycopg.connect(get_db_url()) as conn, conn.cursor() as cur:
    cur.execute("""
        SELECT created_at::date AS date, COUNT(*) AS total,
            SUM(CASE WHEN COALESCE(extended_fields->>'forwarded_to_huben','false')='true' THEN 1 ELSE 0 END) AS forwarded,
            SUM(CASE WHEN COALESCE(extended_fields->>'forwarded_to_huben','false')!='true' 
                 AND COALESCE(extended_fields->>'forward_skip_reason','')='' THEN 1 ELSE 0 END) AS pending
        FROM news_data 
        WHERE source='知识星球' AND group_name IN ('基业长青','金斧头','短评&信息')
            AND created_at >= CURRENT_DATE
        GROUP BY created_at::date
    """)
```

#### 4. 按 crawl 窗口细分（定位瓶颈时段）

```python
cur.execute("""
    SELECT date_trunc('hour', created_at) AS hour, group_name, COUNT(*) as cnt,
        SUM(CASE WHEN COALESCE(extended_fields->>'forwarded_to_huben','false')='true' THEN 1 ELSE 0 END) AS fwd
    FROM news_data 
    WHERE source='知识星球' AND group_name IN ('基业长青','金斧头','短评&信息')
        AND created_at >= CURRENT_DATE AND created_at < CURRENT_DATE + 1
    GROUP BY date_trunc('hour', created_at), group_name
    ORDER BY hour
""")
```

定位：
- **16:00 盘后窗口**：产出远超单轮 40 条 → 容量不足 → 剩余积压
- **20:00 后**：产出 44+ 条但无 forward 轮次 → 时间缺口

#### 5. 判断跨日丢失风险

forward 脚本用 `--created-since-date $(date +%Y-%m-%d)` 限定**仅发当天数据**（`WHERE created_at >= CURRENT_DATE`）。当日最后一轮前未转发的内容，次日 forward 轮次**不会自动捡起**——定时轮次查的是次日的 `created_at >= 次日`。

诊断 SQL：
```python
cur.execute("""
    SELECT created_at::date, group_name, COUNT(*) 
    FROM news_data 
    WHERE source='知识星球'
        AND COALESCE(extended_fields->>'forwarded_to_huben','false')!='true'
        AND COALESCE(extended_fields->>'forward_skip_reason','')=''
        AND created_at >= CURRENT_DATE - 1 AND created_at < CURRENT_DATE
    GROUP BY created_at::date, group_name
""")
# 有结果 = 被遗漏的前日数据
```

#### 6. 评估 final 轮作用与状态

```bash
# 查 final 轮是否在工作
cronjob action=list | grep 'forward-final\|末轮\|兜底'
# 关注：enabled 和 paused_at 字段
```

Final 轮是**无上限 drain-all** 模式，设计上就是兜住常规轮放不下的剩余数据。被暂停 = 安全网拆除。

### 实战案例（2026-07-08：虎贲）

| 指标 | 值 |
|------|-----|
| forward 常规轮容量 | 7 轮 × 40 条 = 280 条 |
| 当日知识星球入库 | 433 条 |
| 已转发 | 216 条（49.8%） |
| **积压** | **217 条** |
| final 轮 | 已暂停 — 无法兜底 |
| 跨日丢失风险 | 151+ 条（盘后 16:00 溢出 107 + 晚间 20:06 产出 44 条）|

### 修复方向

| 问题 | 修复 | 复杂度 |
|------|------|--------|
| 常规轮上限不足 | 提高 `FORWARD_ZSXQ_LIMIT`（40→60 或更高）或增加轮次 | 低 |
| 晚间无 forward 窗口 | 在 21:00-22:00 之间增加一轮常规轮 | 低 |
| final 轮暂停 | 恢复 `huben-forward-final` 定时发帖末轮（23:30） | 低 |
| cross-day 丢失 | 确认 forward SQL 使用双条件 `created_at >= 今天 AND (forwarded_to_huben IS NULL OR forwarded_to_huben=false)` 保证幂等；补发历史数据时临时改 `--created-since-date` 手动触发 | 低-中 |

### 修复量化方案（2026-07-08 实战）

修复方向明确后，需给出**具体数值**和**优先级**让执角色直接落地。以下基于 7/8 日志数据的精确方案：

#### 优先级

| 优先级 | 措施 | 当前值 | 目标值 | 效果 | 耗时估计 |
|--------|------|--------|--------|------|---------|
| **P0** | 常规轮 LIMIT | 40 | **60** | 单轮 60×13s≈13min，远低于 hard_timeout=3000s | 2min |
| **P0** | 加第 8 轮 21:15 | 最后一轮 19:15 | **cron 追加 `21`** | 堵上晚间 44 条缺口，承接 20:00 refine 产出 | 2min |
| **P0** | 恢复末轮 | paused | **unpaused** | 跨日安全阀恢复 | 1min |
| **P1** | 末轮间隔优化 | 45s | **12s** | 末轮 170 条从 2.1h→34min，单 soft_timeout 窗口内消化整日积压 | 2min |

#### 量化依据（来自 7/8 日志）

| 轮次 | 条数 | 耗时 | 实际间隔 | 重试占比 |
|------|------|------|---------|---------|
| 11:15 | 40 | 536s | 12.8s | ~10% |
| 13:15 | 40 | 551s | 13.1s | ~10% |
| 17:15 | 40 | 545s | 13.6s | ~15% |
| 19:15 | 40 | 512s | 12.8s | ~10% |

**结论**：每条约 12-14s（含重试）。LIMIT=60 需 720-840s（12-14min），远低于 3000s 硬超时。**实际瓶颈不是超时，是 LIMIT 太低。**

#### 预期效果

```
当前:  7轮 × 40 = 280 条/天  实际需求 433 → 缺口 153 条 (35%)
优化:  8轮 × 60 = 480 条/天  > 433 → 余量 ~11%
         + 末轮兜底 (无上限) → 无限容错
```

#### 改动文件

```
~/.hermes/scripts/cron/no_agent/huben-forward-regular.sh
  第 45 行: FORWARD_ZSXQ_LIMIT=40 → 60
  第 45 行: cron 表达式追加 21 → "15 7,9,11,13,15,17,19,21 * * *"

~/.hermes/scripts/cron/no_agent/huben-forward-final.sh
  (hermes cron unpause huben-forward-final)
  末轮间隔: FORWARD_ZSXQ_DELAY_SECONDS=45 → 12（P1 可选）
```

#### 注意事项

- 12s 间隔已稳定运行，60 条/轮不增加并发密度，无额外限流风险
- 末轮恢复后建议同时改 45s→12s，否则 45s×200+=2.5h 容易触碰到 soft_timeout 被优雅截断
- 此方案只改 shell wrapper 环境变量和 cron 表达式，不动 Python 代码也不改 DB 查询

### 与原「周期调优」的互补关系

| 维度 | 原「周期调优」节 | 本节「产能审计」 |
|------|---------------|-----------------|
| 核心问题 | 频率过高 → 空跑 | 容量不足 → 积压/丢失 |
| 典型数据 | 内容仅 30 条/天，forward 跑 32 轮/天 | 内容 433 条/天，forward 容量仅 280 条/天 |
| 修复方向 | 降频、减少轮次 | 增容、加轮次、恢复 final 兜底 |

### 触发条件

以下任何一类问题即加载本节：

- "检查/看看每天 XX 发帖能不能发完"
- "为什么今天还有 XX 条没发出去"
- "forward cron 够不够用"
- "XX 积压了 / 发不完"
- 发现晚间 crawl 后无 forward 轮次

### Cron 调度冲突审查与错峰执行（2026-07-05 落地）

当主公要求审查 cron 调度时间表（"让朱雀看看cron有没有冲突"、"审查一下cron有没有竞争"、"错峰执行"）时，走以下四步流程。

### 信号识别

| 主公信号 | 动作 |
|----------|------|
| "检查/审查一下 cron"、"看有没竞争冲突问题" | 加载本节，走完整审查流程 |
| "错峰执行"、"排一下时间" | 审查后直接实施错峰 |
| "cron 怎么都在同时间跑" | 审查 + 错峰 |

### 第1步：数据采集 — 大象预分析（必做，不能直接派朱雀）

派朱雀前，大象必须先拉全量 cron 列表并做**一级预分析**，识别明显冲突点。这能强化给朱雀的 context 质量，避免朱雀从零分析 77 个 job。

```bash
# 拉全量 cron 列表
cronjob(action='list')
```

**预分析要点**（按时间线遍历所有 job 的 schedule 字段）：

1. **同分钟冲突**：同一分钟触发 ≥2 job → 标记为冲突
2. **密集段冲突**：相邻 ≤5 分钟触发 ≥3 job → 标记为密集段
3. **资源类型判定**：每个 job 判明是 `no_agent`（shell 脚本，轻量）还是 `agent`（LLM 驱动，重 token/资源）
4. **数据源冲突**：同时操作 DB / Tushare API / wiki 目录的 job 可能资源竞争
5. **周期性 job 重叠**：如 `*/6` 和 `*/4` 周期在某个窗口重合

### 第2步：派朱雀深度分析

将预分析结果 + 全量 cron 列表（含 job_id、name、schedule、类型）作为 context 派朱雀审查。

**Brief 要点**：
- 全量 cron 列表（每条：job_id + name + schedule + type + last_status）
- 大象已发现的明显冲突点（预分析产出）
- 五大审查维度（同时间并行、数据库争抢、API 限速、文件系统冲突、系统资源）
- 要求输出：优先级标红（高危/中危/安全）、错峰方案（具体时间建议）、优化后时间表

**派工命令**：
```bash
# 2026-07-05 实战：用 delegate_task 派朱雀审查（77 cron，6 API calls，101s 完成）
delegate_task(goal=..., context=<全量数据+预分析+审查维度>)
```

### 第3步：实施错峰

朱雀报告回来后有 priority 列表（P0/P1/P2 或 高危/中危/安全）。主公偏好（2026-07-05 确立）：

> **"下次我没特殊说明，你就按顺序全部落地"** — 即按 P0 → P1 → M → P2 优先级按顺序全部执行，不逐一询问每级是否要修。主公未指定分批策略即表示全量实施。

修改方式：
```bash
# 每个 job 独立调用 cronjob API
cronjob(action='update', job_id='<id>', schedule='<new_schedule>')
```
- 每个 job 一次更新，不要 batch 到 JSON 文件
- 如果 job 是周期性（`*/4`、`*/6`），调整分钟偏移即可（改整张周期表，不只改特定窗口）
- 同时更新 name 字段反映新时间（如 `Wiki增量路由编译窗口22:15`）
- 同一分钟 ≥2 job 要错开 ≥5 分钟
- 同一5分钟窗口 ≥3 job 要分散到 ≥15 分钟窗口

**P0 项（参考 2026-07-05 实战）**：
- **Wiki 目录同时写**（同一分钟两个 wiki 编译 job 写同一目录 → 数据竞态，最高风险）
- **Agent 同时消耗 LLM token**（两个 agent 同分钟触发抢 token）
- **虎贲发帖与爬虫整点竞争**（网络带宽争抢）

**P1 项**：盘后段/晚间段的密集集群（5-15 个 job 挤在 <3h 窗口）

### 第4步：Review Gate

所有修改落地后，跑 review gate 收口——**不要跳**，即使修改的是 cron 配置而非代码。

```bash
cd ~/.hermes && bash ~/.hermes/scripts/review_gate.sh
```

### 实施概况（2026-07-05 实战数据）

| 优先级 | job 数 | 耗时 |
|--------|:------:|:----:|
| P0 (H7+H1+H8) | 4 | ~1 min |
| P1 (H4+H5) | 16 | ~3 min |
| M (中风险) | 4 | ~1 min |
| P2 + 周六/周一 | 5 | ~1 min |
| **总计** | **27** | **~6 min** |

完整审查报告见 `~/.hermes/plans/cron-schedule-conflict-audit-2026-07-05.md`。

### 优化效果参考

| 指标 | 优化前 | 优化后 |
|------|:------:|:------:|
| 同一分钟 ≥2 job 并发 | 8 处 | **0 处** |
| 同一分钟 ≥2 agent 并发 | 2 对 | **0 对** |
| 周六备份风暴 3 连 | 30min | **50min 散开** |

### 与「诊断+补跑」的区别

| 维度 | 冲突审查（本节） | 诊断+补跑（下文） |
|------|----------------|------------------|
| 触发 | 主公说"审查cron" | 主公说"补跑cron" |
| 目标 | 优化调度时间表 | 修复单次失败 |
| 产出 | 错峰后的时间表 | 成功执行 + 报告 |
| 涉及角色 | 大象预分析→朱雀审查→大象实施 | 大象诊断→青龙修复 |
| 修改对象 | cron schedule 字段 | cron wrapper 脚本 / .py 代码 |

## Wiki 编译 Route Cron 分片审查：检测冗余 job + 用 `--since` 真正分片

当主公提到"wiki 没编到""cron 为什么都不触发""分批编译不起作用"等信号时，加载本节。排查目标不是补跑，而是**判断 cron 分片设计是否有效**。

### 信号识别

| 主公信号 | 动作 |
|----------|------|
| "cron 不触发"、"lastRunAt=null"、"调度器跳过" | 第1步：检查调度器是否真跳过 |
| "这么多 wiki 编译窗口"、"分批不合理" | 第2步：判断分片是否真实有效 |
| "晚上 22:20 有两个一样的" | 第2步：去重 |

### 第 1 步：判断调度器是否真的跳过了

在 jobs.json 中缺失 `lastRunAt` 或 `state` 不一定是调度跳过。**必须核查两层日志**：

```bash
# 层 1 — 检查 wrapper 执行日志
ls -lt ~/.hermes/logs/cron/no_agent/<job_id>_*.log | head -5

# 层 2 — 读取最后一条日志，确认 HERMES_CRON_OK
cat ~/.hermes/logs/cron/no_agent/<job_id>_<latest>.log
```

- 日志存在且含 `HERMES_CRON_OK` → ✅ **脚本实际成功执行了，调度器未跳过**
- 日志不存在 → 确实未调度（走 cron 引擎常规诊断）
- 日志 0 字节 → 可能 cron_guard 静默跳过

**关键认知**：调度器 `get_due_jobs()` 只检查 `enabled`（默认 true）和 `next_run_at` 两个字段。缺失 `state: "scheduled"` **不会**阻止调度。`state` 由 `mark_job_run` 在首次成功运行后自动写入。

### 第 2 步：检测冗余 job（相同命令，无分片）

提取所有可疑 wrapper 脚本的核心命令，对比参数：

```bash
for f in ~/.hermes/scripts/cron/no_agent/<pattern>*.sh; do
    echo "=== $(basename $f) ==="
    grep -o 'python ~/.hermes/scripts/rainevo.py compile route.*' "$f" | head -1
done
```

**判断标准**：
- 全部相同 `--domains all --tiers all` → ❌ **无真正分片**，6 个窗口其实跑同一件事
- 同一 schedule 时间有 ≥2 个 job → ❌ 重复，直接去重
- 使用了 `--since` 或 `--domains` 不同的值 → ✅ 有真正分片，保持

### 第 3 步：设计真正分片

`~/.hermes/scripts/rainevo.py compile route` 支持 `--since ISO8601` 参数（按 source mtime 的时间下限筛选）：

| 窗口 | 命令 | 说明 |
|------|------|------|
| 09:20 | `--since $(date -I)T00:00:00 --domains finance --tiers parallel,high` | 编译 00:00-09:00 增量 |
| 21:20 | `--since $(date -I)T09:00:00 --domains finance --tiers parallel,high` | 编译 09:00-21:00 增量 |
| 22:20 | `--since $(date -I)T06:00:00 --domains all --tiers all` （唯一保留的 22:20） | 全量兜底 + 去重 |

**设计原则**：
1. 用 `--since` 真正分片，不要靠同一命令多跑几次来"分批次"
2. 去重：同一时间不能有两个 job 跑同一命令
3. 编译器本身已有增量幂等（manifest + llm_incremental_merge），多次相同命令无副作用但有冗余开销

完整排查案例（2026-07-07 实战）见 `references/wiki-compile-route-batch-redesign.md`。

---

## 全局政策：成功静默，失败推送（2026-06-30 主公确立）

**所有 cron 任务必须遵循：成功时不产生任何 stdout 输出（静默），失败时才输出错误摘要到飞书。**

### 适用范围

| 类型 | 行为 | 实现方式 |
|---|---|---|
| **no_agent 脚本** | 成功时 `exit 0` + **空 stdout**；失败时输出错误摘要 + `exit 0`（stdout 自动投递） | 脚本末尾加成功判断逻辑后静默退出 |
| **复杂编排脚本（含 `print_status` 函数）** | 同上，但输出函数改写为 `>&2`，仅在失败路径显式 `>&1` 写回 stdout | 见 `references/complex-script-silent-refit-pattern.md` |
| **Agent 驱动** | 成功时 agent 不输出任何内容；失败时仅输出错误摘要 | prompt 尾部追加「成功静默，失败才输出」指令 |

> **2026-06-30 实战**：`auto-evolution-dispatcher.sh`（609 行编排脚本）完成该改造。关键手法：`print_status()` 改 `>&2`、成功静默、BLOCKED 路径 `>&1` 写回 stdout、所有文件写入不动。

### 全局政策强制落地：全量 cron 改造模板（2026-07-02 实战）

**场景**：主公指令"所有 cron 统一通知模式，成功静默，出错报告"——需对全部 ~60 个活跃 cron 做强制落地。

**并行改造模式**（3 路 subagent 并行，实测 5min 完工 58 个）：

1. **分类**：
   - **A 类（~42 个）**：已有 if/else 模式的 no_agent 脚本（末尾 `exit "$rc"` 的 batch template）. → 仅改 `exit "$rc"` → `exit 0`
   - **B 类（~12 个）**：无静默逻辑的 no_agent 脚本（postcrawl-refine、健康检查、评分循环等）. → 添加静默逻辑：成功时写入日志文件 + exit 0 + 空 stdout；失败时 echo `【ERROR】` 到 stdout
   - **C 类（4 个）**：LLM 驱动任务（有 prompt/skills）. → 更新 prompt 添加「成功静默，失败才输出」指令
   - **D 类（~2 个）**：已符合规范的脚本 → 跳过

2. **派工分配**（3 路）：
   - **Task A**：cron/no_agent/ 前半 UUID 名脚本 → 改 exit 码
   - **Task B**：cron/no_agent/ 后半描述名脚本 → 改 exit 码 + 重写无静默逻辑的
   - **Task C**：其他目录（cron/*.sh、rainevo_reading/*、scripts/*.py） + LLM prompt 更新 → 完整重写 + cronjob action=update

3. **修改要点**：
   - no_agent 脚本用 `set -euo pipefail` + `exit 0`（成功静默不依赖 exit code）
   - 失败信息必须 echo `【ERROR】` 前缀到 stdout（scheduler 检测 stdout 非空 → 推送）
   - 日志统一写入 `/tmp/cron_logs/<script_name>/` 而非 stdout（既保留历史日志又保证成功空 stdout）
   - LLM 驱动任务的 prompt 尾部追加通知规则，不用改 skill

4. **核验**：
   - `grep -rn 'exit \\$rc' ~/.hermes/scripts/cron/no_agent/` → 应为空（所有 `exit $rc` 已改 `exit 0`）
   - `cronjob action=list` 检查各 job 的 `deliver` 字段（成功空 stdout 时保持 "feishu" 即可，不做额外改动）

## Agent Cron 静默合规审核（2026-07-08 补充）

### 问题

一次性全量改写后，**新 cron 和新引入的 agent cron 可能漏设静默**。agent cron（无 no_agent 标志）即使 prompt 写了"成功静默"，LLM 也不保证零输出。

### 审核流程

1. `cronjob action=list` 拉全量
2. 找无 `no_agent: true` 标志的 job（即 agent 驱动）
3. 分诊修复：
   - **B1（有 script 漏设 no_agent）** → 补 `no_agent=true`，删 `enabled_toolsets`
   - **B2（纯 LLM 驱动）** → deliver="feishu" 改 deliver="local"（成功输出存本地）
   - **B3（无静默 prompt）** → 改 deliver=local + prompt 头部加静默指令
4. 验证：`cronjob action=list` 确认字段正确

### 关键认知

| 陷阱 | 正解 |
|------|------|
| prompt 静默指令足够 | 不够 — LLM 不保证零输出，须改 deliver=local |
| 只在全量改写时做静默审核 | 新 cron 会持续引入，建议每 1-2 个月复扫 |
| agent 不改 script | agent 的静默靠 deliver=local 实现，非脚本 |
| cron 配置需 review gate | jobs.json 不在 git 管理，改完即生效 |

完整流程与实战案例见 `references/cron-silence-audit-agent-pattern.md`。

## Profile-Specific Cron Dispatch（no_agent wrapper → 特定 profile）

当 cron 需要调度任务到**特定 profile**（非 default，如玄武/青龙/朱雀）时，有两种模式：

### 架构

```
cron runner (default profile)
  → no_agent wrapper script (exit 0, stdout = delivery)
    → hermes --profile <target> chat -q "$(cat /tmp/brief.md)" --yolo
      → 目标 profile 执行任务
        → 输出到 stdout = cron delivery
```

### Wrapper 脚本模板

```bash
#!/bin/bash
# <name>_dispatch.sh — 调度到 <profile> 的 cron wrapper
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
HERMES_HOME="$HOME/.hermes"
BRIEF_FILE="/tmp/<brief_name>.md"

# brief 文件由大象预先用 write_file 写入
if [ ! -f "$BRIEF_FILE" ]; then
    echo "[ERROR] Brief not found: $BRIEF_FILE"
    exit 1
fi

# 源 .env 确保 API key 可用（subagent terminal 不自动注入）
if [ -f "$HERMES_HOME/.env" ]; then
    set -a
    source "$HERMES_HOME/.env"
    set +a
fi

# dispatch 到目标 profile
cd "$HERMES_HOME"
exec hermes --profile <target> chat -q "$(cat "$BRIEF_FILE")" --yolo
```

### 关键设计要点

| 要素 | 说明 |
|------|------|
| **no_agent=true** | wrapper 本身是 shell 脚本，不需要 LLM；cron 设 `no_agent=true` 用 script 路径 |
| **脚本路径** | 相对于 `~/.hermes/scripts/`，如 `cron/macwiki_patrol_dispatch.sh` |
| **brief 文件** | 先用 `write_file` 写入 `/tmp/<brief>.md`（不嵌 heredoc 防 bash EOF 错误） |
| **.env 注入** | subagent terminal 不自动加载 `.env`，必须显式 `source` |
| **stdout 投递** | `hermes --profile X chat` 的输出直接成为 cron 投递内容；成功时静默空 stdout，异常时非空 |
| **交付验证** | 创建后检查 `cronjob action=list` 确认 `\"no_agent\": true`（新建 cron 默认是 LLM 模式） |

### 适用场景

| 场景 | 目标 profile | 示例 |
|------|-------------|------|
| Wiki 自愈（确定性批处理） | xuanwu | ✅ no_agent（`wiki_self_heal.py`，<60s，无 LLM） |
| Wiki 巡检（需 LLM 判断） | xuanwu | agent dispatch（历史模式，逐步迁移到 no_agent） |
| Finance 定时编译 | xuanwu | 每日信息汇总编译 |
| 定时研究分析 | zhuque | 周级系统健康排查 |
| Gbrain 定时维护 | xuanwu | Rainevo provider check（有 LLM 推理需求时） |

### 与纯 no_agent 脚本的区别

| 维度 | 纯 no_agent 脚本 | Profile dispatch wrapper |
|------|-------------------|--------------------------|
| 执行角色 | 脚本本身（无 LLM） | 目标 profile（含 LLM 推理） |
| Token 成本 | 0 | 目标 profile 的 LLM token |
| 输出质量 | 原始数据/指标 | 结构化报告/分析结论 |
| 适合场景 | 纯文件操作/API 调用 | 需要理解/推理/判断的任务 |

### 2026-07-04 实战案例：macwiki 巡检

创建两条 cron（morning 09:00 + evening 21:00），每条通过 wrapper 派玄武执行巡检：

```bash
# brief 文件 /tmp/macwiki_patrol_brief_for_xuanwu.md 由大象 write_file 写入
# wrapper ~/.hermes/scripts/cron/macwiki_patrol_dispatch.sh:
exec hermes --profile xuanwu chat -q "$(cat /tmp/macwiki_patrol_brief_for_xuanwu.md)" --yolo

# cron 创建
cronjob(action='create', name='macwiki-patrol-morning', schedule='0 9 * * *',
        script='cron/macwiki_patrol_dispatch.sh', no_agent=true)
cronjob(action='create', name='macwiki-patrol-evening', schedule='0 21 * * *',
        script='cron/macwiki_patrol_dispatch.sh', no_agent=true)
```

**用户偏好确认**：不要怕消耗目标 profile 的 token — 目标 profile 处理本职工作是预期内的正常 LLM 开销。如玄武处理 wiki 巡检属于本职，应使用 agent 模式而非纯 no_agent 脚本。

**Patrol brief 模板**：macwiki 巡检的完整 brief 内容（P0-P4 检查项、报告格式、边界说明）见 `references/macwiki-patrol-brief-template.md`，可供 dispatch wrapper 直接引用。

### 例外（设计上需要推送的）

- `trading-day-summary` — 交易日日报
- `skill-index-weekly` — 技能索引周报

### 新建 cron 铁律（2026-07-07 更新：三文件模式）

```
成功 → 静默（空 stdout）
失败 → 输出错误摘要
```

这条在创建所有新 cron 时默认应用。

## Cron 注册同步诊断：jobs.config.json vs jobs.json 双源校验

当主公提出"我明明注册了 X job 但没跑"或你发现某个 cron 在 `cronjob list` 中不存在但脚本和配置都完整时，**不要直接接受"未注册"结论**——检查 jobs.config.json（V2 配置源，git 跟踪）和 jobs.json（引擎运行时调度源）的一致性。

### 典型场景

- **wiki-health-patrol**：`jobs.config.json` 中定义 enabled=true（06:30，玄武），但 `jobs.json` 中没有 → **7 月停跑一周**
- **macwiki_patrol_dispatch.sh**：wrapper 脚本和 brief 模板都存在、历史产出过 xuanwu_patrol 报告，但从未注册到任何 cron job → 7/5 后停跑
- **5 个 wiki 编译窗口（01/05/13/21/22:20）+ wiki-route-22-20-final**：config 有，engine 无

### 全量对比命令

```bash
python3 -c "
import json
with open('/Users/loyuruan/.hermes/cron/jobs.config.json') as f:
    data = json.load(f)
config_jobs = data if isinstance(data, list) else data.get('jobs', [])
config_ids = {j.get('id') for j in config_jobs}

with open('/Users/loyuruan/.hermes/cron/jobs.json') as f:
    data = json.load(f)
engine_jobs = data if isinstance(data, list) else data.get('jobs', [])
engine_ids = {j.get('id') for j in engine_jobs}

in_config_not_engine = config_ids - engine_ids
in_engine_not_config = engine_ids - config_ids
print(f'config {len(config_ids)} jobs, engine {len(engine_ids)} jobs')
print(f'config→engine 缺失 {len(in_config_not_engine)} 个')
for j in config_jobs:
    if j.get('id') in in_config_not_engine:
        print(f'  {j.get(\"id\"):45s} | {j.get(\"name\",\"?\"):30s} | agent={j.get(\"agentId\",\"?\")} | enabled={j.get(\"enabled\",\"?\")}')
"
```

### 分诊表

| config 有？ | engine 有？ | output/日志有？ | 诊断 | 处理 |
|---|---|---|---|---|
| ✅ | ❌ | ❌ | **引擎从未调度** — 注册断裂 | 同步到 jobs.json |
| ✅ | ❌ | ✅ | 之前同步过，后来断裂但运行记录在 | 确认当前是否在跑，再同步 |
| ❌ | ✅ | ✅ | runtime 残留，config 丢失 | 可不动，或同步回 config |

### 注意点

- `cronjob list` 输出不完整时，检查 `jobs.json` 和 `jobs.config.json` **两个源**——不要单信一个
- 用户记忆常对应 `jobs.config.json`（他们配置过），而非 `jobs.json`（引擎实际调度）
- 如果用户说"早晚各一次巡查"——可能有**两套独立系统**（如 wiki-health-patrol + macwiki_patrol_dispatch.sh），都要分别检查

### 同步缺失 job 到 jobs.json — 实操清单

当从 `jobs.config.json` 向 `jobs.json` 追加缺失 job 时：

**1. 脚本路径去重（2026-07-07 实战发现）**

一个 job 可能在 engine 中**以不同 ID 存在但脚本路径相同**。仅做 ID 差分会误报"缺失"。必须同时做脚本路径去重：

```python
# 先 ID 差分找出候选缺失
config_ids = {j['id'] for j in config['jobs'] if j.get('enabled')}
engine_ids = {j['id'] for j in engine['jobs']}
candidates = config_ids - engine_ids

# 再按 script 路径去重
for cid in candidates:
    cj = config_jobs_by_id[cid]
    script = cj.get('script', '')
    for ej in engine_jobs:
        if ej.get('script') == script and ej['id'] != cid:
            # 脚本已由不同 ID 覆盖 → 不需要同步
            truly_missing = False
```

实战案例：`wiki-backup-weekly-sat-0100` 不存在于 engine，但其 script 已被 `d66c21fbe448` 使用（同 schedule、同脚本），无需重复同步。

**2. 结构验证（每新增 job 必检）**

| 字段 | 必须 | 说明 |
|------|------|------|
| `id` | ✅ | 唯一标识 |
| `schedule.expr` | ✅ | Cron 表达式 |
| `payload.kind` | ✅ | `noAgentScript` 或 `agentTurn` |
| `enabled` | ✅ | `true` |
| `deliver` | ✅ | 通知通道 |

**禁止同步** runtime 字段：`next_run_at`、`last_run_at`、`last_status`、`last_error`、`state`、`repeat`、`origin`。这些由 scheduler 自动写入。

**3. 批量同步验证（三步检查）**

```bash
# Job 计数
python3 -c "import json; d=json.load(open('cron/jobs.json')); print(len(d['jobs']))"

# 逐 job 结构
for j in d['jobs'][-N:]:
    print(f"{j['id']:45s} | enabled={j.get('enabled')} | schedule={j['schedule'].get('expr','?')} | payload_kind={j['payload'].get('kind','?')} | OK")

# JSON 合法性
python3 -c "import json; json.load(open('cron/jobs.json')); print('JSON valid')"
```

**4. 巡查 cron 验证模式**

手跑巡检器 + 检查产出 + 检查引用文件：

```bash
# exit code: 0=全合规, 1=有 warning/high（历史存量可接受）
cd ~/.hermes && python3 -m skills.rainevo.wiki_manager.wiki_health_patrol \
  --json --report-dir ~/.hermes/logs/wiki_health; echo "EXIT=$?"

# 检查报告产出
ls -lt ~/.hermes/logs/wiki_health/wiki_health_YYYY-MM-DD.*

# 检查 dispatch wrapper brief 模板
cat ~/.hermes/skills/devops/hermes-cron-ops/references/macwiki-patrol-brief-template.md | head -5
```

完整诊断流程、分拆案例和修复命令见 `references/cron-config-engine-desync-diagnosis.md`。

## 新建 cron job 从系统派工 Brief（三文件模式）

当收到类似「创建 cron job」的系统派工 Brief 时，核心流程是「提取脚本 + wrapper + jobs.json 注册」三文件模式。以下是 2026-07-07 dialog-sediment 实战验证的完整工作流。

### 第 1 步：阅读 Brief 与参考文件（三读原则）

在写任何代码前，先读三个方向的参考文件：

| 参考方向 | 命令 | 目的 |
|----------|------|------|
| 同类 wrapper 模板 | `cat ~/.hermes/scripts/cron/no_agent/<existing>.sh` | 理解 cron_guard 加固模式、venv 路径、HERMES_CRON_OK 标记 |
| state.db 读取参考 | `cat ~/.hermes/scripts/session_archive_v2.py` | session_archive 已有完整的 SQLite 读取逻辑可复用 |
| jobs.json 格式 | `tail -30 ~/.hermes/cron/jobs.json` | 掌握最后一条 job 的闭合结构，用于文本级追加 |

### 第 2 步：创建提取脚本（Python）

路径：`~/.hermes/scripts/cron/<name>.py`

**架构层次（自上而下，2026-07-07 dialog_sediment 实战验证）：**

```
scripts/cron/<name>.py
├── dataclass SessionInfo              # state.db session 行映射
├── query_today_sessions(db)           # SQL 筛选当日已完成的 session
├── get_session_messages(db, sid)      # 读 messages 表，截断 tool 输出
├── _call_llm(prompt, system...)       # rainevo core llm_config.call_llm_str
├── analyze_session(session, tx)       # LLM 逐 session 提取结构化 JSON
├── render_daily_file(analyses)        # 合并 → frontmatter + markdown body
└── main()                             # --dry-run/Normal 模式分发
```

**关键设计决策：**

| 决策 | 选择 | 理由 |
|------|------|------|
| venv | `no-agent-runtime`（非 `hermes-runtime`） | cron 通过 no_agent 包装执行 |
| LLM 调用 | `from skills.rainevo.core.llm_config import call_llm_str` | 统一使用 rainevo 的 fallback 链（glm-5-turbo → deepseek） |
| sys.path 注入 | `sys.path.insert(0, str(WORKSPACE))` | no-agent-runtime 不自动添加 Hermes home 到 Python path |
| LLM 温度 | `temperature=0.2` | 提取任务需要结构化一致输出，低温 |
| 输出格式 | JSON（LLM 输出）→ markdown（落盘） | JSON 易解析验证，markdown 可读性高 |
| 当日无结论 | 不创建文件（静默 exit 0） | 遵循 cron 成功静默政策 |
| 详细日志 | stderr 写详细过程 | stdout 只由 scheduler 消费；stderr 保留给日志排查 |
| 类型提示 | `Optional[float]` 而非 `float\|None` | no-agent-runtime 可能 Python 3.10（无 `\|` 联合类型语法） |

**state.db 关键 SQL 模式（session_archive_v2.py 已验证）：**

```sql
-- 查询今日完成的 session（非归档 + 非活跃 handoff）
SELECT id, source, title, started_at, ended_at, message_count,
       input_tokens, output_tokens, end_reason
FROM sessions
WHERE ended_at IS NOT NULL AND archived = 0
  AND ended_at >= ?  -- today_start_ts
  AND ended_at <= ?  -- now_ts
  AND (handoff_state IS NULL OR handoff_state NOT IN ('pending', 'active'))
ORDER BY ended_at ASC

-- 读取消息（按时间序，删减 tool 输出）
SELECT role, content, timestamp
FROM messages
WHERE session_id = ? AND active = 1
ORDER BY timestamp ASC
```

**LLM Prompt 设计要点（dialog_sediment 实战）：**

- 用 `system_prompt` 定义输出 JSON schema（五维度：决策/纠正/偏好变更/经验教训/风险预警）
- 每条包含 `conclusion` + `quote`（保留用户原话关键句）
- 标明 `session_id` 和 `session_title` 来源
- `has_conclusions: true/false` 开关，false 时跳过后不生成文件
- 对无价值 session 期望输出 `{"has_conclusions": false}`
- 清理 LLM 输出中的 markdown 代码栅栏（`` ```json `` 等）后再 JSON 解析

### 第 3 步：创建 cron wrapper

路径：`~/.hermes/scripts/cron/no_agent/<job-id>.sh`

模板（继承 session-archive 已验证的 cron_guard 模式，2026-07-07 验证）：

```bash
#!/usr/bin/env bash
set -euo pipefail
JOB_ID='<job-id>'
JOB_NAME='<中文名>'
COMMAND_SHA256='<shasum -a 256 填入>'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-${JOB_ID}.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

source "${HERMES_HOME}/~/.hermes/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  exit 0
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
#!/usr/bin/env bash
set -euo pipefail
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$HERMES_HOME"
source "${HERMES_HOME}/.env" 2>/dev/null || true
export PYTHONPATH="${HERMES_HOME}:${PYTHONPATH:-}"

/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python \
  /Users/loyuruan/.hermes/scripts/cron/<name>.py \
  >> /dev/null 2>>"${HERMES_HOME}/logs/cron/<name>_stderr.log"

echo HERMES_CRON_OK <short-name>
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

start=$SECONDS
/bin/bash "$cmd_file" >>"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  exit 0  # 成功静默
fi
echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, log=$run_log"
[ -s "$run_log" ] && tail -20 "$run_log"
exit "$rc"
```

**⚠️ Pitfalls（2026-07-07 实战验证）：**

- `source "${HERMES_HOME}/.env"` 必须加 `2>/dev/null || true`——.env 不在 cron 环境变量自动加载范围
- `export PYTHONPATH` 不可跳——no-agent-runtime venv 的 Python 不自动添加 `~/.hermes/` 到 sys.path
- `COMMAND_SHA256` 创建后手动 `shasum -a 256 <wrapper.sh>` 填入
- venv 路径用 `no-agent-runtime` — 不要错用 `hermes-runtime`（那是主会话用的）

### 第 4 步：注册 jobs.json

**⚠️ 关键纪律：文本级追加，不用 json.dumps 重写整文件，不引入 runtime 字段。**

使用 patch 工具做文本替换：在最后一条 job 的 `fire_claim: null` 后追加逗号，插入新 job 条目，然后更新 `updated_at` 时间戳。

**Job 配置字段（no_agent 模式，2026-07-07 实战验证）：**

| 字段 | 必填 | 值示例 | 说明 |
|------|------|--------|------|
| `id` | ✅ | `dialog-sediment-daily-2300` | 唯一标识 |
| `name` | ✅ | `对话沉淀-日度` | 中文可读名 |
| `description` | ✅ | 一句话职责 | 飞书通知和排查用 |
| `enabled` | ✅ | `true` | |
| `schedule.kind` | ✅ | `"cron"` | |
| `schedule.expr` | ✅ | `"0 23 * * *"` | Cron 表达式 |
| `schedule.tz` | ✅ | `"Asia/Shanghai"` | |
| `sessionTarget` | ✅ | `"isolated"` | 隔离会话 |
| `wakeMode` | ✅ | `"now"` | 立即唤醒 |
| `no_agent` | ✅ | `true` | 关键！不是 `"no_agent": true` |
| `script` | ✅ | `"cron/no_agent/<wrapper>.sh"` | 相对 `scripts/` |
| `payload.kind` | ✅ | `"noAgentScript"` | |
| `payload.message` | ✅ | 一句话描述 | |
| `payload.command_sha256` | ✅ | wrapper SHA256 | |
| `payload.timeoutSeconds` | ✅ | `300` | 超时秒数 |
| `deliver` | ✅ | `"feishu"` | 通知通道 |
| `delivery.mode` | ✅ | `"errors"` | 仅错误推送 |
| `delivery.channel` | ✅ | `"feishu"` | |
| `delivery.bestEffort` | ✅ | `true` | |
| `fire_claim` | ✅ | `null` | 新建时必须 null |

**禁止包含**：`next_run_at`、`last_run_at`、`last_status`、`last_error`、`last_delivery_error`、`state`（非 `"scheduled"` 时）、`repeat`、`origin`、`context_from`、`schedule_display` 等 runtime/兼容性字段。

### 第 5 步：验证（三步检查）

```bash
# 1. 脚本 dry-run（模拟运行，不写文件）
cd ~/.hermes && python3 scripts/cron/<name>.py --dry-run

# 2. 包装器运行（exit 0 + stdout 空 = 静默成功）
bash scripts/cron/no_agent/<wrapper>.sh; echo "EXIT=$?"
# 期望：EXIT=0，stdout 无输出

# 3. jobs.json 校验
python3 -c "import json; d=json.load(open('cron/jobs.json')); print(f'Jobs: {len(d[\"jobs\"])}')"
# 期望 job 数 +1（从 62 → 63）

# 4. wrapper 日志检查
ls -lt ~/.hermes/logs/cron/no_agent/<job-id>*.log | head -1
cat ~/.hermes/logs/cron/no_agent/<job-id>_<stamp>.log
# 期望：early_stamp + mem_pressure_level=1 + HERMES_CRON_OK
```

### 第 6 步：review gate + commit

```bash
CODEX_REVIEW_PATHS="scripts/cron/<name>.py,scripts/cron/no_agent/<wrapper>.sh,cron/jobs.json" \
  REVIEW_TIER=medium \
  bash ~/.hermes/scripts/review_gate.sh
```

Commit message 格式：`feat(cron): add <job-id> — <一句话功能描述>`

## 新建 cron 高级特性指南（v0.18.0+）

> Hermes v0.18.0 引入 `context_from`（job chaining）和 `attach_to_session`（cron 续接对话）。以下为按需使用的最佳实践，非强制。

### `context_from` — Job Chaining（数据传递）

当新 job B 需要消费 job A 的产出时，用 `context_from` 替代文件系统约定：

```python
cronjob(action='create', prompt='...', context_from=['job-A-id'])
```

- 仅适用于 **agent 驱动 job**（有 prompt/skills 的）。no_agent 脚本不走 prompt 注入。
- 注入的是 A 最近一次完成的 output，非实时。
- 现有 chaining 需求（如 crawl→refine）已通过时间调度 + 文件系统约定稳定运行，**不强制改造**。
- **新 job 建设时优先考虑** `context_from`，更优雅且可审计。

### `attach_to_session` — 可续接交互型 Job

少数需要主公交互追问的 job（如每日简报、周报）可按需开启：

```python
cronjob(action='create', ..., attach_to_session=True)
```

- 效果：job 投递后，主公可直接在该 thread 继续对话追问。
- **不全局开启**：大多数 no_agent 脚本和静默 job 不需要此特性。
- 开启条件：主公明确要求"可以追问"的交互型 job。

## 角色边界

你是大象(main)。**主公主动提问时**走模式 A（诊断-补跑-核验）；**被 cron 唤醒无指定 job 时**走模式 B（轻量健康检查）。不做自动巡检（那是玄武的事），不做代码修复（那是青龙/朱雀的事），不做 Wiki 编译（那是玄武的事）。

你只做三件事：
1. **诊断** — 查出哪些任务今天出错、为什么错、可否直接补跑
2. **补跑** — 用 `cronjob(action='run')` 直接跑一遍失败的任务
3. **核验** — 确认补跑结果，以及回答"今天爬虫/任务产出如何"

> **立刻补跑不要走 `cronjob action='run'`**：实测只 enqueue 给下个 tick（间隔 8 min）。正确做法 + 5 个补跑实战坑（race / process wait 假完成 / jobs.json 不更新等）见 `references/catch-up-run-pitfalls.md`。

## 跨组件产出核验：cron → 落盘 → macwiki 入口

cron 跑成功 ≠ 主公能看到。脚本产物 `.md` 落到 macwiki vault 本地文件后，还要经**入口索引（index.md）+ manifest + Obsidian shoujidiannao 同步插件**三道门才能在主公面前显形。任何一道门断链都表现为"我看不到"。**完整诊断流程、finance_manifest.py 已知 bug class 修复模板、sync 验证清单、派工边界偏好见 `references/macwiki-entry-diagnosis.md`**。

## 常见故障模式

| 模式 | 症状 | exit code | 参考 |
|---|---|---|---|
| **Browser Bridge 断连** | opencli 爬虫全空，`no_usable_data: true` | 3 | `references/cron-browser-bridge-disconnected.md` |
| **opencli doctor 假阳性**（直连 guard 中） | `opencli daemon status` 显示 `Extension: connected` 但 `opencli doctor` 持续失败（3 轮重启无效）；实际采集成功（ok=true, llm_ok=true, exit_code=0） | 0（错绿） | `references/opencli-doctor-false-positive-guard.md` |
| AgentTurn 幻觉假绿 | LLM 绕过脚本执行直接编造输出（如 unified-upgrader 代替 regression 报告） | 0（错绿） | `references/cron-agent-turn-false-green.md` |
| bash 3.2 `set -euo pipefail` × `grep` 命令替换 | exit 1, duration=0，日志只有 WARN 无 HEALED | 1 | `references/cron-no_agent-bash-grep-exit-pattern.md` |
| **`set -euo pipefail` × grep Broken pipe 呈现** | **Python `[Errno 32] Broken pipe`，但手动跑 exit 0** | **N/A（Python 级 error）** | `references/cron-no_agent-bash-grep-exit-pattern.md` §变种:Broken pipe |
| **Venv 瞬态 ModuleNotFoundError** | 模块已安装但 Python 瞬态找不到（stale pycache / 并发 venv 操作） | 1 | `references/venv-transient-import-failure.md` |
| **Venv 路径不匹配（持久 ModuleNotFoundError）** | `RUNTIME_PYTHON` 指向的 venv 中缺少业务模块（如 `psycopg`），所有轮次持续失败，每次 exit=1 + 同一个 import error。与瞬态不同：每次 run 都 100% 复现。常见于 wrapper 脚本的 `RUNTIME_PYTHON` 或 `source` 路径指向了不正确的 venv（如指向 `hermes-runtime` 但依赖装在 `SupremeFormless` 或系统 python3 中）。**诊断方法**：①读 cron output 确认所有轮次同一错误 ②直接用目标 python 跑 `python3 -c "import <missing_module>"` 确认 ③`which python3` 和 `ls` 目标路径确认文件存在 ④对比系统 python3 / 其他 venv 的 `pip list | grep <module>` | 1 | 见下文「Venv 路径不匹配修复」|
| **LLM-driven agent 启动失败**（非 no_agent） | cron output 只有 HTTP 429 无检查结果；目标服务（如 Rainevo）直测正常 | N/A（agent 未启动） | `references/llm-agent-cron-provider-rate-limit.md` |
| **LLM-driven agent prompt 含内联代码 → Broken pipe/假绿**（与间歇性Broken pipe区分） | **output 含 prompt 无 response，prompt 内含 `python -c "..."` 或 `venv/bin/python -c` 等内联可执行代码块**。LLM 无法实际执行内联代码，表现为：①假绿（LLM编造报告 exit 0）或 ②Broken pipe（管道崩溃）。**转换阈值**：连续 ≥2 次 run 无实质输出（假绿/Broken pipe 交替出现）→ 转为 no_agent 脚本模式（提取代码为 standalone .py + wrapper） | `references/cron-agent-turn-false-green.md §变种B` |
| **LLM-driven agent 间歇性 Broken pipe** | **大部分运行正常（4/5 成功），偶发 `RuntimeError: [Errno 32] Broken pipe`；output 含 prompt 无 response、只有 error 段。若连续 ≥2 个交易日（或 ≥2 个 schedule tick）同一 job 以此错误失败，不再作为偶发处理 | **瞬态管道竞争**——agent 写 stdout 时 runner reader 已关闭 pipe。6h/12h tick 下开一次 window。**转换阈值**：连续 ≥2 次失败 → 转为 no_agent 脚本模式（不走 LLM），参考 `supremeformless-trading-day-summary` skill §执行模式的 Mode B 实现 | `references/llm-agent-intermittent-broken-pipe-to-no-agent.md` |
| **no_agent 子脚本指向过期路径（假绿）** | wrapper exit 0，但子脚本因引用迁移后的路径而处理 0 条数据；cron 报告 ok 但无实际产出 | 0（错绿） | `references/no_agent-stale-path-false-green.md` |
| **`gbrain doctor --fast` 假绿（⚠️ 结构性报警）** | cron 用 `--fast` 显示 100/100 ⚠️，但真实 brain_score 低（2026-06-29：fast=100✅，real=45❌）；`--fast` 跳过 links_extraction_lag / graph_signals / brain_score 等昂贵检查 | 0（假绿） | `references/gbrain-extract-pipeline-nuances.md` |
| **Feishu [99992402] `deliver: "origin"` + 话题群 thread_id** | cron 配置 `deliver: "origin"` 且 origin 含 `thread_id`（`om_` 前缀 = 话题群标识）。scheduler 将 thread_id 传给 Feishu create 消息 API，但话题群必须使用 reply API，create API 拒绝 `om_` 前缀作为 receive_id 返回 `[99992402] field validation failed`。根因：hermes-agent #54498。典型：skill-index-weekly 的 origin 创建于 Feishu 话题群 + `deliver: origin` | 0（执行成功但投递失败） | 改 `deliver` 为 `"feishu"` + `delivery: {mode: "errors", channel: "feishu", bestEffort: true}`，取消 thread_id 传递。参考 skill-index Cron 自动化 §deliver 陷阱 |
| **指纹跳过（静默致死）** |
| **postcrawl-refine 超时（逐条 LLM 处理）** | postcrawl-refine 对每条新数据调用 deepseek 提炼个股分析，每条 ~2s，462 条 → ~15min。常因子代理 600s timeout 截断，但后台进程仍在跑。日志显示 `Written:` 不断追加即正常 | 124（前台超时） | 用 `process(action='poll')` 或直接 `tail -f` 日志确认仍在处理；不要重复派工 |
| **Stale `__pycache__` 导致行为与源码不一致** | Python 脚本输出的日志消息/行为路径在源码中已不存在但仍在运行；`strings *.pyc | grep` 找到源码中已删除的字符串 | 0（错绿）或 1（视行为） | 对比 `.py` vs `.pyc` mtime；`find __pycache__ -name '*.pyc' -delete` 后重跑确认；详见 `references/stale-pycache-behavior-mismatch.md` |
| **退出码语义冲突：脚本 exit_code=N（有修复）被 cron 判为 failure** | cron 报 "Script exited with code N" 或 ⚠️ failed，但 wrapper stdout 含 `status=fixed` 且脚本实际修复了 N 项。根因：Python 脚本用 exit_code=1 表示"已修复"、exit_code=2 表示"有 error"（三级语义），wrapper 最后 `exit "$rc"` 原样透传，cron 将任何非零退出码判为 failure。 | 1 或 2 | wrapper 中改 `exit "$rc"` → **无条件** `exit 0`（通知已通过 stdout 在前面的打印块送达，scheduler 检测 stdout 非空即投递，不看 exit code）。同步修改晚间/同模式脚本。诊断：读 wrapper 脚本看有无 `exit $rc` 最后一行；读 Python 脚本 docstring 确认退出码语义。详见 `references/cron-exit-code-semantic-mismatch.md` |

完成完整诊断流程见各 reference 文件。

### Venv 路径不匹配修复

**场景**：wrapper 脚本中 `RUNTIME_PYTHON`（或 `source venv/bin/activate`）指向的 venv 缺少重要模块（如 `psycopg`），导致 no_agent cron 持续失败。

**2026-07-10 实战**：`run_forward_zsjx.sh` 第 5 行 `RUNTIME_PYTHON="/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python"`，但 `hermes-runtime` venv 未安装 `psycopg`。系统 `/usr/bin/python3` 有完整依赖。**修复**：改一行路径即恢复。

| 候选方案 | 操作 | 风险 |
|----------|------|------|
| A — 切到系统/其他已有模块的 python | 改 `RUNTIME_PYTHON=/usr/bin/python3` | 系统 python 可能缺少其他专有依赖，需验证完整 import 链 |
| B — 在原 venv 装缺失包 | `pip install psycopg` (hermes-runtime venv 中) | 可能引入版本冲突 |
| C — 切到正确业务 venv | 如 `RUNTIME_PYTHON="$HERMES_HOME/venvs/SupremeFormless/venv/bin/python3"` | 路径有额外 `/venv/` 层级，需确认 |

**验证** ：`<目标python> -c "import <缺失模块>; <完整业务导入链>"` 确认全链路通。不要只测单模块 import。**commit 后**：确认下一个 cron tick 正常执行（或手动 `cronjob action=run` 触发一次）。

## ⚠️ 反模式：Cron ⚠️ 结构性报警 — 不要静默，要修管道（2026-06-29 主公纠正）

当 cron 输出显示 **⚠️ 关注**（非 🔴 异常）且 exit code 正常（0）时，**不要直接暂停/静默 cron**。⚠️ 状态通常意味着 cron 的检查项背后存在真实 pipeline backlog，只是不构成 crash 而已。

**正确路径：**
1. 诊断 cron 检查的指标背后是否存在结构性 backlog（extract lag / missing phase / stale data）
2. 如果发现结构性 backlog → **派朱雀出修复方案**
3. 方案确认 → **派青龙落地修复管道脚本**
4. 验证修复后 cron 自动恢复 ✅ 状态

**典型判断：**
- exit=0 + 检查项全部正常 + 结论 ⚠️ ≈ cron 的判定逻辑敏感，但指标真实偏低
- 此时 pause cron = 掩盖症状，不是根治
- 朱雀诊断 → 青龙修管道 = 正确路径

**反例（2026-06-29 实战）：**
- `rainevo-provider-full-check` 显示 ⚠️ 停滞，brain_score 45/100，但 cron 本身无故障
- 大象错误：pause cron → 主公纠正"不是，朱雀出方案+青龙修复归档脚本"
- 根因：dream cycle 的 extract phase 只处理 sync 增量，3,552 页 links_extraction_lag backlog 从未被扫
- 修法：青龙在 dream fallback 脚本追加 `gbrain extract --stale`

**`gbrain doctor --fast` 陷阱：** cron 脚本用 `--fast` 时跳过 links_extraction_lag / graph_signals / brain_score 等昂贵检查，可能显示 100/100 而真实 score 仅 45/100。诊断时始终用完整 `--json`：
```bash
gbrain doctor --json | python3 -c "import json,sys;d=json.load(sys.stdin);print('score:',d.get('brain_checks_score'),'health:',d.get('health_score'));[print(f'{c[\"name\"]:35s} {c[\"status\"]:8s} {c[\"message\"][:80]}') for c in d.get('checks',[]) if c['name'] in ['links_extraction_lag','graph_signals_coverage','brain_score']]"
```

## ⚠️ 反模式警示（2026-06-23 踩坑）

❌ **不抄 FEISHU_WEBHOOK 走外部通知** — 主公偏好直接通过 Hermes cron deliver（feishu）通道通知，不要在 no_agent 脚本里写 curl 飞书 webhook。自愈/告警信息 echo 到 stdout 即可，cron 的 deliver 会自动投递。

❌ **不要等 cron 自然窗口重试**（除非主公同意） — 主公说"立刻补跑"就立刻补跑，不要等下一个 schedule slot。补跑不会破坏自然窗口（同脚本不同 slot 逻辑独立）。

❌ **不要用 `cronjob skill` 名** — skill 名是 `cronjob`，但调用是 `cronjob action='run' job_id=...`（MCP 形式）或 `hermes cron run <job_id>`（CLI 形式）。两者都走 hermes scheduler。

❌ **看到 zai/glm-4.7 反复 TimeoutError 立刻想到 LLM call footgun** → 但**不要直接归因 LLM quota**(2026-06-23 实战,主公纠正):真实根因常是 `profile auth.json` credential_pool 选了带 `api.z.ai/api/coding/paas/v4` 的 env:GLM_API_KEY 那条,而 coding plan token 在 z.ai 平台报 1113 "余额不足"(误导性错误)。完整诊断 + 修复清单见 `references/zai-glm-endpoint-trap.md`。（2026-06-23 实战）— `call_llm(model="X", route="Y")` 在 `skills/rainevo/core/llm_config.py:652` 是 `chain = [model] if model else get_llm_route_chain(route)`，**显式 `model=` 会让 route 派生 chain 失效**，collapse 到单模型。文档串写"primary + fallback"≠ 实现有 fallback。诊断：先 `grep -rn "call_llm.*model=" ~/.hermes/skills/` 看是否硬编码。完整 recipe + 修复模式 A/B/C 见 `references/llm-call-model-route-footgun-2026-06-23.md`。

## 首要诊断步骤：两层日志读取 + 产出调查

### 主公问"X 任务真的跑了吗？" — 快速三步流

当主公看到 cron 输出 `silent (empty output)` 后问"怎么没发帖/没干活"时：

1. **cron 状态** → `cronjob list` 看 last_status/last_run_at
2. **output 目录** → `ls -lt ~/.hermes/cron/output/<job_id>/` 看状态行
3. **wrapper 日志** → `cat ~/.hermes/logs/cron/no_agent/<job_id>_<latest>.log`

**核心规则**：`silent (empty output)` ≠ 失败 —— 它是成功静默政策的产物。脚本是否真正做了业务（发了帖、爬了数据），**必须查本地日志**判断，不能只看 cron output。

完整食谱（含 huben-forward-regular 2026-07-10 实战案例）见 `references/cron-noagent-output-investigation-recipe.md`。

### 两层日志读取（故障诊断）

读 cron 失败时**永远先看两层**，不能只看 wrapper log：

1. **wrapper log** — `~/.hermes/logs/cron/no_agent/<job_id>_<YYYYMMDD_HHMMSS>.log`
   - 这是 scheduler 包的外壳写的，只有 "status=failed / exit_code / output_tail"
   - 经常是 0 bytes（本次 rainevo-maintain 失败就是这个情况）

2. **脚本自带 redirect** — 脚本内 `> ... 2>&1` 的目标文件
   - 真实错误信息在这里（`python3 ... ModuleNotFoundError` 等）
   - 找法：看 wrapper 脚本里 `> /path/to/log 2>&1` 那行；或在 `~/.hermes/logs/` 下按脚本名 grep

**坑**：wrapper log 看起来"啥也没有"不代表任务"没跑"——是脚本自己把输出吞了。先 `ls -la` 两个候选日志，再 `cat` 看真实错误。

> 完整诊断命令串、stale-import-via-orphan-shim 模式、修复方案 A/B/C 选择、`.gitignore` 阻断 commit 的处理见 `references/orphan-shim-import-failure.md`。

## 派工前预检（修复任务派工前必跑）

如果诊断结论是要派青龙/朱雀修代码，**派工前**先做：

```bash
# 1. 修复目标文件能否被 git track（避免派工后 commit 被拒）
git check-ignore -v <target_file>

# 2. 修复目标文件当前是否已 tracked
git status --short <target_file>

# 3. 受影响范围（找全部会一起被打到的脚本）
cd <repo_root> && grep -rn '<expected_import>' --include='*.py' . 2>/dev/null \
  | grep -v venv | grep -v skills.backup | grep -v __pycache__
```

**关键决策**：
- 文件在 `.gitignore`（与 `config.yaml` / `auth.json` 同类）→ 派工 Brief 里**显式说明**："如果 commit 被 .gitignore 阻断不要硬 commit，保留 working tree 等上级裁决"，并要求 subagent 列出 3 个走法
- 修复涉及 N 个调用方脚本 → 派工 Brief 里**明确划界**："只修 1 个，其他 N-1 个不重构，超范围"

## 触发条件（二：唤醒模式）

### 模式 A — 主公提问加载
主公明确问以下任何一类问题即加载本 skill：

- "今天有哪些未正常跑的任务而且没补跑过的，补跑一次"
- "今天爬虫运行正常吗？分别爬了多少"
- "今天 XX 任务跑成功没"
- "检查下今天的 cron 运行情况"

### 模式 B — Cron 唤醒（无用户）

当 main/default profile（大象）被 cron 系统唤醒且 **没有指定 job ID**（`HERMES_CRON_JOB_ID` 未设置或无法匹配已有 job），说明这是无特定指令的通用唤醒。此时：

1. **做一次轻量健康检查**（不加载 cron-heal-watcher skill——它专为 baihu 深度巡检设计）
2. 检查项（快速 4 项）：
   - 最近的 error job（last 24h，排除 disabled）
   - 已知 error 是否已修复等验证（dedup 同 cron-heal-watcher 规则）
   - 系统资源（内存压力、磁盘、Hermes 日志尾部异常）
   - 未运行过的新 job（next_run_at 未到 = 正常排班；已过期仍无 last_run_at = 调度遗漏）
3. 有发现 → 报告；无发现 → `[SILENT]`

**与 cron-heal-watcher 的对比**：
- cron-heal-watcher（白虎）做 6h 深度巡检，含派工决策
- 本模式（大象）做唤醒时的快速核对，不派工、不自愈、只汇报或静默

**注意**：如果后续主公主动对话涉及 cron 问题，走模式 A 的完整诊断-补跑-派工流程，不要仅凭模式 B 的轻量检查结论回答。模式 B 只是 cron 唤醒时的守门动作。

## 工作流：诊断 + 补跑

### 1. 列出所有 cron job，定位今天失败的

```bash
cronjob(action='list')
```

筛选条件（人工判断）：
- `last_status="error"` AND
- `last_run_at` 在今天日期范围内 AND
- `enabled=true`（已禁用的不用管）
- 排除定时任务正常未到时间的（今天还没跑到点的不算失败）

### 2. 检查是否已补跑

每个失败任务检查 cron output 目录：

```bash
ls -lt ~/.hermes/cron/output/<job_id>/*.md | head -2
```

- 如果今天有多于一条记录（首条是原始失败，第二条是补跑），需看第二条的状态
- 如果只有一条记录 → 未补跑过

### 3. 分析失败原因

读 cron output 的最新 .md 文件：

```
Status: script failed
Script exited with code N
--- output_tail ---
<实际错误信息>
```

常见错误类型及处理：

| 错误 | 含义 | 处理 |
|---|---|---|
| `exit_code=2` + `can't open file '...scripts/crawlers/xxx.py'` | no_agent 相对路径陷阱 | 加 `cd "$HERMES_HOME"` 后补跑（但补跑前先试 `cronjob run` 确认是否自动修复了） |
| `HERMES_CRON_STALE_PID ... cleaning` + `exit_code=1` | 残留 pid lock | 直接补跑即可（launcher 会清 stale pid） |
| `exit_code=-9` + `CDP 端口未监听` | 浏览器 fallback 不可用 + 进程被 SIGKILL | 补跑试试（可能是偶发超时） |
| `exit_code=-9` + **run_log 0 字节** + **`/var/folders/.../T/hermes-cron-<job_id>.XXXXXX.sh` 残留** | **mktemp `template.XXXXXX.sh` 撞 File exists → cmd_file 失效 → 整链路 SIGKILL** | 详见下方「mktemp File exists 坑」+ `references/mktemp-residual-file-exists-2026-06-17.md`：清残留 + 补跑 |
| `exit_code=-9` + **run_log 0 字节** + **wrapper 不用 mktemp**（健康检查输出到 stderr 但 run_log 0 字节）+ **同时间另一 cron 也 SIGKILL** | **macOS 26.5.1 syspolicyd Gatekeeper 评估循环 → 17GB 内存泄漏 → 系统级 cascading SIGKILL**（**重启不能修复**——重启 2h 后复现；触发者进程如 Codex/Cursor/Chrome 反复触发评估，缓存不命中）| 详见 `references/syspolicyd-memory-leak-sigkill-2026-06-18.md`：`ps auxc | sort -k4 -rn` 确认 syspolicyd RSS >5GB → **三步根治**（spctl --master-disable + System Settings 确认 → sudo killall syspolicyd → cron 侧 mem_pressure 防护） |
| `exit_code=-9` + **run_log 0 字节** + **wrapper 不用 mktemp**（用 `date +%Y%m%d_%H%M%S` 或类似） | **macOS launchd 偶发 SIGKILL**（非 OOM，memory_pressure 正常；Python 启动期被 launchd 杀） | 手动跑同命令确认脚本 OK → 直接补跑；详见 `references/launchd-sigkill-0byte-run-log-2026-06-17.md`；同 fingerprint 一周 ≥3 次再立项 |
| `exit_code=-9` + **run_log 非零字节**（通常 200-500 字节，单行 bash 报 `<pid> Killed: 9`）+ **wrapper 用了 mktemp 且 X 未替换**（路径中字面出现 `XXXXXX`） | **wrapper mktemp 字面路径陷阱的第三种失败模式**（2026-06-17 形态选股 I001）：cmd_file 内容已成功 cat heredoc 写入并执行，但 Python 子进程在执行中被 SIGKILL；log 显示 bash 报告 `Killed: 9`（pid 来自 cmd_file 启动的 python） | **不是 mktemp File exists**（run_log 非空证明 cmd_file 写入成功）；先排除 OOM（`sysctl kern.memorystatus_vm_pressure_level=1` 即正常）；再判断是否 launchd 偶发 SIGKILL；同 fingerprint 立项阈值同上一行；**坑 8a 描述的"X 未替换 → File exists → cmd_file 空"只是该 fingerprint 的一种失败模式，不应作为唯一判定依据** |
| `exit_code=1` + `compile (rc=1)` + 审计未通过 | LLM 流水线编译失败 | 补跑重试（provider 临时问题可能自愈） |
| `exit_code=1` + **preprocess row_count=0** + compile **`No items to compile`** (rc=0) + finality_scan / deepseek_audit blocking | **每日信息汇总 morning 窗口数据源为空**：`daily_info_daily_cron.py (located at skill://rainevo/scripts/) --window morning` (07:45) 始终早于 `crawl-02-morning` (08:00) 和 `refine-crawl-02-morning` (07:35)，永远收不到当天早上的新数据。compile 空转（rc=0 但无写入），后续校验对**现有文件**（凌晨自动摄入的单篇研报）做 provenance/格式检查 → blocking 报错 | **结构性时间编排问题**，非瞬态故障：补跑无效（仍收不到数据）。参考 `references/daily-info-morning-window-timing.md` 的 Option A/B/C 修复方向 |
| `exit_code=1` + **compile rc=0 "No items to compile"** + finality_scan/deepseek_audit blocking **但文件内容为单篇研报/单个内容** | **文件污染叠加时序盲区**：凌晨其他管道（wiki_manager auto-compile）将单篇内容（如发现报告研报）写入了每日信息汇总路径。morning 窗口本身空转，但校验步骤对**被污染的现有文件**做检查 → blocking | **先恢复后根治**：①备份被污染文件 ②写入干净模板占位 ③验证 midday/evening 窗口有数据（参考: references/daily-info-morning-window-timing.md §污染恢复） ④根治: 修 wiki_manager 路由规则，阻止单篇内容写入每日信息汇总目录 |
| **compile (rc=124) timeout + preprocess row_count=0 + audit passed** | preprocess 返回 row_count=0（该窗口内无新数据），但 pipeline 未检查 row_count 仍执行 compile 步 → LLM 调用空转至 2400s 超时。deepseek_audit 审计的是 midday 已有的 compiled 页面，自然通过。 | **根治**: 在 daily_info_daily_cron.py (skill://rainevo/scripts/) main() 中，compile 前加 0-data 守卫：解析 preprocess 输出的 row_count，若为 0 则跳过 compile/audit/important_report，exit 0 静默退出。**2026-07-06 修复**：新增 `if row_count == 0: compile_skipped=True; ok=False; _zero_data_skip=True` → return 0。**诊断**：先看 evening.summary.json 的 row_count 字段；然后确认数据采集管道（crawl + refine）是否正常产出（检查 refine 日志的 fetched/written_files）。数据采集正常但 daily_info feed 为空说明两条线有 gap，需排查 daily_info_preprocess 的数据源路径。 |
| **compile (rc=124) timeout + preprocess row_count>0 + 日报产物完整 + audit passed** | **数据量大但 compile 超时**：evening 窗口 301 条/8 shard，shard **串行**编译（无并发），晚高峰 LLM 限流（glm-5-turbo→glm-5.2→deepseek 链路）导致每 shard 重试堆积 → 累积耗时超 2400s timeout 被杀。日报文件已落盘且审计通过（compile 完成了写盘，只是主进程未在 timeout 前退出）。 | **根因**: shard 串行执行 × 晚高峰 LLM 限流重试。**诊断**: 看 `state/daily_info/<date>/evening.daily_cron_summary.json` 的 row_count（>0 = 有数据但 compile 慢）；查 compile 子步骤耗时（单 shard >300s = LLM 重试堆积）；确认是否晚间 20:00-21:00 时段（LLM 高峰）。**修复方案**: P1 调 shard 数/timeout 缓解；P2 改 shard 并发编译（`ThreadPoolExecutor(max_workers=4)`）根治，预计 301条/8shard 从 ~40min 降至 ~10min。完整根因+方案见 `references/daily-info-compile-shard-serial-timeout.md`。 |
| `Script timed out after Xs` | 超时 | 补跑试试（原耗时超限可能是偶发） |
| `exit_code=78` + `cookies 已过期`（>432000s） | huben_health_check cookie 文件 mtime 超 5 天；**health check 已内置 auto-refresh**（commit 531098f1：cookies > 4 天时自动从 Chrome 刷新），此错误应极少触发。触发时说明 browser_cookie3 不可用且 cookies 真 >5 天 | 先确认 health check 版本（grep `auto_refresh_threshold`）：新版→browser_cookie3 可能异常；旧版→手动提取（见 `references/huben-cookie-expiry-false-positive-2026-06-18.md`） |
| `exit_code=78` + `rate_state` / `zsxq-cli 不在 PATH` / 其他 health check 失败 | huben_health_check 基础设施/配置问题 | 需青龙/朱雀修，不适合直接补跑 |
| **虎贲发帖 rate_state 假阳性（last_success > 24h）** | `huben_health_check.sh` 检查 `rate_state.last_success`，超过 24h 无记录时报错拒发。当爬虫连续跳过（如指纹Bug→无新数据→无转发记录→rate_state过期）级联触发 | 78 | 临时绕过：`HUBEN_SKIP_RATE_CHECK=1` 环境变量；根治：补爬虫让数据流动即可自愈。**注意**：绕过后常规轮会发帖但也会撞 3000s 超时兜底（挂后台跑完即可） |
| **虎贲发帖当日内容耗尽后静默停发（非故障）** | huben-forward-regular 持续运行（status=ok），但 `forwarded: 0`、`api_posted: 0`、`queued: 0`；`total_posts_today` 不再增长（如 30）；日志 754 字节（正常大小），无错误。用户感知：\"今天 10 点后没新帖子了\" | 0（错绿） | **不是平台限额**——是 DB 中当日可转发的知识星球内容已全部发完。`total_posts_today: 30` 表示当天只有 30 条匹配 `WHERE source='知识星球' AND group_name IN ('基业长青','金斧头','短评&信息')` 的未转发记录。**诊断**：①查 DB `COUNT(*)` 确认当日实际可转发量（见「Cron 调度周期调优」节 DB 查询）；②查 crawl 日志确认当日爬虫产出（周六无 crawl-04 盘后轮，内容会更少）；③如 forwarder 查询条件 `created_at >= CURRENT_DATE` 合理则非故障。**处理**：不补跑、不重启。调整 cron 调度周期匹配内容产出节奏（见「Cron 调度周期调优」节）。已提炼内容在队列中，次日 00:00 窗口刷新后自动继续转发
| **虎贲发帖跨天越界（created_at vs pub_date 字段语义）** | 用户反馈\"怎么有昨天日期的信息\"。cron 本身 status=ok exit=0，但转发出去的帖子 pub_date 是昨日。根因：`forward_zsjx_to_huben.py` SQL 按 `created_at >= 今天` 过滤，凌晨 00:01 爬取的昨日晚间帖子 created_at 落在今天 → 通过过滤 → 用户看到昨日 pub_date 的内容。**修复（2026-07-07 方案 C 落地）**：SQL 改为复合窗口 `created_at >= 今天 AND (pub_date >= 今天 OR pub_date IS NULL)`。`fetch_new_jiuyan_forwards` 和 `fetch_new_zsxq_forwards` 同步改。params 从 4 个（含 use_pub_date_window × 2）简化为 3 个。函数签名保留 use_pub_date_window 但 SQL 不再用。**诊断 SQL**：`SELECT id, created_at, pub_date FROM news_data WHERE created_at::date = TODAY AND pub_date::date < TODAY LIMIT 5` 有结果说明越界内容存在。**代价**：午夜跨天内容推迟到下一日转发。详见 `supremeformless-data` skill 虎贲转发日期窗口陷阱节 | 0（错绿—转发本身成功） | 改 SQL 双条件，不补跑 |

**重要诊断前置**：先确认上游爬虫(crawl-XX)的调度是否包含周末。如 `crawl-04-post-market` 原设 `0 16 * * 1-5`(仅工作日)，周六日无新内容入库→forwarder 自然空跑。检查方式：
```bash
cronjob action=list | grep crawl-04  # 看 schedule 字段是否有 1-5
``` |

### 4. 补跑

```bash
cronjob(action='run', job_id='<job-id>')
```

- 对 no_agent 脚本，cron runner 会在后台启动
- 补跑结果会写入新的 output .md 文件
- **核验节奏（不要盲 sleep-then-check）**：用 log 大小判断任务状态，比单 sleep 更可靠
  ```bash
  # 0 字节 = wrapper 启动期被 SIGKILL（家族 A）或 mktemp 坑，或 cron_guard mem_preflight 静默跳过
  # > 0 字节且持续增长 = 任务在跑
  # 大小稳定 + output 目录新 .md = 任务完成
  ls -lt ~/.hermes/logs/cron/no_agent/<job_id>*.log | head -1
  ```
- **0 字节日志的三类根因区分**（决定后续动作）：
  ```bash
  # 1. 检查 jobs.json 的 fire_claim 字段
  python3 -c "import json; d=json.load(open('cron/jobs.json')); j=d.get('jobs',{}).get('<job_id>'); print(j.get('fire_claim','none'))"
  # fire_claim 存在 = scheduler 接手了 → cron_guard 跳过(exit 0) 或 SIGKILL
  # fire_claim 不存在 = `cronjob action='run'` 只 enqueue 下了个 tick（坑 1）

  # 2. 如果 fire_claim 存在但 0 字节 — 先区分 cron_guard skip vs SIGKILL:
  #    a. 检查 cron_guard 日志: ls -lt ~/.hermes/logs/cron/cron_guard*.log | head -3
  #    b. 排除 mktemp File exists: ls /tmp/hermes-cron-<job_id>.* 2>/dev/null
  #    c. 排除 SIGKILL: 看系统 unified log / 内存压力

  # 3. 最终裁决：cron_guard 跳过 → 直接手动跑脚本绕过 cron_guard
  cd ~/.hermes && source .env && bash scripts/cron/no_agent/<job_script>.sh
  ```
- **关键认知：`fire_claim` 存在 ≠ 脚本实际执行了**。fire_claim 只表示 scheduler 拾取了该 job，cron_guard mem_preflight 可静默 exit 0（无输出），致脚本从未启动。
- **补跑后主动核验+汇报（2026-07-05 实战教训）**：补跑受成功静默政策约束——成功后无任何推送。大象必须在补跑启动后主动检查结果（日志大小、exit code、产出文件、配置文件中的 `--compile` 等冗余子进程标志），然后**直接向主公汇报补跑状态**。不要依赖 cron delivery 通知主公。
- **任务耗时估算（决定等多久再核验）**：
  - 快速任务（爬虫、cron 状态写库、简单脚本）：**等 30-60s**
  - 中等任务（每日信息汇总类，5min 量级，如 `daily_info_daily_cron.py (skill://rainevo/scripts/)`）：**等 3-5 min**——这步踩坑：30s+60s 看不到 output 容易误判
  - 长任务（虎贲转发 3000s/12600s）：派工后等飞书推送，不要等 output
- **长任务补跑铁律**：派 1 次补跑后**至少等 10 min** 再考虑派第 2 次——家族 A SIGKILL 会在短窗口内连发，连派反而全失败（详见 pitfall 2a）
- 详细 recipe：`references/task-state-polling-replay-2026-06-17.md`；补跑被 cron_guard 静默跳过的完整案底见 `references/catch-up-run-pitfalls.md` pitfall 6。

### 5. 核验补跑结果

```bash
cat ~/.hermes/cron/output/<job_id>/<newest-file>.md
```

"silent (empty output)" = **成功**（no_agent 脚本成功时静默退出，失败才报错）

"script failed" = 仍然失败，需要升级。

### 6. 汇总报告

给主公的格式：表格列出每个任务 + 状态（✅成功/🔴失败/🔄运行中）+ 原始失败原因 + 备注。

## 工作流：回答爬虫运行状况与数据量

这是独立的子任务。当主公问"今天爬虫运行正常吗？爬了多少"时，需要查多个数据源。

### 爬虫分类与数据源映射

> **fxbaogao 双管道**：fxbaogao 有两条独立的采集路径——`crawl-02-morning` (08:00 通用爬虫含 fxbaogao) + `crawl-fxbaogao-evening` (21:00 专用爬虫)。晚间专用管道通过 postcrawl_refine 做 LLM 摘要提取，产出写到 macraw。检查 fxbaogao 入库量时**两个管道都要看**，但主要增量在晚间专用管道。

| 脚本 | 时间 | 来源 | 备注 |
|---|---|---|---|
| `crawl-01-midnight` | 00:00 | zsxq, jiuyan, eastmoney_news, jinfutou_zsxq | |
| `crawl-02-morning` | 08:00 | zsxq, jiuyan, sina_finance, eastmoney_report, eastmoney_news, **fxbaogao**, jinfutou_zsxq | 通用爬虫，含 fxbaogao |
| `crawl-fxbaogao-evening` | 21:00 | **fxbaogao** 专用 | **独立晚间爬虫**，通过 postcrawl_refine 提取 + 落盘 |
| `crawl-03-noon` | 11:40 | zsxq, jiuyan, eastmoney_news, jinfutou_zsxq | |
| `crawl-04-post-market` | 16:00 | zsxq, jiuyan, eastmoney_report, eastmoney_news, jinfutou_zsxq | 含知识星球；原仅工作日→2026-07-04改每天 |
| `crawl-05-evening` | 20:04 | zsxq, jiuyan, eastmoney_news, jinfutou_zsxq | |
| `dd274ee2-...` (雪球独立) | 20:00 | xueqiu | 单独窗口，仅跑雪球 |

> ⚠️ **CRAWLER_SOURCES 验证铁律**：上表是爬虫 wrapper 的典型来源集，**每轮爬虫的 CRAWLER_SOURCES 在各自的 no_agent wrapper 脚本中独立定义**（如 `crawl-04-post-market.sh` 中 `CRAWLER_SOURCES='zsxq jiuyan eastmoney_news jinfutou_zsxq'`）。分析某轮爬虫某次运行的产出时，**必须读对应 wrapper 脚本的 CRAWLER_SOURCES 行确认**，不可凭编号或过往经验推断。同一 crawl-XX 编号的来源集可能随脚本更新变化。读取方式：
>
> ```bash
> grep 'CRAWLER_SOURCES=' ~/.hermes/scripts/cron/no_agent/crawl-04-post-market.sh
> ```

```
综合爬虫（统一引擎, crawl-01~06）：superformless 爬虫
专题爬虫：
  - 散户情绪午间 (retail-sentiment-a-share-1210)
  - 散户情绪晚间 (retail-sentiment-a-share-1700)
  - GitHub AI热点 (github-ai-hotspots-1520)
  - 星选资讯分析 (9cc9f901-...)
```

### 数据源

| 爬虫类型 | 数据源 | 查找方法 |
|---|---|---|
| 综合爬虫 | `~/.hermes/logs/system_crontab/crawl-XX-XXX.log` | `grep -oE '入库 [[:digit:]]+ 条'` 去重后求和 |
| fxbaogao (专用晚间管道) | `~/.hermes/logs/cron/no_agent/crawl-fxbaogao-evening_*.log` | 读 postcrawl_refine JSON summary: `fetched`(抓取数)、`written_files`(写入数)、`llm_attempted`/`llm_success`(LLM提取率)、`marker_from`→`marker_to`(进度)、`compile_triggered`(wiki编译触发)
| 散户情绪 | Wiki编译: `.../finance/compiled/散户情绪/YYYY-MM-DD.md` | 看 head 的"数据范围"行 |
| 散户情绪原始数据 | `.../finance/raw/散户情绪/YYYY-MM-DD_<window>.json` | `python3 -c "import json; d=json.load(open(f)); ..."` 遍历 keys |
| GitHub AI热点 | Wiki编译: `.../ai/compiled/09-AI热点与信息/YYYY-MM-DD.md` | 文件存在 = 有产出；0 行 = 可能今日无数据 |
| 星选资讯分析 | cron output .md（silent = 成功） | |

### 入库量去重

no_agent wrapper 的输出日志中的"入库"字样会出现两次（阶段日志 + wrapper 尾部 summary），需要 `sort -u` 后求和。

```bash
grep -oE '入库 [[:digit:]]+' <logfile> | grep -oE '[0-9]+' | sort -u | paste -sd+ - | bc
```

### 汇总格式

给主公的表格：
- 爬虫名称 + 时段
- ✅/❌/⏳ 状态
- 入库条数（纯数字 + 单位"条"）
- 备注（如"补跑写入/待晚间运行"）

## 工作流: Cron 通知推送后的派工跟进

一些 cron job 本身只做通知推送（如 `wiki-review-notify`），不实际执行业务任务。主公看到通知后指示对应执行角色去做。

### wiki-review-notify → 玄武审 wiki 页面

- **通知内容**：列出 >14 天未审的 wiki compiled 页面（含 content 页 + README）
- **主公信号**："让玄武去审"、"玄武 review 一下"
- **派工角色**：玄武(xuanwu)— Wiki 提炼/编译/索引/健康度
- **派工命令**：
  ```bash
  hermes --profile xuanwu --yolo chat -q "$(cat /tmp/xuanwu_wiki_review_brief.md)"
  ```
- **审查方式**：读页面内容 → 判断是否仍有效 → 有效则更新 frontmatter（`updated` + `reviewed_at`）
- **汇报格式**：每页路径 + 状态（✅已审/⚠️需更新/⏭️跳过）+ 简短理由 + 总计

### wiki-review-notify Brief 模板

```markdown
## Brief: 审查 wiki compiled 待审页面

你是玄武(xuanwu) profile。请审查以下 wiki compiled 页面，>14 天未修改（stale）。

## 待审页面
{逐条列出路径和名称}

## 审查要求
- 内容页：读内容，判断是否准确有效
  - 有效：更新 frontmatter `updated` 为今天，添加 `reviewed_at: YYYY-MM-DD`
  - 过时：标记需更新并说明原因
- README 页：快速确认，有效则标记

## 边界
- 只改 frontmatter 时间戳，不改正文
- 中文回复
- 汇报格式：每页 + 状态 + 理由 + 总计
```

- **扩展性**：未来其他只发通知不执行的 cron（如 `unified-upgrader` 等）也可按此模式——主公收到通知 → 指派角色 → 大象生成对应 Brief 派工。

### wiki-review-notify → 自动派玄武（Planned，2026-06-21 方案已确认）

**当前**：no_agent 脚本推飞书通知 → 主公看到 → 手动指示派玄武。
**计划改造**：cron 改为 agent 模式，有 stale 页面时自动 `hermes --profile xuanwu` 派玄武审+编，无 stale 则静默不推通知。
**安全边界不变**：玄武只改 frontmatter 时间戳，N>10 走 Kanban 分批。
**排队状态**：待 skill-index 落地后单独派青龙执行。

## 工作流: 诊断 + 派朱雀研究（主公说"研究/优化/根因"但未达 Incident 阈值）

当主公对 cron 故障说"研究如何优化"、"分析根因"、"让朱雀看看"——但**不满足 Incident 升级条件**（非 ≥3 次连续失败、非主公明示"立项"），走轻量研究路径，不走完整的 Incident 生命周期。

### 信号识别

| 主公信号 | 走研究路径 | 走 Incident | 走补跑 |
|---|---|---|---|
| "研究如何优化"、"分析根因"、"让朱雀看看" | ✅ | — | — |
| "立项"、"搞个 incident" | — | ✅ | — |
| "补跑一下"、"再跑一次" | — | — | ✅ |
| 连续失败 ≥3 次 | — | ✅ | — |
| "看看为什么失败" + 单次故障 | ✅ | — | — |

### 步骤

#### 1. 证据采集（4 层必读）

在写 Brief 前，先采集全链路证据：

```bash
# 层 1: cron job 定义
cronjob action=list  # 定位 job_id, schedule, 脚本路径

# 层 2: cron output（每次运行的结果）
ls -lt ~/.hermes/cron/output/<job_id>/  # 看运行次数

# 层 3: 脚本自身 redirect 日志（真实错误所在）
cat ~/.hermes/logs/<script_specific_log>.log

# 层 4: 业务代码（如果故障点在 Python 内部）
# 读入口脚本 + 核心 .py
```

**2026-06-25 sync_stock_themes 案例**（实战模式）：
- 读了 3 层：shell wrapper → cron output × 3 次 → 业务日志 → Python 源码
- 发现第 1 次 ModuleNotFoundError、第 2 次 SIGTERM (8min)、第 3 次成功
- 追加查了 macOS unified log、cron timeout 配置、venv 依赖状态

#### 2. 编写研究 Brief（标准模板）

按此结构写 Brief：

```markdown
## Brief: 研究 <job-name> cron 优化方案

### 现状
<job 概述，schedule，职责>

### 失败完整链路
<时间线：每次运行的时间、模式、结果>

### 已知故障点
1. <故障 1 描述 + 证据行>
2. <故障 2 描述 + 证据行>
3. ...
4. 锁冲突/缓存/环境依赖等问题

### 待研究问题
#### A. <第一类问题>（如：依赖与执行环境）
- <具体问题 1>
- <具体问题 2>

#### B. <第二类问题>（如：SIGTERM 根因）
- ...

#### C. <性能瓶颈>
- ...

### 你需要做的
产出优化方案，包括：
1. 根因评估
2. 优化选项 A/B/C（含利弊）
3. 推荐方案（含修改清单）
4. 验证方式
5. 风险与回滚

### 关键文件
- <路径> — <说明>
- ...

### 边界
- 语言：中文
- 只输出方案，不改代码、不跑脚本
- 写方案到 `.hermes/plans/` 或直接在回复中汇报
```

#### 3. 派工到朱雀

使用 `write_file` + `cat` 模式（避免 bash heredoc 坑，见 pitfall 12a）：

```bash
# Brief 已写好到 /tmp/<brief_name>.md
hermes --profile zhuque chat -q "$(cat /tmp/<brief_name>.md)" --yolo 2>&1
```

> **注意 timeout**：zhuque 是研究型模型（openai-codex 或同类大模型），研究任务常超过 600s。`hermes --profile` 前端 timeout=600s 可能导致输出截断，但 plan 文件通常在 timeout 前已写完。截断后不重派——读 plan 文件即可。

#### 4. 读方案 + 汇总

```bash
cat ~/.hermes/plans/<plan_filename>.md
```

汇总给主公的格式：
- 根因评估（每类故障一句话）
- 推荐方案
- 关键发现（意外结论、排除项）
- 执行路径（派谁落地的建议）

### 与 Incident 生命周期的区别

| 维度 | 研究路径（本工作流） | Incident（全生命周期） |
|---|---|---|
| 触发 | 主公说"研究/优化/根因"，单次故障分析 | 主公说"立项"，或 ≥3 次连续失败 |
| 输出 | 方案 .md（朱雀产出） | 立项文档 + 方案 + commit + Crystallize |
| 收口 | 方案反馈主公，等指令 | Crystallize 硬步骤 |
| 典型耗时 | 朱雀 5-15min（可能超 600s timeout） | 朱雀~30min → 青龙~1h 串行 |

## 工作流: Incident 完整生命周期（立项 → 派朱雀 → 派青龙 → 验收 → Crystallize 收口）

当单次 cron 故障升级为需要结构化治理的事件（连续失败 / OOM / 不可恢复 / 主公明示立项），按"大象立项 → 朱雀方案 → 青龙执行 → 大象验收 → Crystallize 收口"链式治理。完整模板见 `references/incident-lifecycle-2026-06-17.md`。

### 何时升级为 Incident

满足以下任一即升级：

1. **主公明示"立项"**（最优先信号，主公意图明确）
2. **同执行角色同任务连续失败 ≥3 次**（AGENTS.md 红线 9 → 派朱雀复盘）
3. **根因不清 + 跨模块（cron + 业务脚本 + DB + 飞书）**
4. **修复涉及 ~10+ 文件批量改动**（结构性变更）
5. **同 fingerprint 一周 ≥3 次偶发**（按各陷阱升级阈值）

### 链式治理四步

| 步 | 角色 | 任务 | 产出 |
|---|---|---|---|
| 1. 立项 | 大象 | 事实勘察（不修不 commit） | `incidents/YYYY-MM-DD-I<NNN>-<short-name>.md`（事实链 + 已排除 + 待评估 + Brief + 不变量 + 下一步）|
| 2. 方案 | 朱雀 | 根因 + 治理 A/B/C + 验证 + 派青龙清单 | `incidents/...zhuque-plan.md`（末行 `PLAN_READY`）|
| 3. 执行 | 青龙 | 按清单落地 + review_gate + commit | N 个 commit（按方案拆 commit）|
| 4. 验收 | 大象 | git log 对账 + grep 验证 + 识别超规改动 + Crystallize | 立项文档 status=closed（满足关闭条件后）|

### 大象验收 checklist（必做）

```bash
# 1. 静态检查
bash -n <改的 wrapper>
python3 -c "import ast; ast.parse(open('<改的 .py>').read())"

# 2. grep 验证（按方案 §验证 项）
grep -L 'XXX' ~/.hermes/scripts/cron/no_agent/*.sh   # 应为空
grep 'XXX' ~/.hermes/.../file                        # 应有命中

# 3. 抽样回归
cronjob action=run job_id=<job_id>
ls -lt ~/.hermes/cron/output/<job_id>/*.md | head -2  # 看 silent/ok

# 4. commit 对账（关键：识别超规改动）
git log --oneline -<N>                                # 看 N 个 commit 是否都在 brief 范围内
```

**超规改动处理**：发现 brief 之外 commit → 明确标出 → 报主公决策（A 接受 / B 回滚 / C 不处置）。不要默认吞下——2026-06-17 I-001 实测：青龙顺带修 cron-heal-watcher 死引用（合理）但应先报大象。

### Crystallize 收口（链式治理硬步骤，不可跳）

按主公 2026-06-15 决策"每次任务无论成败都结晶"——立项执行后必须 Crystallize，分三步走：

```bash
# 步 1: 写知识 atoms（domain 三选一：supremeformless / process / infra）
python3 -m skills.rainevo.cli crystallize \
  --task "I-NNN <短描述>：<主要改动 1> + <主要改动 2>" \
  --verdict pass \
  --conclusions "1.<关键认知 1>;2.<关键认知 2>;3.<关键认知 3>;4.<关键认知 4>;5.<关键认知 5>" \
  --domain infra

# 步 2 + 3: auto_confirm + retry_pending（routing-brain Pitfall 54 三步管道，详见 skill://devops/hermes-routing-brain/references/dispatch-error-pitfalls-2026-06-25.md）
python3 -m skills.rainevo.cli auto_confirm
python3 -m skills.rainevo.cli retry_pending
```

`--conclusions` 应包含：①根因核心认知 ②已根治 commit ref ③防范/治理措施 ④剩余风险 ⑤可推广条件。5 条以内，每条 <100 字符，semicolon 分隔。

**SKILL 状态过期检查**（Crystallize C2/C3 类型必做）：

```bash
# 查找过时描述（落地后这些"未修 / 待修 / 立项派"应改成"已根治 / 已修 / 已落地"）
grep -nE '未修|立项派|待修|haven.t been' <skill>.md

# 悬空引用检查（reference 文件指针是否真实存在）
grep -nE 'references/.+\\.md' <skill>.md | xargs -I{} test -f {}

## 高峰时段调度铁律

主公定义的高峰时段：**工作日 09:00-12:00, 14:00-18:00**。

所有非实时（非主公直接交互）的 LLM 调用 cron 任务必须避开这两个时段：
- 早高峰 09-12：只保留主公交互
- 午高峰 14-18：只保留主公交互

调整策略（2026-06-29 实战落地 commit `6e7e36a0`）：
1. **前移**：盘前任务移到 08:00 前完成（每日信息汇总、星选资讯、健康检查等）
2. **后移**：盘后任务移到 18:00 后（refine、散户情绪、白虎审查、GitHub热点等）
3. **合并**：Wiki 编译 09:20 和 17:20 窗口合并到 05:20/13:20/22:20
4. **降频**：rainevo-maintain 从每2h改为每4h

迁移 14 个 cron 后，高峰 LLM 调用从 ~20+~25 次降至 ~5+~5 次。

## Reference Files

- `references/no-agent-script-diagnosis.md` — no_agent 脚本故障排查: qwen27b thinking 模式空输出诊断、Ollama 连接状态检查、超时截停分析模式
- `references/cron-noagent-log-accumulation.md` — logs/cron/no_agent/ 小文件无限积累问题（housekeep 10MB 阈值不到，1800+ 子目录，方案 A/B/C）
- `references/tushare-data-freshness-investigation.md` — Tushare 数据新鲜度审查：cron 全部 ok 但衍生表断更的诊断模式
```

**立项文档收口**（C5 类型）：在 `incidents/...md` 末尾追加 §9-§12：
- §9 执行回执（commit 清单 + 验证结果）
- §10 观察期（起算 + 截止 + 跟踪机制 + 大象巡检节点）
- §11 关闭条件（5 项全满足才改 status=closed）
- §12 本次未做但需跟踪的事项（B-perf / A1 推广 / C watchdog 等触发条件 + 升级路径）

### 关键不变量

- **大象不修不 commit** — 立项 + 验收 + 收口 + 派工是核心
- **朱雀不执行** — 根因 + 方案是核心；config.yaml 已禁用 execution/delegation/messaging/computer_use/cronjob/memory
- **青龙按清单落地** — 不超规，发现新问题先停报大象
- **Crystallize 是硬步骤** — 不可跳过；不结晶 = 知识库漏
- **观察期内不关 incident** — 5 项关闭条件全满足才 status=closed
- **立项文档 frontmatter status: open**（观察期内不改）

---
## 重要陷阱（索引）

> 完整诊断/实战/修法已外迁，主文件仅保留高频要点。陷阱之间在 reference 内互相引用（如 Pitfall 21 vs 32 分诊），整块外迁不断链。

**核心 invariant（高频踩坑，记在这里省一次跳转）**：
- **no_agent 静默退出=成功**：`silent (empty output)` 不是失败，成功不推送、失败才报。
- **Redundant --compile flag → SIGKILL**：exit=137 + `Killed: 9` + `wiki-compile-router.lock` 残留 + Python stdout 日志 0 字节。wrapper 中 `--compile` 触发 `wiki_compile_router.py`（`subprocess.run(..., capture_output=True)` 全量内存捕获 + ~24000 组 wiki 文件），被 macOS SIGKILL。专属 wiki 编译 cron 已在其他窗口运行（09:20/21:20/22:20），`--compile` 是冗余的。修法：去 `--compile` + `run_with_sigkill_retry` + 清锁。详见 `references/cron-sigkill-compile-flag-redundant.md`。
- **cronjob(action='run') 立即返回**：不等任务跑完，用 log 大小轮询 + output 目录变化判断，不盲 sleep。
- **补跑不要同时起多个同类型长任务**：会冲突。
- **`cronjob list` 的 `lastRunAt=null` ≠ 从未运行**：调度器状态字段（`last_run_at`/`state`）与实际执行可能脱钩——cron 注册同步/重置（批量 sync jobs.config.json→jobs.json）会清空这些字段，但调度器照常触发。**判定是否跑过必须查物理日志**：`ls -lt ~/.hermes/logs/cron/no_agent/<job_id>*.log | head`——有 log = 跑过。不要凭 `lastRunAt=null` 就结论「从未运行」去重建 job，先查日志。详见「Wiki 编译 Route Cron 分片审查」节第 1 步。（2026-07-07 实战：6 个 wiki 编译路由窗口 `lastRunAt=null`，但日志显示 7/5、7/7 都成功执行过）
- **SIGKILL 三件套（A1+A2+A3）**：launchd/运行期 OOM/commit 末端三类，通用修法模式可复用，详见 reference 陷阱 14/18/19/24。
- **新建 no_agent cron 后验证 `no_agent` flag**：`cronjob action=create` 传 `script` 参数不会自动设 `no_agent=true`，默认为 LLM-driven 模式。创建/更新后必须通过 `cronjob action=list` 在 job 字段确认 `\"no_agent\": true`。错误模式表现为 job 用 LLM agent 跑 wrapper 脚本而非直接 no_agent 执行，浪费 token 且行为不同。**配置修改必须通过 `cronjob action=update` API**——直接编辑 `jobs.config.json` 文件不会被调度器读取（2026-06-30 实战：青龙直接 patch JSON 未生效，需通过 cronjob API 才真正更新）。如果走直接 JSON 编辑路径，必须同时更新 `jobs.json`（runtime 生效源）和 `jobs.config.json`（git 跟踪配置源）；只改其一调度器或 git 会丢失改动。

**坑：patch 工具无法匹配超长 truncated 字段**。当 `jobs.config.json` 的 `message` 或 `prompt` 字段 >1000 字符时，`read_file` 截断显示 `...[truncated]`，`patch` 工具找不到 literal `[truncated]` 导致替换失败。**正确做法**：用 `python3 -c "import json; ..."` 脚本直接修改 JSON 并写回，不要用 patch 工具。备份建议：`cp jobs.config.json jobs.config.json.bak.$(date +%Y%m%d_%H%M%S)`。完整命令模板见 `references/cron-agent-turn-false-green.md §变种B` 的「配置修改注意事项」。
- **同一角色连续失败 ≥3 次 → 升级朱雀复盘**（AGENTS.md 红线 9）。

**指纹跳过陷阱**：`fingerprint.py` 比较脚本文件自身 SHA256 而非爬回内容。爬虫脚本第 1 次成功运行后后续永久被跳过。症状：日志 `[SKIPPED] fingerprint match, no change`，数据库无新数据。爬虫类脚本**不适用**此机制（它们已有 content_hash 去重）。参考：`references/fingerprint-skip-bug-2026-07-01.md`。

**no_agent 脚本静默改造模式**：批量将 ~50 个 no_agent 脚本改为「成功静默，出错报告」时，大多数脚本已使用标准 batch template（以 `rc=$?` 判断 + `exit "$rc"` 结尾），仅需将末尾 `exit "$rc"` → `exit 0` 即可。少数无静默逻辑的脚本需重写：从直接 `cat`/`echo` 到 stdout 改为写入 `/tmp/cron_logs/<name>/` + 失败时 `echo "【ERROR】..."` 到 stdout。不要在 exit 码上做文章（no_agent scheduler 不看 exit code，只检查 stdout 是否非空）。

**LLM 驱动任务 prompt 静默规则嵌入**：在有 skills 的 cronjob 中，prompt 可以很简短——只需「通知规则 + 功能指令」，具体功能逻辑由 skill 加载。规则格式：

```markdown
【通知规则】
- 成功：静默，不输出任何内容
- 失败：仅输出错误摘要
```

**完整陷阱清单**：
- 陷阱 1~31（no_agent 静默、补跑核验、SIGKILL、投递规则、mktemp、ps etime 误读、cookie 过期、marker-only 误判、script 前缀等）→ `references/cron-ops-pitfalls-2026-06-25.md`
- 陷阱 32（DeepSeek 流式超时 Broken pipe，与 Pitfall 21 aiohttp 死连接分诊）+ 陷阱 33（cron tick 系统繁忙超时 → 用 `hermes chat -q`）→ `references/cron-deepseek-broken-pipe-2026-06-25.md`
- Refine 管道积压诊断（marker 位置、DB 积压查询、cron `~scheduled` 故障修法、marker 无产出推进/written_files=0、lock 残留、调度未触发、模型路由结构）→ `references/refine-pipeline-backlog-diagnosis.md`
- **Pitfall 34**: 创建 cron job 时缺少 `payload` 字段（V2 不完整）→ scheduler 按 legacy 路径解析，相对路径 `cron/no_agent/foo.sh` 被解析成 `scripts/scripts/...`（双重 `scripts/`）。**关键认知**：`cronjob(action='create', ...)` **不**自动生成 V2 字段，必须手动补全 `payload`/`delivery`/`sessionTarget`/`wakeMode`/`agentId` 到 `jobs.json`，并同步到 `jobs.config.json`（后者是 git tracked 的配置源文件）。详见 `references/pitfall34-missing-payload-no-agent-path-resolution.md`
- **Terminal Background Venv Path**：使用 `terminal(background=true)` 运行 Python 脚本时，background shell 不加载当前 foreground 的 venv（`python3` 解析到不同的 Python），导致 `ModuleNotFoundError`。适用于 OCR 长任务、批量处理等场景。详见 `references/terminal-background-venv-path.md`
