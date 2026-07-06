# Refine Pipeline 积压诊断（news_data → macraw）

> **更新记录**：2026-06-27 — 青龙已修复 3 个 bug（commit `e707fb5f`），以下「已知故障模式」表中标注 ✅ 的条目已根治。

> **注意**：2026-07-06 路径规范化后，refine 输出统一写入 `macraw/finance/daily-info/`，下文中的 `macraw/finance/raw/` 为历史路径，仅供参考。

## 适用场景

主公问"检查下 news_data 有没有清理入库到 macraw"、"数据管道是不是堵了"、"今天的爬虫数据提炼了吗"。

## 常见信号

| 症状 | 可能原因 |
|---|---|
| macraw 最新文件距今 >24h | refine cron 未正常运作 |
| refine cron 显示多个 `~scheduled`（从未运行） | job 配置缺失 no_agent flag / command_sha256 为空 |
| marker.json 长期未更新 | refine 脚本被锁/超时/从未跑完 |
| refine log 示 last_processed_id=0（重置） | marker.json 被覆盖或空，需确认 marker 读写逻辑 |
| **`written_files=0, skipped=N` + marker 仍前进** | **文件已存在（前次写入）/ LLM 全挂导致文件名碰撞 / marker 跑在数据前面。marker 空转，无实际产出。** |
| **`lock_held` + 任务本应独自运行** | **前次 refine 锁未释放（wiki compile timeout 或 crash 残留）** |
| **`last_run_at=null` 且 `enabled=true`** | **cron 调度器从未触发过此 job（非 `~scheduled`，没调过）** |

## 全链路拓扑

```
爬虫 crawl-01~05 → news_data (PostgreSQL) → postcrawl_refine.py → macraw/finance/raw/{分类} → Wiki 增量编译
```

5 个 refine cron job（no_agent 模式），各跑一次 `postcrawl_refine.py --window <name> --limit 500`。每轮处理完更新 marker.json 并触发 Wiki compile。

## 模型路由结构（postcrawl_refine.py line 305-406）

`classify_difficulty()` 根据 content_len 决定 LLM 路由：

| 难度 | 条件 | 模型 | fallback |
|---|---|---|---|
| `skip_llm` | 已有 `_preprocess.summary`（爬虫时已生成预摘要） | 不调 API，直接返回预摘要 | → easy |
| `easy` | content_len < 200 | glm-5-turbo via zai coding plan (`open.bigmodel.cn`) | → deepseek |
| `medium` | 200 ≤ content_len < 1000 | glm-5-turbo via zai coding plan (`open.bigmodel.cn`) | → deepseek |
| `hard` | content_len ≥ 1000 | deepseek-v4-flash | → 返回 None |

**关键行为**：
- `call_llm_summary()` 返回 None → `write_macraw_file()` 仍写入文件，摘要为 `"(无摘要)"`
- 写入的文件如果已存在 → 跳过（`result["skipped"]++`），但 **marker 仍前进**
- Wiki compile 是独立子进程（600s timeout），不影响 macraw 文件写入

## 诊断步骤

### 1. DB 积压概况

```python
import psycopg
url = 'postgresql://loyuruan@127.0.0.1:5432/supremeformless'

with psycopg.connect(url) as conn:
    cur = conn.cursor()
    cur.execute('SELECT COUNT(*) FROM news_data')
    total = cur.fetchone()[0]
    cur.execute('SELECT MAX(id) FROM news_data')
    max_id = cur.fetchone()[0]
    print(f'总记录: {total}, 最大ID: {max_id}')
```

### 2. Marker 位置

```bash
cat ~/.hermes/state/refine/marker.json
# {"last_processed_id": N, "last_processed_at": "ISO8601"}
```

Marker bak 备份在同一目录：`marker.json.bak`。

### 3. Macraw 最新落地文件

```bash
ls -lt ~/.hermes/skills/rainevo/memory/macraw/finance/raw/**/*.md | head -5
```

重点关注子目录：宏观分析、知识星球、韭研公社、金斧头、雪球、散户情绪、其他新闻。

### 4. Refine cron 状态

```bash
cronjob action=list | grep refine-crawl
```

| 字段 | 正常 | 异常 |
|---|---|---|
| `lastRunAt` | 有日期 | `-`（从未运行）或 `null` |
| `lastStatus` | `ok` | `~scheduled`（从未运行）或 `error` |

**已知坑**：
- `~scheduled` 且 `command_sha256: ""` — job 未正确被 scheduler 识别为 no_agent 模式。创建时未传 `no_agent=true` 导致。
- `last_run_at=null` 且 `enabled=true` — 调度器从未尝试触发此 job。不同于 `~scheduled`（已调度但无法运行），这表示 cron job 在调度层被跳过。检查 jobs.json 中 job 的完整配置（是否缺少 payload/V2 字段等）。

### 5. Refine 运行日志

```bash
ls -lt ~/.hermes/logs/cron/no_agent/postcrawl-refine-*.log | head -10
```

单日志内容结构：
1. 首行：`Starting refine. last_processed_id=N, window=<name>, limit=500`
2. 逐条 `Written: <filename>`（含 LLM summary + rate limit 等待）
3. 末行：`Updated marker: last_processed_id=N`
4. JSON result（written_files / skipped / compile_triggered）

**诊断重点**：对比 `written_files` vs `skipped`。`written_files=0` 且 `skipped=N` 时，所有条目被判定为重复文件（已存在于 macraw），但 marker 仍前进。这是**静默空转**信号。

### 6. 未处理记录按 source 分布

```python
cur.execute("""
    SELECT source, COUNT(*) as cnt, MIN(id) as first, MAX(id) as last
    FROM news_data WHERE id > %s
    GROUP BY source ORDER BY cnt DESC
""", (last_processed_id,))
```

2026-06-27 实测积压 22,446 条（id > 53800）分布：

| 来源 | 条数 | 占比 |
|---|---|---|
| 知识星球 | 12,766 | 56.9% |
| 韭研公社 | 4,701 | 20.9% |
| 新浪财经 | 1,937 | 8.6% |
| 东方财富研报 | 1,304 | 5.8% |
| 同花顺 | 223 | 1.0% |
| 财联社 | 208 | 0.9% |
| 慧博投研 | 100 | 0.4% |
| 其他 | ~1,200 | 5.4% |

### 7. 检测 marker 空转

当怀疑 marker 在空转（无产出但前进）时：

```bash
# 方法 A：对比 macraw 目录时间 vs marker 更新时间
ls -lt ~/.hermes/state/refine/marker.json
ls -lt ~/.hermes/skills/rainevo/memory/macraw/finance/raw/*/. | head -5

# 方法 B：检查最新 refine log 的 JSON result
ls -lt ~/.hermes/logs/cron/no_agent/postcrawl-refine-*.log | head -1

# 方法 C：统计 marker 和实际文件数的偏差
# macraw 文件数 = 已写入；marker last_processed_id = 已扫描
# 若 marker >> 文件数，则大量条目被"跳过"而非写入
```

## 积压追赶策略

| 措施 | 适合场景 |
|---|---|
| 手动跑一轮 high-limit | 积压 >5000 条时：`python3 scripts/postcrawl_refine.py --window manual-backlog --limit 30000`。注意 `2>&1 \| tail -50` 管住输出同时让 `process(action='poll')` 看不到实时进度——改查 macraw 目录文件时间或 marker.json 的 `last_processed_at` 来判断。 |
| 修 refine crons | `~scheduled` 的 job 重建：重新 `cronjob action=create` 并显式 `no_agent=true` |
| 等自然窗口 | 积压 <2000 条且 5 个 cron 正常运作时，日处理量约 2,500 条 |
| 查 wiki compile timeout | refine 最后 compile 超时（600s）不会丢失已写入 macraw 的文件，但 Wiki 未增量编译。compile 单独触发：`python3 scripts/wiki_compile_router.py --incremental` |
| **跳过 LLM 批量追赶** | 积压 >20K 且 LLM 不可用时：修改 `classify_difficulty` 将旧数据全部降为 `skip_llm`，或直接取 content 前 200 字作为摘要。大积压（22K+）全量 LLM 追赶需 12-16 小时。 |
| **补齐从未运行的 cron** | `last_run_at=null` 的 job：检查 jobs.json 中 payload/V2 字段是否完整，或重建 job。 |

### 实际吞吐基准（2026-06-26 实战）

28,244 条积压实测：

| 阶段 | 速率 | 累计 | 说明 |
|---|---|---|---|
| 前 500 条（SF call_llm 配额内） | ~29 items/min | 17 min/500条 | SB call_llm 30/min 配额饱和 |
| 后续（deepseek-v4-flash fallback） | ~4 items/min | 摊薄 | 库龄 >90 天的旧数据，LLM fallback 更慢 |
| 全部 28,244 条 | ~29 → ~4 items/min 衰减 | 预计 **12-16 小时** | 大积压不适合一次跑完，应考虑跳过 LLM summary 或分多窗口 |

**关键观察**：
- 文件是逐条渐进写入 macraw 的，不是批处理末尾一次性写入
- marker.json **只在全部条目处理完后才保存**（源码 line 543-547），运行期间 marker 不更新
- 所以运行期间查进度：`find .../macraw/finance/raw -name "*.md" -newer marker.json | wc -l`
- Wiki compile 步骤在 marker 保存后触发，超时不影响已写入的 macraw 文件

## 已知故障模式（含已修复项）

| 模式 | 原因 | 修复 | 状态 |
|---|---|---|---|
| `last_processed_id` 回退到 0 | marker 主文件损坏/空（crash 中途写、磁盘满）时 `json.load` 抛异常被吞，`marker.get(..., 0)` 静默回到 0 重新处理全量 | **脚本端已根治**：①`load_marker` 容错——主文件损坏/空时回退到 `.bak`，仍不行才安全回到 0（带 WARNING 日志，不再静默）；②`save_marker` 每次写入前先把现存主文件复制为 `marker.json.bak`，保证有上一个 checkpoint 可恢复；③`last_processed_id` 自动 int 转换 | ✅ 已根治（2026-06-27）|
| refine log 只有 1 个文件（本应 5 个/天） | 其他 4 个 cron 从未执行 | 重建 cron job + 显式 no_agent=true | ✅ 已修复（refine-01/02 已重建并正常运行） |
| Wiki compile timeout | 编译量过大或单次 600s 不够 | **脚本端已优化**：`trigger_compile` 在 600s 超时后自动降级重试一次（单域 serial + 300s 短超时），返回结果含 `retried:true` 和 `first_attempt` 记录；macraw 文件已落盘，编译失败不丢数据，仅影响 Wiki 索引新鲜度；仍失败时可手动 `python3 scripts/wiki_compile_router.py --incremental` | ✅ 已优化（2026-06-27）|
| Rate limited LLM 调用 | 30/min 限制+deepseek fallback | 影响单次提炼速度但不会丢失数据，慢但正确 | 已知限制 |
| **written_files=0, skipped=N, marker 仍然前进** | ✅ **已根治。** 问题根因：旧脚本先调 LLM 再检查文件重复，LLM 全不可用时每条都浪费 timeout 后写空摘要文件，下次 run 遇到已存在文件全部 duplicate_skipped。修复后行为：duplicate check 前置到 LLM 前；LLM 全失败且无 --fallback-summary 时跳过写入，stall marker 与未写入语义一致。 | commit `e707fb5f` | ✅ 已根治 |
| **lock_held 跨窗口阻塞** | 前一次 refine 未正常释放 `/tmp/hermes-postcrawl-refine.lock`，或 wiki compile 子进程超时（600s）后锁残留；**僵尸锁陷阱**：进程卡在同步 LLM 调用上（PID 仍 alive）但 per-N-items 心跳饿死，旧 stale 判定只查 PID liveness 导致永不回收 | 手动清理锁：`rm -f /tmp/hermes-postcrawl-refine.lock`；**脚本端已根治**（commit 待提交）：①stale 判定增加 heartbeat 维度（`LOCK_HEARTBEAT_TIMEOUT=900s`，PID live 但心跳超时也回收）；②改用后台 daemon 心跳线程（`_start_heartbeat_thread`）续约，主循环阻塞在 LLM 调用时心跳不再饿死；③lock_held 诊断输出补 `heartbeat_age_min` | ✅ 已根治（2026-06-27）|
| **cron 调度未触发（last_run_at=null）** | job 缺少 V2 字段（payload/delivery/sessionTarget/wakeMode/agentId）或配置不完整，scheduler 直接跳过 | 检查 jobs.json 完整配置；补全 V2 字段；或重建 job（`cronjob action=create ... --no-agent` 配合手动写 jobs.config.json） | ✅ 已修复（refine-01/02 重建后正常调度） |
| **all LLM provider 返回空 content** | 讯飞 `astron-code-latest` 和 DeepSeek `deepseek-v4-flash` API 返回 completion 对象但 `message.content` 为空；glm-5-turbo via zai 超时/400 | ✅ 已加熔断：连续 20 次空返回熔断该 provider；`record_success(provider)` 重置计数器，一次成功即恢复。但不解决 provider 本身不可用。 | 脚本熔断已修复，provider 本身仍不可用 |

## 已固定制改进（commit e707fb5f，2026-06-27）

| 改进 | 旧行为 | 新行为 |
|---|---|---|
| **Duplicate 检查前置** | 先调 LLM 再检查文件存在，每条重复浪费 LLM 调用 | 先算 filepath，已存在则跳过+推进 marker，不调 LLM |
| **熔断死锁修复** | `record_success(provider)` 不重置 `_provider_consecutive_empty`，某 provider 连续失败 20 次后本 run 永无恢复机会 | `record_success(provider)` 时 pop 计数器，一次成功即恢复 |
| **写文件与 marker stall 矛盾** | LLM 全失败时老版本已写空摘要文件，下次 run 因文件已存在跳过，条目永久无摘要 | LLM 全失败且无 `--fallback-summary` 时跳过写入，stall marker=未写入，下次 run 重新 LLM |
| **write_macraw_file mkdir** | 依赖外层 main 预建目录 | 函数内部 `filepath.parent.mkdir(parents=True, exist_ok=True)` |
| **Lock 增强** | O_EXCL 空文件锁，无 pid/heartbeat，stale 只比 mtime > 2h | JSON 锁含 pid/heartbeat/window，stale 判定查 pid 是否存活；lock held 输出 owner 信息 |
| **Stdout JSON** | 仅末行单行 JSON 含 `written_files` | 增加 `llm_attempted/success/empty/timeout`、`duplicate_skipped`、`marker_from/to`、`lock_status`、`llm_all_down` |
| **可执行位修复** | 脚本偶尔丢失 +x | commit `c4bc059e` 恢复可执行位 |

## 已固定制改进（僵尸锁根治，2026-06-27）

> `e707fb5f` 的 lock 增强仍留有死角：stale 判定只查 PID liveness，进程卡在同步 LLM 调用上时 PID 仍 alive，僵尸锁永不回收，卡住后续 cron 窗口（实测 refine-03 被 backlog 跑卡住的锁死挡 ~8h）。本次根治。

| 改进 | 旧行为 | 新行为 |
|---|---|---|
| **stale 判定增加 heartbeat 维度** | `_pid_alive(pid)` 为真即视为 live，永不回收 | 新增 `_heartbeat_age_seconds()` + `LOCK_HEARTBEAT_TIMEOUT=900s`：PID live 但心跳超 15min 也判为僵尸并回收 |
| **后台心跳线程** | `update_lock_heartbeat()` 只在主循环每 50 条 tick 一次，LLM 同步阻塞时饿死 | 新增 daemon 线程 `_heartbeat_loop`（`_start_heartbeat_thread` / `_stop_heartbeat_thread`），acquire 成功后启动，主循环卡在 LLM 调用时心跳仍续约；release 时停止 |
| **lock_held 诊断补 heartbeat_age** | 只报 pid/window/started/cmdline | 新增 `heartbeat_age_min`，一眼看出是否僵尸锁 |
| **`_safe_unlink_lock`** | 内联 `os.unlink`，并发回收时可能 FileNotFoundError | 抽出公共函数，tolerate race |
