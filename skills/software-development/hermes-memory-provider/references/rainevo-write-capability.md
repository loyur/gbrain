# Rainevo/gbrain Write Capability Verification

> 验证时间：2026-06-20 | 执行人：青龙(qinglong) | gbrain 0.42.42.0
> 来源：Hermes session 全自动闭环方案阶段1验证报告

## 验证目标

1. put_page 幂等语义
2. capture CLI 能力
3. embedding 刷新链路（写入→可检索）
4. 端到端时延

## 结果摘要

| 维度 | 结论 | 关键数据 |
|------|------|----------|
| 写入语义 | **覆盖（last-write-wins）**, 无append, 无版本历史 | 同slug不同内容→覆盖；相同内容→skip(content-hash去重) |
| embedding 时机 | **内联同步**, 写入即嵌入 | put/capture 内完成分块+嵌入 |
| 检索可用性 | 写入后立即可被 query/search 召回 | query ~1.0s, 写入→可检索 ~1.5s |
| 延迟 | ~1.5s 总链路 | put 1.5s / capture 0.9s / query 1.0s |

## 详细发现

### put_page 幂等语义

- 同 slug 不同内容 → 覆盖（get 返回最新），非追加非报错
- 完全相同内容 → `status: skipped, chunks: 0`（content-hash 去重）
- **版本历史：无**。`versions` 子命令不存在；覆盖是破坏性的
- write-through：每次 put/capture 同时写 DB + 磁盘 `.md`（`write_through.written: true`）

### capture CLI 能力

| 参数 | 支持 | 说明 |
|------|------|------|
| `--dry-run` | ❌ | 不支持 |
| `--session-id` | ❌ | 不支持 |
| `--append` | ❌ | 不支持 |
| `--metadata` | ❌ | 不支持 |
| `--slug` | ✅ | 覆盖默认 slug |
| `--type` | ✅ | 默认 note |
| `--source` | ✅ | 多源 brain |
| `--json` | ✅ | 结构化输出 |
| `--file` / `--stdin` | ✅ | 文件/管道输入 |

⚠️ **capture status 不可靠**：带 `--slug` 时偶发 `status: skipped` 但实际已写入。自动化逻辑切勿依赖 capture status。

### embedding 刷新链路

- **新页面写入即内联（同步）embedding**，无需手动触发 sync 或等 cron
- **不是**独立队列、**不依赖** cron 轮询
- autopilot（120min）与 `gbrain embed --stale` 是**补偿/愈合层**
- **从写入到可被 query 召回的最短时延 ≈ 写入耗时本身（~0.9–1.5s）**

### 时延数据

| 环节 | 耗时 |
|------|------|
| put 创建（分块+嵌入+write-through） | 1.542s |
| put 覆盖（不同内容） | 0.861s |
| put 相同内容（skip） | 0.536s |
| capture 创建 | 0.902s |
| query 召回（hybrid RRF） | ~1.0s |
| **写入→可检索 总链路** | **~1.5s** |

## 对 Memory Provider 设计的影响

1. **无 append 语义** → sync_turn 如需累积多轮对话，必须 read→合并→put
2. **capture status 不可靠** → 用 `get`/content_hash 验证写入，不用 status
3. **write-through 双写** → 清理时 DB soft-delete + 删除磁盘 `.md` 双清，否则 sync 可能从残留文件复活
4. **低延迟写入走 put/capture** → 不走 sync（git→brain 批量通道）
5. **148 个历史 stale chunk** → 建议择机 `gbrain embed --stale` 愈合

## 验证命令参考

```bash
# 创建/覆盖
gbrain put "$SLUG" --content "$V1"       # status: created_or_updated, chunks:1
gbrain put "$SLUG" --content "$V2"       # 覆盖: same status, get返回V2

# 去重
gbrain put "$SLUG" --content "$V2"       # status: skipped, chunks:0

# 验证写入
gbrain get "$SLUG"                       # 返回最新内容
gbrain search "keyword"                  # [0.88] page ranks #1

# 愈合 stale chunks
gbrain embed --stale --dry-run           # 预览
gbrain embed --stale                     # 执行

# 清理（双清）
gbrain delete "$SLUG"                    # soft-delete
rm rainevo/memory/MacClaw/$SLUG.md       # 清除磁盘文件
```
