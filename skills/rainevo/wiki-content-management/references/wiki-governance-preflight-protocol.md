# Wiki 编译管线治理前置协议（Pre-flight）

> 在对 wiki 编译管线做结构性变更（重构编译路由、迁移分类、替换 state 文件、合并/拆分管道）前，必须执行本协议的 Phase 0 步骤。确保变更可回滚、影响可追踪、结果可对比。

## 适用场景

- 重建/迁移 compiled state 数据
- 重构 `_resolve_category` 路由逻辑
- 替换或新增 `source_category_map` 映射
- 批量重编译（V3 模板切换、domain 级重路由）
- 迁移 macraw 目录结构
- 任何可能影响 compile 增量检测或分类产出的变更

## Phase 0 三件套

### 1. 冻结管线（Freeze）

暂停所有 wiki-compile cron 任务，防止编译进程与手动变更冲突。

**已知 wiki-compile cron 任务（8 个，2026-07-09 确认）：**

| ID | 名称 | 说明 |
|---|---|---|
| `9a016110-cf1b-43c9-acd4-00afaff68588` | Wiki 增量路由编译窗口 21:20 | 增量编译，tiers 分类 |
| `wiki-route-22-20-final` | Wiki 编译-全等级路由 窗口 22:20 | 全量编译，--tiers all |
| `4b40b2df3c12` | Wiki 编译窗口 09:20 | 早间编译窗口 |
| `b401d9e448e6` | macwiki 自愈-早间 (09:00 full) | 全量自愈 |
| `c1d21faa467a` | macwiki 自愈-晚间 (21:05 incremental) | 增量自愈 |
| `wiki-daily-info-essay-retention-cleanup-saturday` | 每日信息汇总 15 天归档（周六） | 归档清理 |
| `9d76dc1a74b2` | wiki-review-notify | 提审通知 |
| `d66c21fbe448` | wiki-backup-weekly | 每周备份 |

**操作：**

```bash
# 逐个暂停（hermes cron pause 接受 id 或 name）
for id in \
  9a016110-cf1b-43c9-acd4-00afaff68588 \
  wiki-route-22-20-final \
  b401d9e448e6 \
  c1d21faa467a \
  4b40b2df3c12 \
  wiki-daily-info-essay-retention-cleanup-saturday \
  9d76dc1a74b2 \
  d66c21fbe448
do
  hermes cron pause "$id"
done
```

**⚠️ Pitfall：`hermes cron list` 的输出隐藏了 paused 状态。** 列表不会在 job 行显示 `[paused]`。必须读 JSON 确认：

```bash
python3 -c "
import json
with open('$HOME/.hermes/cron/jobs.json') as f:
    d = json.load(f)
for job in d.get('jobs', []):
    if 'wiki' in job.get('name','').lower() or 'macwiki' in job.get('name','').lower() or 'compile' in job.get('name','').lower():
        print(f\"{job['id']}: state={job['state']} enabled={job['enabled']} → {'✅ PAUSED' if job['state']=='paused' else '⚠️ NOT PAUSED'}\")
"
```

### 2. 备份快照（Snapshot）

备份当前 state 文件和 StateIndex，确保变更后可回滚。

**状态文件清单（2026-07-09 确认）：**

| 文件 | 存在 | 典型大小 |
|---|---|---|
| `~/.hermes/skills/rainevo/memory/.state/compiled_state_finance.json` | ✅ | ~78KB |
| `~/.hermes/skills/rainevo/memory/.state/compiled_state_ai.json` | ✅ | ~24KB |
| `~/.hermes/skills/rainevo/memory/.state/compiled_state_reading.json` | ❌ 不存在 | N/A |
| `~/.hermes/state/index_memory_content_hashes.json` | ✅ | ~140KB |

**操作：**

```bash
DATE_TAG=20260708  # 替换为执行日期 YYYYMMDD
STATE_DIR=$HOME/.hermes/skills/rainevo/memory/.state
INDEX_DIR=$HOME/.hermes/state

# compiled state 备份
for f in compiled_state_finance.json compiled_state_ai.json; do
  src="$STATE_DIR/$f"
  if [ -f "$src" ]; then
    cp "$src" "$src.bak-$DATE_TAG"
    echo "✅ $(basename $src) → $(wc -c < "$src.bak-$DATE_TAG") bytes"
  else
    echo "⚠️ $f not found — skipped"
  fi
done

# StateIndex 备份
cp "$INDEX_DIR/index_memory_content_hashes.json" "$INDEX_DIR/index_memory_content_hashes.json.bak-$DATE_TAG"
echo "✅ index_memory_content_hashes.json → $(wc -c < "$INDEX_DIR/index_memory_content_hashes.json.bak-$DATE_TAG") bytes"
```

**⚠️ Pitfall：`compiled_state_reading.json` 可能不存在。** 如果 reading 域没有 compile 管线（只有 finance 和 ai），reading state 文件可能从未被创建。不必为不存在报错，在 baseline 中记录为 `null` 即可。

### 3. 基线测量（Baseline）

收集变更前的关键指标，写入 JSON 供变更后对比。

**核心指标集：**

| 指标 | 命令 | 意义 |
|---|---|---|
| `finance_compiled_count` | `find macwiki/finance -name '*.md' ! -name 'index.md' ! -name 'log.md' \| wc -l` | 编译产出总量 |
| `finance_raw_count` | `find macraw/finance/raw -name '*.md' \| wc -l` | 原始素材总量 |
| `daily_info_count` | `find macraw/finance/daily-info -name '*.md' \| wc -l` | 每日信息 raw 量 |
| `state_finance_sources` | `python3 -c "import json; d=json.load(open(...)); print(len(d.get('sources',{})))"` | state 覆盖面 |
| `state_ai_sources` | 同上，用 ai state 文件 | |
| `state_reading_sources` | 同上（可能 null） | |
| `state_index_entries` | `python3 -c "import json; d=json.load(open(...)); print(len(d))"` | StateIndex 条目数 |
| `wild_dirs` | `ls macraw/finance/` — 不在 `{raw,daily-info}` 中的目录 | 目录治理的必要数据 |

**wild_dirs 收集技巧：**

```bash
MACRAW_FINANCE=$HOME/.hermes/skills/rainevo/memory/macraw/finance
LEGIT_DIRS="raw daily-info"

# 列出不在合法分类集中的目录
wild_dirs=$(ls "$MACRAW_FINANCE" | while read d; do
    echo "$LEGIT_DIRS" | tr ' ' '\n' | grep -qx "$d" || echo "$d"
done | paste -sd ',' -)
```

**写入 baseline JSON：**

```json
{
  "timestamp": "YYYY-MM-DDT00:00:00+08:00",
  "phase": "Phase0-governance-preflight",
  "finance_compiled_count": 3523,
  "finance_raw_count": 2469,
  "daily_info_count": 2421,
  "state_finance_sources": 183,
  "state_ai_sources": 56,
  "state_reading_sources": null,
  "state_index_entries": 818,
  "wild_dirs": ["concept-stock", "consumer-healthcare", ...],
  "cron_paused": [
    {"id": "9a016110-...", "name": "Wiki 增量路由编译窗口 21:20", "paused_at": "..."}
  ],
  "backup_files": {
    "compiled_state_finance.json.bak-20260708": {"bytes": 77795, "status": "OK"}
  }
}
```

### 验证清单

| 检查项 | 方法 |
|---|---|
| ✓ 所有 cron 已暂停 | `python3 -c "..."` 读 jobs.json 确认每个 wiki job 的 `state` 为 `"paused"` |
| ✓ .bak 文件存在且非空 | `wc -c *.bak-*` 全部 > 0 |
| ✓ baseline JSON 格式正确 | `python3 -c "import json; json.load(open('/tmp/wiki-gov-baseline-*.json'))"` |

## 恢复操作（Rollback）

当变更失败或不可接受时，从 bak 文件恢复：

```bash
DATE_TAG=20260708
STATE_DIR=$HOME/.hermes/skills/rainevo/memory/.state

for f in compiled_state_finance.json compiled_state_ai.json; do
  bak="$STATE_DIR/$f.bak-$DATE_TAG"
  orig="$STATE_DIR/$f"
  if [ -f "$bak" ]; then
    cp "$bak" "$orig"
    echo "✅ Restored $f from $bak"
  fi
done

# Resume crons
for id in \
  9a016110-cf1b-43c9-acd4-00afaff68588 \
  wiki-route-22-20-final \
  b401d9e448e6 \
  c1d21faa467a \
  4b40b2df3c12 \
  wiki-daily-info-essay-retention-cleanup-saturday \
  9d76dc1a74b2 \
  d66c21fbe448
do
  hermes cron resume "$id"
done
```

## 已知边缘情况

1. **`compiled_state_reading.json` 不存在** — reading 域当前没有独立 compile 管线。所有 reading 内容由 content-to-wiki 或其他 skill 直接写入。不必恐慌。
2. **`hermes cron list` 不显示 paused 状态** — CLI 输出只显示 `[active]`，暂停后该行被静默移除。需读 JSON 才能确认。
3. **wild_dirs 可能很多** — macraw/finance/ 下有 19 个非标准目录（2026-07-09 基线测得）。这是历史积累的正常情况，应记录在 baseline 中但不急于治理——后续 Phase 再处理。
4. **StateIndex 条目可能指向旧路径** — `index_memory_content_hashes.json` 的 818 条记录中可能引用已迁移的 `MacClaw/` 路径。确认恢复时若 compile 状态回归，这是预期行为。
