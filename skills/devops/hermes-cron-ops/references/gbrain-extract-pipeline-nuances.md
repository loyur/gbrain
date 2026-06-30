# gbrain Extract Pipeline Nuances（2026-06-29）

## Dream Cycle Extract = Sync-Incremental Only

`gbrain dream` 内部确实跑 extract phase，但 **只处理本轮 sync 的 changed slugs**。当 sync 返回 `+0/~0/-0` 时，extract 收到空数组 → 处理 0 页。

```typescript
// gbrain/src/core/cycle.ts — runPhaseExtract()
runExtractCore(engine, { mode: 'all', dir, slugs: changedSlugs })
// changedSlugs 来自 sync 结果，空时 extract 无实质操作
```

**结果：** 历史 `links_extracted_at IS NULL` 的页面永远不被 dream cycle 补偿。

## 修复：单独的 `gbrain extract --stale`

- `gbrain extract --stale` 是 v0.42.7+ 的 DB-source 增量 sweep
- 扫描所有 `links_extracted_at IS NULL` 或 `edited_since_last_extraction` 的页面
- 每页处理后写 `links_extracted_at` 水印（包括 0-link 页面，因此能消除 doctor 的 extraction lag）
- 默认 batch size 25，默认 wall-clock budget 30 分钟
- `--catch-up` 取消 30 分钟预算直到 stale=0（不推荐在 cron 里用）

## `gbrain doctor --fast` 陷阱

`--fast` 跳过以下昂贵检查：
- links_extraction_lag
- graph_signals_coverage
- contextual_retrieval_coverage
- brain_score（仅在 --json 完整模式计算）

**后果：** cron 脚本用 `--fast` 时显示 100/100，但真实 brain_score 可能远低（2026-06-29 实测：fast=100 ✅, real=45 ❌）。

**诊断命令：**
```bash
gbrain doctor --json | python3 -c "
import json,sys;d=json.load(sys.stdin)
print('health_score:', d.get('health_score'))
print('brain_checks_score:', d.get('brain_checks_score'))
for c in d.get('checks',[]):
    if c['name'] in ['links_extraction_lag','graph_signals_coverage','brain_score','contextual_retrieval_coverage']:
        print(f'{c[\"name\"]:35s} {c[\"status\"]:8s} {c[\"message\"][:80]}')
"
```

## brain_score 公式（gbrain postgres 引擎）

```
embedding coverage:    35 分  — 当前 ~99.7% ✅
link density:         25 分  — 当前 ~0% ❌（未提取）
timeline coverage:    15 分  — 当前 ~0% ❌（未提取）
no orphans:           15 分  — 当前 ~3,480/3,556 orphan ❌
no dead links:        10 分  — 当前 ~0% ❌（无链接可死）
```

link/timeline/orphan 三项几乎零分 → brain_score 45。

修复路径：`gbrain extract --stale` 先清链接提取 backlog，然后 `gbrain extract all --source db` 补充全库提取。

## 推荐 cron 修改模式

在 dream fallback 脚本中 dream 成功后追加 bounded stale sweep：
```bash
gbrain dream --source default
GBRAIN_EXTRACT_TIME_BUDGET_MS=600000 gbrain extract --stale --json
```

- 600000ms = 10 分钟预算
- 不跑 `--catch-up`（防止单次 runaway）
- 不跑 `gbrain reindex --markdown`（已知撞 bge-m3 context length）
