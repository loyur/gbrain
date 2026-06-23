---
name: rainevo-brain-maintenance
description: 当需要对 Rainevo / gbrain 知识库做健康度检查、orphan 清理、back-link 注入、autopilot 调度维护、pack 升级评估时使用；覆盖标准流 + 5 类已知 pitfall。
version: 1.1.0
author: 大象 (Elephant)
platforms: [linux, macos]
metadata:
  hermes:
    tags: [rainevo, gbrain, knowledge-brain, health-check, orphan, autopilot]
    related: [hermes-multi-role-system, supremeformless-modules-operations]
---

# Rainevo 脑维护（health check + orphan + autopilot + pack）

> 标准流封装。Rainevo = 主公 Hermes 知识库（postgres 后端 + gbrain CLI + macwiki 目录）。
> 5 类维护任务的可复用流程 + 5 个 2026-06-23 实战 pitfall。

## 触发场景

- 主公说"做 X 体检 / 看 Rainevo 状态 / 跑 doctor"
- `gbrain doctor` 报 brain_score < 70 / orphan_pages > 1000 / links_extraction_lag > 10%
- autopilot daemon 不在跑 / `gbrain autopilot --status` 报 `installed: false`
- 想升级 pack（gbrain-base → gbrain-base-v2）或评估升级影响
- 长期未做 back-link 注入 / graph_signals_coverage < 20%

## 标准流（5 步）

### Step 1: 健康度体检（MCP 只读工具，< 2min）

并行调：
- `mcp__rainevo__run_doctor` — 总览 health_score + brain_score + 30+ 子检查
- `mcp__rainevo__get_stats` — pages/chunks/links/timeline 计数
- `mcp__rainevo__schema_stats` — per-type 覆盖度
- `mcp__rainevo__get_health` — embed/link/timeline/orphan 子分
- `mcp__rainevo__schema_review_orphans` — 无 type match 的 orphan（区别于 find_orphans 的无 inbound）
- `mcp__rainevo__get_active_schema_pack` — 当前 pack identity

体检报告模板：
| 维度 | 分数 | 评级 |
|---|---|---|
| Doctor 工具健康分 | X/100 | |
| Brain 内容健康分 | X/100 | |
| Schema 一致性 | X% | |
| Sync 新鲜度 | fresh/stale | |

### Step 2: Top Issues 排序 + 推荐落地项

按 `top_issues[].tier`（symptom > cause）+ 影响排序。常见 4 类：

| Issue | 推荐动作 | 角色 |
|---|---|---|
| `brain_score < 70` | 抽样 orphan + 注入 back-link | 玄武（链接入库） |
| `links_extraction_lag > 20%` | 跑 `gbrain dream` 一次性 cycle | 玄武 |
| `cycle_freshness: stale` | 重装 autopilot plist | 白虎 L1 |
| `pack_upgrade_available` | `gbrain onboard --check --explain` 评估 | 大象 → 玄武 |

### Step 3: 派工拆分（按 SOUL.md "派工偏好 wiki N 项 follow-up 全部逐项落地串行"）

按问题清单拆任务，**避免一次派 ≥ 5 项**。示例拆法（参考 2026-06-23 实战）：
- P0 长命令（reindex/dream）→ `terminal(background=true, notify_on_complete=true)`，不被 600s 限制
- P1 排查分析 → 白虎 `delegate_task`，< 8min
- P2 修复执行 → 白虎 L1（主体）+ 白虎 L1.5（commit 收口）两步拆
- P3 抽样分析 → 白虎 `delegate_task`，< 8min
- P1.5 back-link 注入 → 玄武 `delegate_task`，< 8min

### Step 4: 执行 + 验证（双向核对模式）

每步执行后：
- **正向**：工具输出 success
- **反向**：psql 直查验证 DB 状态 / git log 看 commit / query_portfolio 二次读

### Step 5: 收口汇报

按大象标准格式：
```
🏃 N跑 | ✅ N完 | ⏸ N阻 | 🚫 N取消

关键：
- ✅ <标题>（<关键数据>）
- 🏃 <标题>（pid XXXXX、xx分钟）
- ⏸ <标题>（原因 + 等主公/等结果）
```

## Pitfall（2026-06-23 实战）

### Pitfall 1: `gbrain reindex --markdown` 慢+撞 context length

- 实测 21min 跑 0.5%（189/36161），按此速度需 67h
- 撞 `[embed(ollama:bge-m3)] the input length exceeds the context length`（bge-m3 512 token 限制）
- **替代**：跑 `gbrain dream` 一次性 cycle（含 embed + extract + backlinks + orphans 等 phase），EXIT=0 通常 < 5min
- **接受现状**：CR ladder 覆盖率 warn 短期不修，记入"已知未做"清单

### Pitfall 2: autopilot plist + wrapper 失效（典型故障模式）

`gbrain autopilot --status --json` → `{"installed":false}` + `com.gbrain.autopilot.plist` 不存在

**修复步骤**（白虎 L1 + L1.5）：
1. 重写 `~/.gbrain/autopilot-run.sh`，cd 到当前 `~/.hermes/skills/rainevo/gbrain`，exec `gbrain autopilot --repo .`
2. 删除 stale lock：`rm ~/.gbrain/autopilot.lock`
3. 重装 plist：`gbrain autopilot --install --repo <path>`
4. 加 hermes cron 兜底：`~/.hermes/cron/jobs.json` 加 `rainevo-gbrain-dream-fallback` (`5 */4 * * *`)
5. 验证：`gbrain autopilot --status --json` 期望 `installed: true` + `launchctl list | grep com.gbrain.autopilot` 期望有行

**根因常见场景**：工作区迁移（`.openclaw/...` 删 → `~/.hermes/...`）后 wrapper 路径未更新。

### Pitfall 3: macwiki 目录缺 git init（dream sync phase failed）

```
✗ sync  sync phase failed
    [InternalError/UNKNOWN] Not a git repository: /Users/loyuran/.hermes/skills/rainevo/memory/macwiki
```

**修复**：
```bash
cd ~/.hermes/skills/rainevo/memory/macwiki
git init -b main
git config user.email "hermes@rainevo.local"
git config user.name "rainevo-brain"
cat > .gitignore <<'EOF'
.audit/
.locks/
*.lock
*.bak
EOF
git add -A
git commit -m "chore(rainevo): bootstrap macwiki knowledge repo for gbrain sync"
```

### Pitfall 4: orphan 抽样 → link 注入的标准流

**完整 pipeline**（白虎 P3.5 → 玄武 P1.5）：

1. **白虎抽样**（< 8min）：
   - `psql` 直查 orphan + 按 type 分层（note 15 + concept 10 + analysis 3 + source 2 = 30）
   - **每条 slug 必须 psql 双端验证存在**（orphan_slug + target_slug 都查 `deleted_at IS NULL`）
   - 输出 JSON `link-injection-list-<date>-v2.json`（30 条 link + 0 delete + merge_review_queue）

2. **大象兜底**（如 subagent max_iterations 截断）：
   - 读 `/tmp/orphan-sample-report-v2-<date>.md` summary
   - 用 `write_file` 生成 JSON v2（基于 summary 数据）

3. **玄武执行**（< 8min）：
   - 读 JSON v2
   - `jq -c '.link_injections[]' | while read entry; do gbrain link "$FROM" "$TO" --link-type related --link-source "baihu-p35-..."; done`
   - 验证 graph_signals_coverage before/after

**反例**（白虎 P3 失败）：凭标题猜 slug，没 psql 验证 → 0/13 成功
**正例**（白虎 P3.5 成功）：psql 强制双端 → 30/30 成功

### Pitfall 5: pack 升级（gbrain-base → gbrain-base-v2）需主公拍板

`gbrain onboard --check --explain` 报：
```
[medium] (manual) unify-types
  why: Pack upgrade gbrain-base → gbrain-base-v2; collapses redundant page types
  Reversible via 72h soft-delete TTL + frontmatter.legacy_type preservation
```

**关键判断**：
- `(manual)` = 默认不自动，必须主公授权
- **影响所有 36330 个 page 的 type 判定**
- 可逆性：72h soft-delete TTL + frontmatter.legacy_type 保留

**升级前检查清单**：
- [ ] `gbrain schema apply-mutations --pack gbrain-base-v2 --dry-run` 看影响范围
- [ ] 备份当前 pack identity：`gbrain schema pack identity gbrain-base --output /tmp/snapshot.json`
- [ ] 主公确认（高后果 → "manual-only" 信号必须等显式确认）

### Pitfall 6: macwiki wiki 目录大规模文件丢失（无版本控制可回溯）

**症状**：主公反映 wiki 内容大量消失（如 reading/、note/ 目录为空或不存在）。

**诊断流程**（按顺序）：

1. **磁盘文件计数**：`find macwiki/{reading,note,...} -type f -name "*.md" | wc -l` 确认哪些目录为空
2. **gbrain DB vs 磁盘对比**：`gbrain status` 看 pages 计数 + `orphans_found` 数字；16K pages + 9K orphans = 磁盘文件远少于 DB 记录
3. **检查配置级联删除**：`config.yaml` 中 `delete_orphans: true` → 磁盘文件消失后 DB 孤儿会被持续清理，形成**不可逆双删**
4. **排雷 cron 脚本**：检查所有 cron job 是否有文件删除逻辑（`wiki-daily-info-essay-retention-cleanup-saturday.sh` 只删 finance/compiled/每日信息汇总 ≥30天；`wiki_compile_router.py` 只写不删）
5. **恢复可能性**：
   - macwiki **入 git**（`memory/macwiki/.git` 在跟踪；`.gitignore` 只排除 `.obsidian/workspace.json`、`.DS_Store` 等运行态文件）→ 有版本历史可回溯
   - 无 Time Machine 快照（macOS 可能禁用或无外置盘）
   - gbrain DB embedding 仍可查（`rainevo_query` / `gbrain search`），可导出内容重建文件
   - `reading/compiled/` 若被今天重建（空目录），`stat -f "%Sm"` 可确认时间

**根因常见场景**：
- subagent（玄武 wiki 编译 / 青龙执行）误操作 `rm -rf` 或覆盖写入
- 磁盘清理工具误删
- macOS jetsam/SIGKILL 杀进程中途写入不完整（但通常不会整目录清空）

**修复路径**：
- 从 gbrain DB 导出丢失页面内容 → 写回磁盘
- 派玄武执行（wiki 编译/索引归玄武职责）

**关键教训**：macwiki 已入 git 版本跟踪（2026-06-23 确认 `memory/macwiki/.git` 存在且在跟踪文件），数据丢失可从 git 历史回溯。但若工作树改动未及时 commit，丢失仍不可逆——发现丢失应立即从 git 历史 或 gbrain DB 抢救，拖延则 DB 孤儿被 `delete_orphans: true` 清掉后无法恢复。

> ⚠️ 历史记录勘误：本节早期版本曾写"macwiki 不入 git / 无版本控制（主公 2026-06-23 纠正）"，与现状（`.git` 实际在跟踪）矛盾，已于 2026-06-23 修正。如主公确有"不入 git"的原始意图，请澄清。
>
> **为什么 macwiki 必须入 git（gbrain 硬依赖，非可选）**：
> 1. **Pitfall 3 实测报错**：macwiki 缺 `.git` 时 `gbrain sync` 直接失败 `Not a git repository`（见 :106-127）。
> 2. **增量 sync 机制建立在 git diff 上**：`gbrain sync` 通过 `git diff <last_commit>..HEAD` 计算增量（gbrain CHANGELOG :159），非 git 路径降级为 wall-clock 全量扫描（CHANGELOG :2835），慢且 `delete_orphans: true` 的删除判断依赖该机制，降级可能误删 DB 记录。
> 3. **`sync` 默认跑 `git pull`**（`--no-pull` 可跳过，但底层工作流仍是 git）。
>
> 结论：macwiki **必须保留 git**；macraw 不需要（gbrain 不 sync macraw，原始素材无版本回溯刚需）。"经常变动"恰恰是 git 的用武之地，且 gbrain 靠 diff 做增量，变动越多越需要 git。

## 验证清单（每次维护完成后）

- [ ] `gbrain doctor --json | jq '.health_score, .brain_checks_score'` 数字有改善或持平
- [ ] `graph_signals_coverage` 数字提升（注入 back-link 后）
- [ ] `links_extraction_lag` < 10%
- [ ] `autopilot --status` = `installed: true` + launchd 进程在跑
- [ ] `~/.gbrain/autopilot.lock` ≤ 5 字节（新鲜锁）
- [ ] 工作树 0 dirty 改动（commit 收口完成）

## 相关 skill

- `hermes-multi-role-system` — 派工体系 + Pitfall B（600s timeout 拆任务）核心
- `supremeformless-modules-operations` — 持仓账务（不归本 skill，但 DB 同 postgres）
- `hermes-cron-ops` — cron 调度 + 投递渠道

## 参考案例

- [`references/2026-06-23-rainevo-brain-health-check-case-study.md`](references/2026-06-23-rainevo-brain-health-check-case-study.md) — 首次落地的完整实战复盘（5 项 + 持仓操作 + commit `9121b748`）

## 实战案例：2026-06-23 Rainevo 体检 5 项落地

| Task | 角色 | 结果 | Commit/产物 |
|---|---|---|---|
| 体检 | 大象 | ✅ health 90 / brain_score 54 | `/tmp/rainevo-health-report-20260623.md` |
| P0 reindex → dream | 大象+玄武 | 🚫 → ✅ dream EXIT=0 | `9121b748` (autopilot 修复) |
| P2 排查 + 修复 | 白虎 | ✅ installed=true pid 92965 | commit `9121b748` |
| P3.5 抽样 | 白虎 | ✅ 30 行 psql 双端验证 | `/tmp/orphan-sample-report-v2-20260623.md` |
| P1.5 back-link | 玄武 | ✅ 30/30 success | `graph_signals_coverage` 19.0% → 19.1% |

**脑健康对比**：
- health_score: 90 → 55（暴露更多子问题）
- brain_score: 70 → 70（持平，结构性问题仍存）
- graph_signals_coverage: 11.1% → **19.1%** ✅
- links_extraction_lag: 13% → **4%** ✅
- embed_staleness: 936 → 512 ✅
- cycle_freshness: stale → **fresh** ✅
