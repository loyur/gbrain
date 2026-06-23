# Brain Health Dispatch Recipes

Session-validated recipes for parallel subagent maintenance dispatch. Source: 2026-06-23 MacClaw 36k-page brain health triage (`/tmp/autopilot-cycle-diagnosis-20260623.md`, `/tmp/orphan-sample-report-v2-20260623.md`).

## When to use

- User asks "脑健康体检" / "做一次维护" / "把 health 拉到 X"
- `gbrain doctor` reports ≥3 top issues across dimensions
- Brain > 10k pages (single-pass manual walk too slow)
- Operator says "逐项全部落地" or equivalent batch approval

## Recipe: 5-dimension parallel dispatch (2026-06-23 validated)

### Phase 0: Health probe (大象 does, no dispatch)

```bash
gbrain doctor 2>&1 | head -80           # full report
gbrain doctor --json 2>/dev/null > /tmp/doctor.json   # machine-readable
gbrain get_stats                          # page/chunk/link counts
gbrain autopilot --status --json         # scheduler health
```

Pick top 4 issues. **Avoid N≥5** (主公 派工偏好). For each, decide:
- **Wiki 编译/索引/健康度** → 玄武
- **审查/排查 + L1 简单执行** → 白虎
- **跨模块/高后果** → 朱雀出方案 → 青龙执行（一般不在 brain health 体检范围内）

### Phase 1: Parallel dispatch (不同角色并行)

```python
# Wave 1 - parallel (independent)
delegate_task(tasks=[
    {"goal": "玄武跑 gbrain dream + 给脑健康对比",  "toolsets": ["terminal", "file"]},
    {"goal": "白虎 P2 排查 autopilot 为何停滞",     "toolsets": ["terminal", "file"]},
    {"goal": "白虎 P3 抽样 30 orphan (psql 验证)",  "toolsets": ["terminal", "file"]},
])
# 同时:
terminal(background=true, notify_on_complete=true,
         command="cd /Users/loyuruan && gbrain dream --source default 2>&1 | tee /tmp/dream.log")

# Wave 2 - serial (依赖)
delegate_task(goal="玄武 P1 用白虎 P3 JSON 注入 30 条 back-link")
```

### Brief 必备字段（避免 timeout / 串位）

```
【角色身份】你是 X (profile)，边界=Y。【背景】...【任务】...【边界 / 不要做】...【期望产出】...
【工具】terminal + file + jq【完成时间预算】≤ 8 分钟【回复格式】状态行 + 失败清单 + commit hash
```

**关键 Brief 元素**:
1. **精确数据点** — 36,330 pages / 9,917 orphans / 19% graph — 让 subagent 知道假设边界
2. **期望产出文件路径** — `/tmp/<task>-report-<date>.md` + `/tmp/<task>-input-<date>.json` — 便于大象读取
3. **边界清单** — "不要跑 dream / 不要全量重 link / 不要改 .md"
4. **JSON schema** — 嵌入 brief 让 subagent 知道输出格式
5. **完成时间预算** — 8 分钟硬限制，避免 600s timeout

### Phase 2: Recovery from timeout

If subagent 600s timeout:

1. **Abort long background** — `process(action="kill", session_id=...)`
2. **检查 partial output** — `cat /tmp/<task>.log | tail -30`, `ls /tmp/<task>*`
3. **重新派精简版** — 砍掉部分维度（30→15→5），禁用慢工具（mcp→cli）
4. **不硬撑** — subagent timeout 通常是任务结构错，不是网络问题

**MCP large result set timeout（最高频根因）**:
- `mcp__rainevo__find_orphans` 返回 2.3MB → 600s timeout 必中
- 修法：brief 明文写"禁止调用 mcp__rainevo__find_orphans 全量"，改用 `gbrain orphans --json | jq` + `psql`

### Phase 3: JSON contract between subagents

**生产方**（白虎 P3）：
```bash
# 1. psql 验证每个 slug
psql -h localhost -U loyu -d gbrain -t -c \
  "SELECT slug FROM pages WHERE deleted_at IS NULL AND slug='<target>';"

# 2. 写 JSON
{
  "schema_version": "2.0",
  "validated_at": "2026-06-23T01:45:29Z",
  "validator": "baihu-p35-20260623",
  "validation_rule": "Both orphan_slug and target_slug must exist with deleted_at IS NULL",
  "boundary": "ANALYSIS ONLY — xuanwu-p15-20260623 to execute; no files modified, no commit",
  "totals": {...},
  "link_injections": [{"id":1,"orphan_slug":"...","target_slug":"...",...}]
}

# 3. 在 brief 里告诉消费方 JSON 路径 + schema
```

**消费方**（玄武 P1）：
```bash
jq -c '.link_injections[]' /tmp/<input>.json | while read entry; do
  FROM=$(echo "$entry" | jq -r '.orphan_slug')
  TO=$(echo "$entry" | jq -r '.target_slug')
  gbrain link "$FROM" "$TO" --link-type "related" --link-source "<validator-name>"
done
```

## Recipe: Autonomous path (≤ target score)

```bash
# 预览 + 自动修复
gbrain doctor --remediation-plan --json              # dependency-ordered plan
gbrain doctor --remediate --yes --target-score 90 --max-usd 5

# 监控
gbrain doctor --json | jq '.health_score'
```

适用于：
- 用户说"脑健康拉到 90 分"
- 不需要精细控制每个维度
- autopilot 调度本身没坏

不适用于：
- 多维度问题（混合 N≥3 类 fix）
- autopilot 调度坏了（要先修 scheduler）
- 有 slugs 误判（需要人工验证再注入）

## Recipe: autopilot scheduler 修复

**症状**: `gbrain autopilot --status` → `{"installed":false}` + DB `minion_jobs` 长期无 `autopilot-cycle`

**根因（实测 2026-06-23）**:
- `~/Library/LaunchAgents/com.gbrain.autopilot.plist` 已删
- wrapper `~/.gbrain/autopilot-run.sh` 引用了已删的 gbrain 旧路径（如 `.openclaw/workspace/skills/rainevo/`）

**修复（L1 简单执行，2 步拆避免 600s timeout）**:

```bash
# L1 - 修复 + reinstall
cat > ~/.gbrain/autopilot-run.sh <<'EOF'
#!/bin/bash
[ -f ~/.zshenv ] && source ~/.zshenv 2>/dev/null
source ~/.zshrc 2>/dev/null || source ~/.bashrc 2>/dev/null || true
exec '/Users/loyuruan/.bun/bin/gbrain' autopilot --repo '/Users/loyuruan/.hermes/skills/rainevo/gbrain'
EOF
chmod +x ~/.gbrain/autopilot-run.sh
rm -f ~/.gbrain/autopilot.lock
gbrain autopilot --install --repo /Users/loyuruan/.hermes/skills/rainevo/gbrain
gbrain autopilot --status --json   # expect installed:true

# L1.5 - 加 cron 兜底 + commit
# 在 jobs.json 加 rainevo-gbrain-dream-fallback (5 */4 * * *) → gbrain dream --source default
# review_gate.sh + git add profiles/xuanwu/config.yaml scripts/cron/no_agent/<new>.sh
# git commit -m "fix(rainevo): restore autopilot daemon + add dream fallback cron"
```

## Recipe: reindex vs dream 选择

| 任务 | 命令 | 适用 |
|------|------|------|
| 补 CR ladder（contextual retrieval） | `gbrain reindex --markdown` | 慢（21min/1%），撞 bge-m3 512 token；不建议脑 > 10k 全跑 |
| 综合周期（embed + extract + orphans + patterns + consolidate） | `gbrain dream` | 一次性覆盖多 phase，5-30min 完成 |
| 单维度补 embed | `gbrain embed --stale --batch-size 64 --max-concurrent 2` | 大 batch 用 nohup 后台 |
| 单维度补 extract | `gbrain extract links --source db` + `gbrain extract timeline --source db` | 各自独立 |
| 单维度补 backlinks | `gbrain check-backlinks fix <dir>` | 幂等 |

**决策**:
- 要拉 brain_score 综合分 → `gbrain dream` 一次性
- 要补 CR ladder → 单跑 `gbrain reindex --markdown`（接受慢）或用 `--limit` / `--type` 分批
- 要解决具体 dimension → 单 phase 命令
- autopilot 正常 → 不派工，等 `gbrain autopilot` 自动跑

## Recipe: 30 行 orphan 抽样 + psql 验证

```sql
-- 按 type 分层，按 emotional_weight DESC, updated_at DESC 取 top
WITH ranked AS (
  SELECT p.id, p.slug, p.type, p.title,
    p.emotional_weight, p.updated_at,
    ROW_NUMBER() OVER (
      PARTITION BY p.type
      ORDER BY p.emotional_weight DESC, p.updated_at DESC
    ) AS rn
  FROM pages p
  WHERE p.deleted_at IS NULL
    AND NOT EXISTS (SELECT 1 FROM links l WHERE l.to_page_id = p.id)
)
SELECT * FROM ranked
WHERE (type='note' AND rn<=15) OR (type='concept' AND rn<=10)
   OR (type='analysis' AND rn<=3) OR (type='source' AND rn<=2);
```

**对每个抽中 page**:
```bash
# 验证存在 + 取真实 hub candidate
psql -h localhost -U loyu -d gbrain -t -c \
  "SELECT p.slug, COUNT(*) AS out_count
   FROM pages p JOIN links l ON l.from_slug = p.slug
   WHERE p.deleted_at IS NULL
   GROUP BY p.slug HAVING COUNT(*) >= 5
   ORDER BY out_count DESC LIMIT 50;"
```

**Top 5 hub candidate（实测 2026-06-23, 36k-page MacClaw）**:
1. `skills/memevo/memory/wiki/finance/compiled/index` (out=2855)
2. `skills/memevo/memory/wiki/ai/compiled/index` (out=156)
3. `skills/memevo/memory/wiki/index` (out=38)
4. `skills/rainevo/memory/wiki/finance/compiled/index` (out=13)
5. `skills/rainevo/memory/wiki/finance/index` (out=13)

## Anti-patterns (in dispatch context)

- **N≥5 subagent parallel dispatch** — 主公偏好 "派工偏好 wiki N 项 follow-up 全部逐项落地串行，小项~10-15min大项~30-60min，超30min无trace要poll，避免一次性派N≥5"
- **MCP large result set in brief without override** — subagent 会自己调 `mcp__rainevo__find_orphans` 然后 timeout
- **Slug guess in JSON without psql verify** — 0/N 注入成功率
- **Single subagent doing > 5 file ops + review_gate + commit** — 必超 600s
- **Same-role parallel dispatch** — model instance 抢占，全部 broken
- **Forgetting `notify_on_complete=true` on background terminal** — 主公不知何时结束
- **Skip review_gate after subagent returns** — working tree 堆积，governance violation
- **Push subagent to 600s timeout instead of abort+reformulate** — 白白等 10 分钟 + 浪费 tokens
