# daily_info_compile 模型路由架构（2026-06-15）

## 主公期望的三档路由

主公 2026-06-15 明确表述的期望：

| 难度 | 模型 | 用途 |
|---|---|---|
| 简单 | **讯飞** `xunfei/astron-code-latest` | 简单编译、数据量大但内容规整的 shard |
| 中等 | **glm-4.7** `zai/glm-4.7` | 需要一定理解但不需要深度推理的 shard |
| 困难 | **deepseek** `deepseek/deepseek-v4-flash` | 最复杂的 shard + 最终审计 |

## 实际现状（仅 2 档 + 1 fallback）

代码文件：`skills/rainevo/wiki_manager/daily_info_compile.py`

### Shard 级路由（`classify_shards_difficulty` → `compile_shard`）

```
90% shards (parallel tier) → model=None  → call_llm_str(..., model=None)
                                           → _FALLBACK_CHAIN:
                                             1. xunfei/astron-code-latest (首选)
                                             2. zai/glm-4.7              (fallback)
                                             3. deepseek/deepseek-v4-flash (兜底)

10% hardest shards (high tier) → model="deepseek/deepseek-v4-flash"
                               → 直接 deepseek，不走 fallback
```

关键代码位置：

| 逻辑 | 行号 |
|---|---|
| `_HIGH_TIER_PERCENT = 10` — 只分两档 | line 594 |
| `classify_shards_difficulty()` — 只产 `parallel`/`high` 两种 assignment | lines 598-640 |
| 评分算法：item_count + char_count + batch_3_data + source_penalty | lines 618-624 |
| `compile_shard()` — `model=None` 标签为 `"xunfei/astron-code-latest"` 但实际走 fallback chain | lines 643-680 |
| 主循环按 assignment 分发 model_call | lines 855-878 |

### Fallback chain 定义

文件：`skills/rainevo/core/llm_config.py`

```python
_FALLBACK_CHAIN = _env_fallback_chain() or [
    _DEFAULT_MODEL,           # xunfei/astron-code-latest (thinking OFF, ~2.6s/job)
    _ZAI_GLM47_MODEL,         # zai/glm-4.7
    _DEEPSEEK_FALLBACK_MODEL, # deepseek/deepseek-v4-flash
]

# 也可通过环境变量 WIKI_COMPILE_MODEL_CHAIN 覆盖
```

| 常量 | 值 | 行号 |
|---|---|---|
| `_DEFAULT_MODEL` | `"xunfei/astron-code-latest"` | line 34 |
| `_ZAI_GLM47_MODEL` | `"zai/glm-4.7"` | line 36 |
| `_DEEPSEEK_FALLBACK_MODEL` | `"deepseek/deepseek-v4-flash"` | line 37 |
| `_FALLBACK_CHAIN` | `[xunfei, glm, deepseek]` | lines 542-546 |

### Final reduce 路由

```python
def reduce_final_batches():
    result = call_llm_str(
        prompt=..., system_prompt=SYSTEM_PROMPT,
        max_tokens=8192,
        model="zai/glm-4.7",  # 硬编码 glm-4.7，不走 fallback chain
    )
```

⚠️ **硬编码 `zai/glm-4.7`**，不走 fallback chain。这是为"平衡质量与成本"有意为之（注释原文），但主公期望困难任务走 deepseek。

### DeepSeek audit 路由

```python
def _run_deepseek_audit():
    # 硬编码：
    model_used = "deepseek/deepseek-v4-flash"
```

无路由选择，始终走 deepseek。合理（审计需要强模型）。

## 差距分析

| 主公期望 | 实际 | 差距 |
|---|---|---|
| 简单→讯飞 | ✅ 90% shards 首选讯飞 | 一致 |
| 中等→glm-4.7 | ❌ glm-4.7 只在 fallback 位，非主动路由 | glm-4.7 没有被 **主动分配** 给中等难度 shard |
| 困难→deepseek | ⚠️ 仅 10% 最难 shards 走 deepseek；**final reduce 硬编码 glm-4.7 而非 deepseek** | final reduce 应当用 deepseek |
| Final reduce 分档 | ❌ 硬编码 `zai/glm-4.7`（第 780 行），不走 fallback chain 也不分档 | 用户期望困难任务用 deepseek |
| glm-4.7 可用性 | ⚠️ 2026-06-15 evening 实测 `HTTP 401`（API key 失效） | 即使路由正确，glm-4.7 当前也无法调用 |

**核心问题**：`classify_shards_difficulty()` 只产 2 种 assignment（`parallel` / `high`），没有第 3 种 `"medium"` tier。glm-4.7 仅在 `_FALLBACK_CHAIN` 中作为讯飞失联时的降级，从未作为**主动的中等难度模型**被调度。

## 修复思路

要改成 3 档路由，需改动：

1. `classify_shards_difficulty()` 把 `_HIGH_TIER_PERCENT` 拆成 3 档（如 `TOP_10_HARD` + `MID_30` + `BOTTOM_60_SIMPLE`）
2. assignment 字典新增 `"medium"` tier，对应 `model="zai/glm-4.7"`
3. `compile_shard()` 中 `model="zai/glm-4.7"` 时调用 `call_llm_str(..., model="zai/glm-4.7")` — 注意传具体 model 字符串而不是 None，因为传 None 会走 fallback chain 而不是 glm-4.7
4. 主循环分发逻辑新增 medium 分支
5. Final reduce 也可考虑按难度路由，而不仅依赖 fallback

## 本次上下文（2026-06-15 evening ～ 2026-06-15 晚间补跑）

- Cron job `97ed15dc-c3c7-4617-84ed-433c7228e8aa`（每日信息汇总-20:30）以 exit_code=1 失败
- 失败原因**不是**编译脚本崩溃，而是：
  1. `finality_scan` 拦截（H2 仅 6 个，非 10）
  2. `deepseek_audit` 也拦截（模板不达标）
- 编译步骤本身成功（生成了 6 个章节的内容）
- 主公追问路由设置 → 确认只有 2 档 gap（中等档完全缺失，final reduce 硬编码 glm-4.7）
- **glm-4.7 返回 HTTP 401**：API key 失效，即使路由正确也无法调用
- **audit informational-only 未完成**：虽然不阻塞 deliver，但 `returncode=1` 传播到 cron 出口，导致 Hermes cron 引擎发送"cron 失败"通知
- **结论**：路由三档化 + audit returncode 修复 + glm-4.7 凭证恢复，三项才能让晚间 cron 稳定运行
