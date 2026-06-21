# Rainevo Memory Provider 健康检查

> 7 项完整检查，适用于工作日 09:00 cron 或手动排障。
> 检查项覆盖 gbrain 响应、session 页面数、日志 prefetch/sync_turn 痕迹、gbrain 自检、3 日增长趋势、日志异常统计和异常详情。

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

### 1. gbrain 基础查询

验证 gbrain 能正常响应 hermes-session 相关查询：

```bash
gbrain query --query "hermes-session crystallization" --limit 5
```

**正常响应特征**：返回结果中包含 `hermes-session/YYYY-MM-DD/...` 格式的 slug，score 值正常（通常 >0.7），每行格式为 `[score] slug -- snippet`。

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

```bash
grep -c "Rainevo.*failed" ~/.hermes/logs/gateway.log 2>/dev/null || echo "0"
grep -c "Rainevo.*error" ~/.hermes/logs/gateway.log 2>/dev/null || echo "0"
grep -c "Rainevo.*warning" ~/.hermes/logs/gateway.log 2>/dev/null || echo "0"
```

### 7. 最近 5 条异常详情

```bash
grep "Rainevo.*failed\|Rainevo.*error" ~/.hermes/logs/gateway.log 2>/dev/null | tail -5
```

## Rainevo 双写状态深度检查

rainvo_maintain 每 2h 运行并记录状态到 `~/.hermes/logs/rainevo_maintain.log`：

```bash
# 查看最近 maintain 状态
tail -30 ~/.hermes/logs/rainevo_maintain.log

# 查找降级状态
grep "overall_status\|dual_write_status\|failure_reason\|improvement_suggestion" ~/.hermes/logs/rainevo_maintain.log | tail -10
```

### 已知降级状态解读

| 状态 | 含义 | 严重度 |
|------|------|--------|
| `overall_status: degraded` | 双写管道降级 | ⚠️ |
| `dual_write_status: rainevo_failed` | Rainevo fusion write 不可用 | ⚠️ |
| `failure_reason: recall_frequency_too_low` | recall 热点不足（正常降级） | ⚠️ 轻微 |
| `failure_reason: embed(...) Cannot connect to API` | embedding 服务不可达 | 🚨 |

**embedding 服务不可达的根因排查**：
```bash
# 检查 llama-server 是否在运行
curl -s -o /dev/null -w "%{http_code}" --connect-timeout 3 http://127.0.0.1:8080/health

# 检查 ollama 状态
ollama ps 2>/dev/null
```

## 状态判定标准

| 等级 | 条件 |
|------|------|
| ✅ 正常 | pages > 0, 最近 24h 有写入, 异常数 == 0, gbrain health 正常 |
| ⚠️ 关注 | 连续 3 天无增长, 或异常数 1-5, 或双写 degraded (非 embedding 层) |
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
| 6 | 日志异常统计 (24h) | {✅/⚠️} | failed={N} / error={N} / warning={N} |
| 7 | 最近异常详情 | {✅/⚠️} | {detail} |

## Rainevo 双写状态

```
overall_status: {status}
dual_write_status: {status}
```

## 结论

{结论等级和说明}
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
  "anomaly_count": "0/0/0",
  "anomaly_details": "无",
  "dual_write": "degraded (rained_failed, recall_frequency_too_low, embedding 服务不可达)",
  "conclusion": "⚠️ 关注 — 功能正常，双写降级，周末活跃度低"
}
```
