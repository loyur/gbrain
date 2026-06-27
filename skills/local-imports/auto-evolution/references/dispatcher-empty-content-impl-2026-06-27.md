# Dispatcher Empty Content Fix — Implementation Pattern (AE-21 另一半)

> 2026-06-27 实战记录。AE-21（SKILL.md）已描述 qwen27b thinking 导致空 content 的问题诊断和 baihu config 修复。本文件补充 dispatcher 侧的 4 项具体改动。

## 问题场景

baihu profile `model.default: qwen27b`（ollama）→ qwen27b GGUF 内置 `thinking` capability → Ollama 提取 `` 到 `reasoning` 字段，`content` 为空 → Hermes CLI 报 `"No reply: the model returned empty content after retries and any fallback providers"` → dispatcher `parse_baihu_output` 落到空输出分支 → `OUTCOME=blocked` → 无 trace、无 commit、整日 BLOCKED。

## Fix 的两部分

### Part A — baihu config.yaml（交换 default/fallback）

**文件**：`profiles/baihu/config.yaml`

```
- model.default: qwen27b, provider: ollama, max_tokens: 32768
+ model.default: deepseek-v4-flash, provider: opencode-go, max_tokens: 131072
- fallback_model.provider: opencode-go, model: deepseek-v4-flash, max_tokens: 131072
+ fallback_model.provider: ollama, model: qwen27b, max_tokens: 32768
```

**原因**：qwen27b 的 thinking 行为在 Ollama 层不可关闭（GGUF metadata 不可覆盖）；不适合作为 default。

### Part B — auto_evolution_dispatcher.sh（4 项改动）

#### B1. `parse_baihu_output()` 增加 empty content 显式分类

在 `if [ -z "$BAIHU_OUTPUT" ]` 分支增加详细日志：

```bash
if [ -z "$BAIHU_OUTPUT" ]; then
    log "WARN: BAIHU_OUTPUT is empty — likely qwen27b thinking/reasoning content extraction (AE-21)"
    log "  Root cause: qwen27b GGUF thinking capability → Ollama extracts <thinking>→reasoning, content=''"
    log "  Fix: baihu config.yaml default model changed to deepseek-v4-flash."
    if check_dispatcher_evidence; then
        # baihu ran despite empty capture
        ...
    else
        OUTCOME="blocked"
        NO_COMMIT_REASON="baihu returned empty output (qwen27b thinking extraction), no execution evidence"
    fi
    return
fi
```

**关键**：NO_COMMIT_REASON 带上 `(qwen27b thinking extraction)` 标识，便于后续 grep 统计 "model_empty_content" 发生频率。

#### B2. 新增 `write_minimal_trace()` — BLOCKED 时也写结构化 trace

作用：即使 baihu 没执行（空 content）也写入 minimal trace，避免 BLOCKED 日无 trace 文件，突破 auto-evolution 的"trace-first"原则。

```bash
write_minimal_trace() {
    local ts
    ts=$(TZ=Asia/Shanghai date -Iseconds 2>/dev/null || date -u +"%Y-%m-%dT%H:%M:%SZ")
    local trace_file="${BRIEF_DIR}/trace_${TRACE_NUM}.json"
    cat > "$trace_file" << TRACE_END
{
  "trace_num": "${TRACE_NUM}",
  "run_id": "${RUN_ID}",
  "ts": "${ts}",
  "mode": "daily_cron",
  "outcome": "blocked",
  "failure_type": "model_empty_content",
  "failure_detail": "${NO_COMMIT_REASON}",
  "baihu_exit": ${BAIHU_EXIT:-null},
  "prewarm_ok": true,
  "raw_log": "${RAW_LOG}",
  "status_file": "${STATUS_FILE}",
  "stage": "agent_spawn",
  "source_changes": null,
  "source_commits": null,
  "no_commit_reason": "${NO_COMMIT_REASON}",
  "verification": null,
  "source_gate": null
}
TRACE_END
    log "Minimal BLOCKED trace written: ${trace_file}"
}
```

**调用时机**：在 `parse_baihu_output` 判定 blocked 后、wiki 写入前调用 `write_minimal_trace`。

**不变量**：TRACE_NUM 已在 dispatcher 入口处预分配（`next_trace_number`），不会与 baihu 的 trace 冲突。

#### B3. Prewarm_27b 改为 best-effort

当 default 模型改为 deepseek-v4-flash（云端）后，qwen27b 仅为 fallback。prewarm 失败不应阻塞整个 run：

```bash
if ! prewarm_27b; then
    log "WARN: 27B pre-warm failed after 3 tries — proceeding anyway (27B is only fallback now)"
    write_status "prewarm_warn"
    # 不再 BLOCKED — default model deepseek-v4-flash 无需 prewarm
fi
```

**不修改 prewarm_27b 函数本身**——仅修改调用处逻辑。

#### B4. 清理 Qingshe → Baihu 命名

| 位置 | 旧 | 新 |
|---|---|---|
| Line ~489 `log()` | `Qingshe exit code: ${BAIHU_EXIT}` | `Baihu exit code: ${BAIHU_EXIT}` |
| Line ~576 brief header | `## Qingshe Output` | `## Baihu Output` |

## 验证

| 验证 | 命令 | 预期 |
|---|---|---|
| YAML 语法 | `python3 -c "import yaml; yaml.safe_load(open('profiles/baihu/config.yaml'))"` | exit 0 |
| Bash 语法 | `bash -n scripts/cron/no_agent/auto_evolution_dispatcher.sh` | exit 0 |
| 模拟 block trace | 看 `write_minimal_trace` 段能否被正常调用 | trace_<NN>.json 写入 |
| 模型连通 | `hermes --profile baihu --cli --yolo -z "ping" --timeout 60` | 非空回复，非空 content |
| Review gate | `bash scripts/review_gate.sh --uncommitted` | PASS |

## 与其他参考文件的关联

- AE-21（SKILL.md 本体）：描述问题诊断 + baihu config 修复
- **本文件**：补充 dispatcher-side 实现（Part B 4 项改动）
- 追查时从 AE-21 → 本文件 → `traces/agent_artifacts/<date>/trace_<NN>.json`

## 自动进化闭环

修复后 auto-evolution 的 proposer 在回看 trace 时会看到 `failure_type: model_empty_content`，从而识别为已处理的失败模式，不会重复选为 bugfix target。
