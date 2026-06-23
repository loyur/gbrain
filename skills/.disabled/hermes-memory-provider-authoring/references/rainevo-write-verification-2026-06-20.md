# GBrain 写入幂等语义验证（2026-06-20）

> 青龙执行，验证时间 2026-06-20。gbrain 0.42.42.0，engine=postgres，Ollama gte-Qwen2-1.5B-instruct-Q4_K_M-1536 (1536d)。
> 完整报告见 `/tmp/rainevo_write_verify_report.md`。

## 核心结论

### 幂等语义

| 场景 | 行为 | 耗时 |
|---|---|---|
| 不同内容同 slug | **覆盖**（last-write-wins），get 返回最新 | 0.86s |
| 完全相同内容 | **跳过**（content-hash 去重，status: skipped, chunks: 0） | 0.54s |
| 版本历史 | **无**。无 `versions` 命令；覆盖是破坏性的 | — |

### CLI 参数

| 参数 | capture | put |
|---|---|---|
| `--dry-run` | ❌ | ❌ (embed 支持 --dry-run) |
| `--session-id` | ❌ | ❌ |
| `--append` | ❌ | **全系统无 append 语义** |
| `--metadata` | ❌ | ❌ |
| `--slug` | ✅ | ✅ |
| `--type` | ✅ | ✅ (默认 note) |
| `--source` | ✅ | — |
| `--json` | ✅ | — |
| `--file` / `--stdin` | ✅ | — |
| `--quiet` | ✅ | — |

### ⚠️ capture status 不可靠

带 `--slug` 时偶发 `status: skipped` 但 `get` 显示已覆盖。
**自动化逻辑切勿依赖 capture status 判定写入成功**，应以 `get` 或 content_hash 验证。

### Embedding 链路

| 路径 | 行为 | 时延 |
|---|---|---|
| put/capture | **内联同步**嵌入，调用内完成分块+嵌入 | ~1.5s |
| 写入→可检索 | **立即可召回**，无需等 cron sync | ~1.5s |
| `gbrain sync` | git→brain 批量通道，不适合单页写入 | 慢（git pull + 全量 diff） |
| `gbrain embed --stale` | 补偿愈合层，修复历史 stale chunks | — |

### 端到端时延

```
put 创建 1.542s → query 召回 ~1.0s → 总链路 ~1.5s（嵌入内联，无额外等待）
```

### 新页面嵌入状态

- gbrain status 显示 embed=100%（已有 182353 chunks 全部嵌入）
- 新页面写入即嵌入，非队列非 cron 触发
- 当前有 148 个 pre-existing stale chunks（历史 sync 失败/模型迁移遗留），可由 `gbrain embed --stale` 愈合

## CLI 命令速查

```bash
# 写入
gbrain put <slug> --content "..."                  # 主写入
gbrain capture --slug <slug> --type <type> --stdin  # 便捷写入（从 stdin）
gbrain capture --file <path> --slug <slug>          # 从文件写入

# 读取
gbrain get <slug>                                   # 读取页面
gbrain get --include-deleted <slug>                 # 读取已删除页

# 查询
gbrain query --query "..." --limit 5 --detail low   # 语义搜索
gbrain search "..."                                 # 关键词搜索

# 删除
gbrain delete <slug>                                # soft-delete

# 维护
gbrain embed --stale                                # 愈合 stale chunks
gbrain sync --dry-run                               # 查看 sync 状态
gbrain stats                                        # 统计信息
gbrain status                                       # 整体状态
```

## 参考

- MemoryProvider 实现：`~/.hermes/plugins/rainevo/__init__.py`
- 报告原文：`/tmp/rainevo_write_verify_report.md`
