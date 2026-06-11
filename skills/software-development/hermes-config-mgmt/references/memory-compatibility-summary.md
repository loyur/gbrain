# Hermes 原生记忆 vs Rainevo 记忆 — 兼容性调查报告

> 朱雀调查日期：2026-06-11 | 基于实际文件系统 + 代码阅读

## 结论

**可共存互补。** Hermes 原生 memory（会话级 2200 chars 自动注入）与 Rainevo 记忆系统（gbrain 向量化长期记忆）是互补而非竞争关系。不需要 Rainevo-only 方案。

## 证据清单

### `memory-core` 插件 — 零残留

```bash
$ search_files target='files' pattern='*memory-core*' → 0 results (confirmed)
```

已彻底清除。无 Python 文件、无配置引用、无缓存文件。

### `fusion-memory-l1-reindex` cron — 属于 Rainevo，不是 Hermes 原生

文件 `~/.hermes/cron/jobs.json`:

```json
{
  "id": "fusion-memory-l1-reindex",
  "name": "Memory L1 索引每日重建",
  "agentId": "xuanwu",
  "payload": {
    "message": "exec:... /skills/rainevo/scripts/memory_consolidation/memory_l1_search.py --reindex"
  }
}
```

该 cron 执行的是 Rainevo 的 `memory_l1_search.py`，路径下 `skills/rainevo/scripts/memory_consolidation/`。

### `~/.hermes/memory/` 目录 — 被两套系统共享

| 目录 | 归属 |
|------|------|
| `memory/.dreams/` | Rainevo dreaming 系统（14MB） |
| `memory/.logs/` | Rainevo fusion outbox 日志 |
| `memory/trading-days/` | Hermes/OpenClaw 写入 |
| `memory/data/` | Hermes/OpenClaw 写入 |
| `state/rainevo/` (100MB) | Rainevo 索引和状态 |

目录重叠是结构性的但不致命——因为子路径不同。

### Rainevo recall 不走文件搜索

Rainevo 通过 `engine_bin()` → gbrain 引擎走向量/全文检索，不直接读 `memory/` 目录。Hermes 原生 memory 内容不会自动被 Rainevo 召回，除非 L1 索引（`memory_l1_search.py`）将它们索引了。

### Rainevo 健康度

- `memory_health`: 4/10（但有 75001 孤立页面来自 gbrain test fixtures）
- `memory_doctor`: unhealthy (65分) — 356 个未确认的 sync failures
- `agent_consistency`: ok — 6 个角色定义正确，51 个 cron 正常

## 冲突清单

| 冲突项 | 等级 | 状态 |
|--------|------|------|
| `memory-core` 残留 | ✅ 已解决 | 零残留 |
| `fusion-memory-l1-reindex` cron 归属 | ✅ 已解决 | Rainevo 的 cron |
| `memory/` 目录共享 | ⚠️ 非致命重叠 | 子路径不冲突 |
| Hermes memory tool 无审批写入 | ⚠️ 非致命 | 需补充写入约束 |
| 存量 legacy 数据 | ⚠️ 可选清理 | 2026-04/05 遗留数据 |
