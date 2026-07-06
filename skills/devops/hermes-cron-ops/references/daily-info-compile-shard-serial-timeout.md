# Daily Info Compile — Shard 串行 × 晚高峰 LLM 限流超时

> 2026-07-06 evening 窗口实战。`每日信息汇总-20:30（玄武增量-晚间）` job `97ed15dc-c3c7-4617-84ed-433c7228e8aa` compile 步骤 rc=124 timeout（2410s ≈ 40min）。与 row_count=0 的零数据超时不同，本次有 301 条数据但 shard 串行编译 + LLM 限流堆积导致超时。

## 故障特征

| 步骤 | 结果 | 说明 |
|---|---|---|
| ✅ preprocess | rc=0 | row_count=301（有数据） |
| ✅ append_raw | rc=0 | 正常 |
| ❌ compile | rc=124 | timeout（2410s 超出 ~2400s 限制），但日报文件已落盘 |
| ✅ deepseek_audit | rc=0 | 审计通过（说明 compile 产物完整） |

**关键区分点**：rc=124 但日报文件完整 + 审计通过 = compile 完成了写盘，只是主进程未在 timeout 前退出。

## 根因

### 1. Shard 串行编译（架构缺陷）

`daily_info_daily_cron.py` compile 阶段将数据按 source 分 shard，但 shard **串行**执行：

```python
# 问题代码模式（修复前）
shard_results = [_compile_one(t) for t in batch_tasks]  # 串行，无并发
```

evening 窗口 301 条 / 8 shard，每 shard 需 LLM 编译。串行下 8 个 shard 依次执行。

### 2. 晚高峰 LLM 限流重试堆积

LLM 编译链路（`llm_config.py`）：`glm-5-turbo → glm-5.2 → deepseek` 串行 fallback。

20:30 时段属晚间信息高峰，API 限流导致：
- 每 shard 的 LLM 调用触发限流 → fallback 到下一模型 → 重试
- 单 shard 耗时从正常 ~2-3min 膨胀到 ~5-8min
- 8 shard 串行 × 5-8min = 40-64min，超出 2400s（40min）timeout

### 3. Cron 密集冲突（加剧因素）

20:00-21:00 时段 cron 密集：
- `crawl-05-evening` @20:06
- `refine-crawl-05` @20:22
- `每日信息汇总-20:30` @20:28
- `评分再平衡` @20:35
- `github-ai-hotspots` @20:15
- `crawl-fxbaogao-evening` @20:45

多个任务并发争抢 CPU/内存/网络/DB 连接，加剧 LLM 调用延迟。

## 诊断流程

```bash
# 1. 确认 row_count > 0（排除零数据超时）
cat ~/.hermes/state/daily_info/<date>/evening.daily_cron_summary.json \
  | python3 -c "import json,sys;d=json.load(sys.stdin);print('row_count:', d.get('row_count','N/A'))"

# 2. 确认 compile 步骤耗时
# 在 summary.json 的 steps 数组中找 compile 的 elapsed 字段

# 3. 确认日报文件已生成且完整（即使 compile 报 timeout）
ls -la ~/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总/<date>.md
wc -l ~/.hermes/skills/rainevo/memory/macwiki/finance/每日信息汇总/<date>.md  # 行数 >50 = 内容完整

# 4. 确认审计通过（说明 compile 产物 OK）
grep -o 'audit.*pass\|审计通过' ~/.hermes/logs/cron/no_agent/<job_id>_<stamp>.log
```

**判定逻辑**：
- row_count > 0 + compile rc=124 + 日报文件完整 + audit passed → 本故障模式
- row_count = 0 + compile rc=124 → 零数据超时（见故障表另一行）

## 修复方案

### P1：参数调整（临时缓解，不改代码）

| 调整项 | 做法 | 效果 |
|---|---|---|
| shard 分片数 | 减少 shard 数（增大单 shard 容量），减少串行轮次 | 8→4 shard，轮次减半 |
| cron timeout | 提升 wrapper 或 cron job 的 timeout 上限 | 给 compile 更多时间完成 |
| 错峰 | 将 evening 窗口从 20:28 移到 21:00+（避开 20:00-21:00 密集段） | 减少 LLM 限流和资源竞争 |

### P2：Shard 并发编译（根治，改代码）

将串行 shard 编译改为 `ThreadPoolExecutor` 并发：

```python
# 修复代码模式
MAX_CONCURRENT_SHARDS = 4  # 可配置

if len(batch_tasks) <= 1:
    shard_results = [_compile_one(t) for t in batch_tasks]
else:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(MAX_CONCURRENT_SHARDS, len(batch_tasks))) as pool:
        shard_results = list(pool.map(_compile_one, batch_tasks))
```

**注意线程安全**：
- 每 shard 写独立路径（`{batch_name}.source-{source_key}.shard-{shard_no:03d}.md`），无写冲突
- `any_failed` 用 `nonlocal` 声明
- `reduce_source_batch` 在所有 shard 完成后执行（reduce 阶段不变）

**预期效果**：301 条 / 8 shard，4 并发 → 2 轮 × ~5min ≈ 10min（含 reduce），总 wall time < 15min，远低于 2400s timeout。

### 三窗口统一生效

morning / midday / evening 共用 `daily_info_daily_cron.py`，P2 改动对三窗口统一生效。当前 morning/midday 数据量较小未触发，但架构缺陷相同，P2 应统一部署。

## 影响评估

| 维度 | 影响 |
|---|---|
| 数据完整性 | ✅ 无损失——日报文件已生成且审计通过 |
| 用户体验 | ⚠️ cron 推送\"失败\"卡片（红色），但内容实际 OK |
| 其它窗口 | morning/midday 同架构缺陷但数据量小未触发 |
| 根因性质 | 架构缺陷（串行 shard），非瞬态故障 |

## 与零数据超时的区分

| 维度 | 零数据超时（row_count=0） | 本模式（row_count>0） |
|---|---|---|
| row_count | 0 | >0（如 301） |
| 数据来源 | 无新数据，compile 空转 | 有数据，shard 串行编译 |
| 根因 | pipeline 未检查 row_count | shard 串行 × LLM 限流 |
| 修复 | 0-data 守卫（已修 2026-07-06） | 并发编译（P2） |
| 日报文件 | 未生成/未更新 | 已生成且完整 |

## 派工参考

根因排查属 L3，派朱雀。朱雀研究类长任务走 `terminal(background=true)` + `hermes --profile zhuque chat -q "..."`（避免 delegate_task 的 600s timeout）。

Brief 要点：
- 完整 cron 日志路径
- wrapper 脚本路径 + 实际命令链
- 失败现象（步骤状态表）
- 要求输出：根因 + 证据链 + 修复方案（优先级排序）+ 三窗口影响评估
- 如修复简单可直接执行 + review gate commit

## 执行状态（2026-07-06）

2026-07-06 触发后大象派朱雀排查，主公授权执行 P1+P2。朱雀完成 P1 代码修改，但在输出汇报/commit 阶段被晚高峰 LLM 限流 429 打断，未走 review gate + commit。

### P1：参数调整 + 0-data 守卫 - 代码就绪，429 打断未 commit

| 改动 | 文件 | 说明 |
|---|---|---|
| timeout 1800→2400 | daily_info_daily_cron.py | 增加 compile 步骤 timeout 容错 |
| 0-data 守卫 | 同上 | preprocess row_count==0 时跳过 compile/audit，exit 0 静默 |
| dry_run 逻辑重构 | 同上 | 分支结构重构，dry_run 时优雅跳过 |
| 最终 return 修正 | 同上 | return 0 if _zero_data_skip else (0 if ok else 1) |

代码在 working tree（git status 显示已修改），因 429 限流未 commit。

### P2：Shard 并发编译 - 未执行

ThreadPoolExecutor 并发改造（修 daily_info_compile.py），朱雀在 P1 完成后被 429 限流中断，未触及此文件。

### 恢复建议

| 优先级 | 动作 | 角色 | 备注 |
|---|---|---|---|
| 1 | P1 review gate + commit | 青龙/朱雀（避开晚高峰） | 改动已就绪，仅需收口 |
| 2 | P2 并发改造 | 青龙/朱雀 | 从零开始改 daily_info_compile.py |
| 3 | 验证 | 大象 2 件套 | 补跑 evening 窗口确认 wall time 达标 |

教训：晚高峰（20:30+）派朱雀执行代码有 429 风险。执行类修复安排在 LLM 低峰期（凌晨/清晨），或研究出方案后由大象在非高峰时段派青龙执行。
