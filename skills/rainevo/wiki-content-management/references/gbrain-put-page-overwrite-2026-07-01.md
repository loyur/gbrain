# gbrain `put_page` 覆盖编译产出排查（2026-07-01）

## 事件

主公发现 2026-07-01 每日信息汇总 wiki 变空文档（1.1KB），下午还有内容。

## 根因

### 06-30 真实损坏路径

**不是编译脚本 bug。** 晚间编译（06-30 20:30）实际成功：235 条素材，23KB 产出，正常写入 `2026-06-30.md`。但随后在 **00:17** 被外部的 gbrain `put_page` 操作覆盖：

```
captured_at: 2026-07-01T00:17   ← gbrain capture-cli 写入的时间戳
source: capture-cli              ← 不是 compile_pipeline
```

覆盖后变成了 1.5KB 的弹幕组日报 stub，原有的 23KB 10 个章节全部丢失。

### 07-01 真实状态

全天 3 轮数据源（知识星球、韭研公社）条目数为 0，编译管线跳过了写入。当前 1.1KB 是正常空态（仅 frontmatter + 编译记录）。

### 关键机制差异

| 写入方 | 保护机制 | 可防范？ |
|--------|---------|---------|
| `daily_info_compile.py` → `atomic_write_text` | ✅ 空内容保护（commit `4bae0afd`）：新 < 500 字节且已有 > 10KB 时跳过写入 | 是 |
| gbrain `put_page`（capture-cli） | ❌ **无任何保护** — 直接覆盖目标 slug 对应的文件 | **否** |

## 诊断方法

当 compiled 页面内容异常变短/变空时：

1. **读 frontmatter** — 看 `captured_at`、`source`、`final_compiler_role` 字段
   - `final_compiler_role: xuanwu` + `source: compile_pipeline` → 编译管线正常写入
   - `source: capture-cli` 或 `source: put_page` → 被外部 gbrain 操作覆盖
2. **看文件修改时间** — `ls -la` 比对该时间点是否有 cron/手动编译运行
3. **查 state 目录** — `~/hermes/skills/rainevo/memory/macraw/finance/daily_info/state/<date>/` 看 `final.summary.md` 的大小和行数，确认 compile 时是否有实质产出

## 预防

- 空内容保护已加（commit `4bae0afd`），防范编译自身写空
- gbrain `put_page` 覆盖只能从源头解决（不同 slug 前缀隔离，或确保 capture-cli 不会抓取 compiled 目录）。当前无自动防线
- 如频繁发生，需在 `atomic_write_text` 前或 compile 前加检查，检测文件是否被非编译进程修改过（如比较 mtime 与预期编译窗口）

## 恢复

06-30 从 `state/<date>/final.summary.md` 恢复成功（24.6KB，10 个主题章节）。恢复流程：
1. 找到 state 目录下的 `final.summary.md`（编译时的完整 LLM 产出缓存）
2. 用正确的 frontmatter 包裹重写 wiki 文件
3. 前 1 天的数据通常还在 state 缓存中
