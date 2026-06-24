# Rainevo Memory Provider 健康检查

> 7 项完整检查，适用于工作日 09:00 cron 或手动排障。
> 检查项覆盖 gbrain 响应、session 页面数、日志 prefetch/sync_turn 痕迹、gbrain 自检、3 日增长趋势、日志异常统计和异常详情。

## ⚠️ 重要：排序陷阱——不要用语义搜索查询"最近写入"（假阳性根源）

本文件原始版本建议用 `gbrain query --query "hermes-session crystallization" --limit N` 检查最近写入。**这是错误做法，会导致假阳性。**

**根因**：`gbrain query` 执行的是**语义搜索**，结果按语义相关性（cosine similarity）排序，**不是按日期**。近期写入的页面如果文本简短或关键词匹配弱（如只有 "Turn 1 (HH:MM:SS)"），会被排在远古页面之后。用 `--limit 3` 只看 top-N 时，看到的全是旧页面，"最近写入"始终停留在数天前，触发误报。

**正确做法**：使用 `gbrain list --type <type>`，结果按日期倒序排列，第一行就是最新写入：

```bash
# ✅ 正确：按日期排序
gbrain list --type hermes-session

# ❌ 错误：按语义排序，假阳性根源
gbrain query --query "hermes-session crystallization" --limit 3
```

**通用原则**：任何监控检查中涉及"最近何时写入"这类**时间序列度量**时，必须使用按时间排序的查询/命令。语义搜索永远不要用于时间序列指标。

## 检查前提

确认 memory provider 配置：
```bash
grep "provider: rainevo" ~/.hermes/config.yaml
# 输出: provider: rainevo
```

确认插件部署：
```bash
ls -la ~/.hermes/plugins/rainevo/
# 应有 __init__.py, cli.py, plugin.yaml
```

## 7 项检查步骤

### 1. gbrain 基础查询 + 最近写入日期（✅ 正确方式：按时间排序）

验证 gbrain 能正常响应 hermes-session 相关查询，同时提取最新写入日期：

```bash
# 基础查询：确认 gbrain 可响应
gbrain list --type hermes-session
# 输出格式：<slug>\t<type>\t<date>\t<title>
# 第一行的 <date> 列即为最新写入日期
```

**正常响应特征**：返回结果行数 = 页面总数（当前 38+），最近日期不早于前 2 个工作日。

### 2. hermes-session 页面统计

```bash
gbrain stats
# 从 "By type:" 列表中提取 "hermes-session: N"
# 同时记录总 pages 数用于趋势判断
```

**正常基准**：hermes-session > 0。工作日应该每日有增长。周末可能为 0 或很少。

### 3. 日志 prefetch/sync_turn 痕迹

检查最近 24h 日志中 memory provider 的活动痕迹：

```bash
ls -lt ~/.hermes/logs/ | head -5
grep -i "prefetch\|sync_turn\|crystallize\|memory_provider" ~/.hermes/logs/gateway.log | tail -20
grep -i "prefetch\|sync_turn\|crystallize\|memory_provider" ~/.hermes/logs/agent.log | tail -20
```

**注意**：prefetch/sync_turn 可能不在 gateway.log 中留下显式日志（使用 `logger.debug` 级别，线上默认只 capture INFO 以上）。若无痕迹，检查 agent.log 中的 `memory tool returned error` 或 `conversation turn: msg='Rainevo...'` 作为间接证据。

### 4. gbrain 自身健康检查

```bash
gbrain health
```

**关键指标**：
- Health score：通常 6-9/10，连续的 0/10 或不可用状态 🚨
- Embed coverage：应为 100.0%（缺失 embeddings 意味着查询质量下降）
- Missing embeddings：应为 0
- Stale pages：通常在 2000-3000 间波动（正常）
- Orphan pages：高数量（数万）不影响核心功能

### 5. 3 日 hermes-session 页面增长趋势

统计最近 3 天 hermes-session 页面数变化：

```bash
# 通过 MCP list_pages 按 type=hermes-session 过滤，或
# gbrain query 搜索 hermes-session/ 前缀的 slug
mcp_rainevo_list_pages(type="hermes-session", sort="updated_desc")
```

**趋势判断**：
- 工作日每日有 ≥1 个新 session 页面 = ✅ 正常
- 连续 3 个工作日无增长 = ⚠️ 关注（memory provider 可能未捕获 session 写入）
- 周末（周六日）可能为 0 = 正常

### 6. 日志异常统计（最近 24h）

**⚠️ 两个日志文件都要查**：Rainevo 关键错误/警告可能出现在 `gateway.log` 或 `gateway.error.log` 中，有时只出现在后者（如 MCP 连接丢失类 WARNING）。

```bash
# 主日志文件
grep -ci "Rainevo.*failed" ~/.hermes/logs/gateway.log 2>/dev/null || echo "0"
grep -ci "Rainevo.*error" ~/.hermes/logs/gateway.log 2>/dev/null || echo "0"
grep -ci "Rainevo.*warning" ~/.hermes/logs/gateway.log 2>/dev/null || echo "0"

# gateway.error.log（补充，Rainevo MCP 级别警告可能仅在此出现）
grep -ci "Rainevo.*failed" ~/.hermes/logs/gateway.error.log 2>/dev/null || echo "0"
grep -ci "Rainevo.*error" ~/.hermes/logs/gateway.error.log 2>/dev/null || echo "0"
grep -ci "Rainevo.*warning" ~/.hermes/logs/gateway.error.log 2>/dev/null || echo "0"
```

### 7. 最近 5 条异常详情

```bash
# 主日志
grep "Rainevo.*failed\|Rainevo.*error" ~/.hermes/logs/gateway.log 2>/dev/null | tail -5

# 补充日志（重要：Rainevo MCP 级别 WARNING 可能仅在此出现）
grep "Rainevo.*failed\|Rainevo.*error\|Rainevo.*warning" ~/.hermes/logs/gateway.error.log 2>/dev/null | tail -5
```

## Rainevo 双写状态深度检查

rainvo_maintain 每 2h 运行并记录状态到 `~/.hermes/logs/rainevo_maintain.log`：

```bash
# 查看最近 maintain 状态
tail -30 ~/.hermes/logs/rainevo_maintain.log

# 查找降级状态
grep "overall_status\|dual_write_status\|failure_reason\|improvement_suggestion" ~/.hermes/logs/rainevo_maintain.log | tail -10
```

**注意**：`~/.hermes/logs/rainevo/` 子目录不存在。维护日志实际位于：
- `~/.hermes/logs/rainevo_maintain.log` — maintain 状态记录（每 2h）
- `~/.hermes/logs/rainevo_maintain_cron.log` — cron wrapper 运行日志
  （文件名 `rainoevo` 非 `rainevo`，与目录名存在大小写不一致）

### 已知降级状态解读

| 状态 | 含义 | 严重度 |
|------|------|--------|
| `overall_status: degraded` | 双写管道降级 | ⚠️ |
| `dual_write_status: rainevo_failed` | Rainevo fusion write 不可用 | ⚠️ |
| `failure_reason: recall_frequency_too_low` | recall 热点不足（正常降级） | ⚠️ 轻微 |
| `failure_reason: embed(...) Cannot connect to API` | embedding 服务不可达 | 🚨 |

### 已知瞬态自愈模式（非临界异常）

#### MCP 连接丢失（auto-recovery）

`gateway.error.log` 出现以下 WARNING 时属于已知瞬态，不触发异常：

```
WARNING tools.mcp_tool: MCP server 'rainevo' connection lost (attempt N/5), reconnecting in Xs
```

- **判定**：自动重连（attempt 5/5 → reconnecting in 16s 后恢复），后续无关键失败即为 transient
- **统计**：历史最多出现 5 次在同一窗口，均 auto-recovery
- **处置**：不派工、不告警。若同一 6h 窗口出现 10+ 次且 maintian 未运行，升级排查 MCP 进程稳定性

#### maintain 日志瞬态 import 失败

`rainevo_maintain.log` 出现类似如下但不复发的错误：

```
[2026-06-23T10:07:19+08:00] auto_confirm: FAILED
ModuleNotFoundError: No module named 'skills.rainevo.core.paths'
```

- **判定**：后续 run（2h 后）自动成功，无人工介入 → 瞬态 import 路径解析漂移
- **处置**：不派工。若连续 3 个 maintain 窗口（6h）均失败同样 import，升级排查 `paths.py` 模块稳定性

## 状态判定标准

| 等级 | 条件 |
|------|------|
| ✅ 正常 | pages > 0, 最近 24h 有写入, 异常数 == 0, gbrain health 正常 |
| ⚠️ 关注 | 连续 3 天无增长, 或异常数 1-5, 或双写 degraded（非 embedding 层）, 或仅有已知瞬态自愈模式 |
| 🚨 异常 | 连续失败 > 5, 或 gbrain health 不可用, 或 embedding 服务挂掉 |

## 报告模板

```markdown
# Rainevo Memory Provider 健康检查报告
**时间**: {datetime} CST

## 检查结果汇总

| # | 检查项 | 结果 | 详情 |
|---|---|---|---|
| 1 | gbrain 基础查询 | {✅/❌} | {result} |
| 2 | hermes-session 页面统计 | {✅/❌} | {N} 个 session 页面 (总量 {total}) |
| 3 | 日志 prefetch/sync_turn 痕迹 | {✅/⚠️} | {detail} |
| 4 | gbrain 自身健康 | {✅/⚠️} | score {N}/10 |
| 5 | 3 日增长趋势 | {✅/⚠️} | {trend} |
| 6 | 日志异常统计 (24h) | {✅/⚠️} | gateway.log failed={N} / error={N} / warning={N}; gateway.error.log failed={N} / error={N} / warning={N} |
| 7 | 最近异常详情 | {✅/⚠️} | {detail} |

## Rainevo 双写状态

```
overall_status: {status}
dual_write_status: {status}
```

## 结论

{结论等级和说明（含已知瞬态描述，若有）}
```

## 实战案例

### 2026-06-20 周六 16:30 CST 检查

```json
{
  "gbrain_query": "正常 (score 0.79, hermes-session/2026-06-20/20260620_160)",
  "session_pages": "5 total (3 today: 20260620_162, 20260620_160, crystallization-test-session)",
  "prefetch_traces": "无直接痕迹 (无法确认运行)",
  "gbrain_health": "6/10, embed 100%, stale 2237, orphans 28379",
  "3day_trend": "今日活跃 (周六)",
  "anomaly_count": "0/0/0 (gateway.log); 1/0/0 (gateway.error.log)",
  "anomaly_details": "gateway.error.log: 1 WARNING MCP connection lost (auto-recovery, known transient)",
  "dual_write": "degraded (rained_failed, recall_frequency_too_low, embedding 服务不可达)",
  "conclusion": "⚠️ 关注 — 功能正常，双写降级，见已知瞬态"
}
```

### 2026-06-25 07:50 CST 快速检查（每 6h）

```json
{
  "pages": 38,
  "latest_date": "2026-06-24",
  "maintain_runs_today": 4,
  "last_maintain": "2026-06-25 06:07:42 status=0",
  "anomaly_count": "gateway.log: 0/0/0; gateway.error.log: 0/0/5 WARNING (MCP connection lost, known transient)",
  "mcp_connection_lost_24h": 5,
  "maintain_log_error": "6/23 10:07 auto_confirm FAILED (self-healed, known transient)",
  "conclusion": "✅ 正常 — 页面活跃，maintain 健康，MCP 连接丢失为已知瞬态已自愈"
}
```
