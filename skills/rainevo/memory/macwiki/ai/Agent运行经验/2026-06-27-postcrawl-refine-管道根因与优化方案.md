---
title: "postcrawl_refine 管道四类根因与优化方案"
type: "compiled"
domain: "ai"
category: "Agent运行经验"
sources: []
provenance: {"compiled_at": "2026-06-27T01:50:30+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 22971.26, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei", "raw_file": "macraw/ai/system-operations/2026-06-27-postcrawl-refine-管道根因与优化方案.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-27"
updated: "2026-06-27"
status: "draft"
confidence: "medium"
generated_by: "wiki_manager"
date: "2026-06-27"
tags:
  - "postcrawl_refine"
  - "cron"
  - "调度"
  - "lock"
  - "marker"
  - "根因分析"
  - "系统运维"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# postcrawl_refine 管道四类根因与优化方案

## 摘要
2026-06-26，news_data → macraw 提炼管道出现多类故障：积压 27,874 条且零写入；refine-01/02 从未运行；refine-04 500 条全 skipped；refine-05 lock_held 假成功。根因分别为 LLM 全不可用（见姊妹篇）、调度层 missed run 不补跑、重复检查顺序错误、文件锁无 owner 导致假成功。已给出 A/B/C 三类追赶与防呆方案及经验沉淀。

## 关键信息
### 现象总览
- 2026-06-26 管道异常：27,874 条积压 6h+ 零写入；refine-01/02 从未运行；refine-04 500 条全 skipped；refine-05 lock_held 假成功。
> [!gap] 缺少各 refine job 的 schedule、grace 阈值、cron 执行窗口等细节证据，待补充。

### 根因 1：LLM 全不可用
- 三家 provider HTTP 200 但 content 空/超时；fallback 链被无声消耗，每条 item 等完三个超时才跳过，最终产出 0 但 marker 持续推进。
- 详见《postcrawl_refine LLM provider 返回空内容/超时根因与修复》。

### 根因 2：refine-01/02 从未运行 — 调度层语义
- 非 disabled/script missing；job 定义正确。
- Hermes recurring cron 对超过 grace 的 missed run 会 fast-forward 到下一次，不补跑也不写 `last_run_at`。
- **结论**：missed windows 不补跑；创建 job 后必须手动触发一次确认可运行。
- **修复**：确认 job 定义后手动触发（`--dry-run --limit 1`）；监控加告警：enabled 且 `last_run_at=null` 超过 1 个周期。

### 根因 3：refine-04 500 条全 skipped — 顺序错误
- 500 条对应 macraw 文件已存在，脚本先调 LLM 再查重。
- `write_macraw_file()` line 453：`if filepath.exists(): return None`；主循环先 `call_llm_summary()` 再 `write_macraw_file()`。
- 500/500 重复，全 skipped，marker 仍按 `max_processed_id` 推进。
- **修复**：duplicate check 前置到 LLM 前；skip reason 细分；结果 JSON 增加 `duplicate_skipped/llm_attempted/llm_failed/fallback_summary_used`。

### 根因 4：lock 残留假成功 — 锁设计缺陷
- lock 为 `/tmp/hermes-postcrawl-refine.lock` 的 `O_EXCL` 文件锁，无 PID/heartbeat/owner。
- `acquire_lock()` mtime>7200s 直接 unlink 递归 acquire；`release_lock()` 仅 unlink。
- lock acquisition 失败时 `return 0` → cron `last_status=ok` 假成功。
- **修复**：lock 文件写 JSON（pid/started_at/hostname/cmdline/window/heartbeat_at）；long loop 每 N item 更新 heartbeat；stale 判断规则；`lock_held` 对 cron 返回非零或明确状态。

### 优化方案 A/B/C
| 方案 | 适用 | 速率 | 代价 |
|------|------|------|------|
| A 恢复 LLM 自然追赶 | provider 修复后，旧数据有价值 | ~27-28 items/min，22k 条约 9 天（5 window） | 成本高，provider 不稳拖慢，旧数据时效衰减 |
| B 跳过 LLM 批量追赶 | 旧数据价值低，优先恢复增量 | 300 items/min，22k 条约 75min | 摘要质量下降，需标 `summary_mode=content_prefix` |
| C LLM 降级链优化 | 长期防呆，独立于 A/B | — | 必做 |

#### 方案 B 细节（最快清 backlog）
1. 加 `--fallback-summary=content-prefix` 或 `--no-llm` 模式
2. 积压数据 summary = `_preprocess.summary` 或 title + content 前 120-200 字
3. `created_at` 较旧默认 no-llm；近 24-72h 新数据走 LLM
4. 分批 2000-5000 条，compile 延后到批次末尾

#### 方案 C（长期防呆，必须做）
1. 处理前 provider healthcheck；失败 provider 本轮禁用
2. 每 provider circuit breaker：连续 N 次空/timeout 禁用
3. duplicate check 前置到 LLM 前（根因 3）
4. 全 LLM 不可用：默认 fail-fast 不推进 marker；或显式策略 local summary fallback
5. marker 推进策略：duplicate existing→可推进；written with local fallback→可推进但标注；write failed→不推进到失败 item 之后
6. 监控输出含 `llm_attempted/llm_success/llm_empty/llm_timeout/duplicate_skipped`

### 经验沉淀
1. recurring cron missed run 不补跑：创建 job 后必须手动触发验证
2. duplicate check 必须前置到 LLM 前
3. 文件锁必须有 owner（PID/heartbeat）
4. lock_held 不能当成功：cron task 失败必须返回非零或明确状态
5. marker 推进要区分成功/失败：全 LLM down 时 fail-fast 不推进
6. 监控输出要可观测：silent fallback 链会吞掉错误，必须在结果 JSON 暴露 `model_used/llm_by_provider/provider_disabled`

## 来源锚点

- [S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-管道根因与优化方案` (postcrawl_refine 管道四类根因与优化方案) — `macraw/ai/system-operations/2026-06-27-postcrawl-refine-管道根因与优化方案.md` — 原始分类：Agent运行经验

## 板块归类
Agent运行经验

## 时间线

### 自动提取时间线

- 2026-06-02 — > 撰写：朱雀（根因研究） | 日期：2026-06-27 | 终态：ROOT_CAUSE_FOUND（来源：[S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-管道根因与优化方案` (postcrawl_refine 管道四类根因与优化方案)）
- 2026-06-02 — date: 2026-06-27（来源：[S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-管道根因与优化方案` (postcrawl_refine 管道四类根因与优化方案)）
- 2026-06-02 — news_data → macraw 提炼管道 2026-06-26 出现：① 27,874 条积压 6h+ 零写入；② refine-crawl-01/02 从未运行；③ refine-04 500 条全 skipped；④ refine-05 lock_held 假成功。（来源：[S1] `macraw/ai/system-operations/2026-06-27-postcrawl-refine-管道根因与优化方案` (postcrawl_refine 管道四类根因与优化方案)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
