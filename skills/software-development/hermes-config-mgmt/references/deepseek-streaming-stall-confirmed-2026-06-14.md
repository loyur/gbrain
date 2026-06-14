# DeepSeek Streaming Stall — 根因确认与修复（2026-06-14）

## 背景

cron-heal-watcher（job_id: `4ea7577b-fdc6-4592-9a13-91c6a80fbdcc`）每 6 小时执行一次的健康巡检任务，自 2026-06-13 凌晨起连续失败：
- 06-14 06:15 — 成功（zai/glm-5.1 当时正常）
- 06-14 12:22 — ❌ Broken pipe
- 06-14 18:09 — ❌ Broken pipe

## 根因（精确到代码级）

**不是 pipe 基础设施问题，而是 DeepSeek `deepseek-v4-flash` 的 streaming 连接在长上下文场景下静默超时。**

### 故障链

| 步骤 | 事件 | 耗时 |
|------|------|------|
| 1 | `unicom-cloud/kimi-k2.6` → **429 rate limit** | 瞬时 |
| 2 | 回退 `zai/glm-5.1` → **401 Authentication Failed (token 过期)** | 瞬时 |
| 3 | 回退 `deepseek/deepseek-v4-flash` → **stream stale 180s → tcp_force_close → Broken pipe** | ~3min |
| 4 | 重试 2 次 → 同样 Broken pipe | +6min |
| 5 | 再次回退到 deepseek（不同 URL）→ 再 3 次 Broken pipe | +9min |
| **总计** | **3次fallback + 6次retry全部失败** | **~18min** |

### 关键日志证据（来自 errors.log 和 agent.log）

```
Stream stale for 180s (threshold 180s) — no chunks received.
model=deepseek-v4-flash context=~27,345 tokens. Killing connection.
```

```
Streaming failed before delivery: [Errno 32] Broken pipe
```

Hermes 内置的 `stale_stream_timeout=180s` 是硬编码值（不在此 repo 内）。当 DeepSeek 推理 >180s 无 chunk 输出时，连接被主动杀掉，Python 侧报 `Broken pipe`。

### 范围确认

全局日志中 `Stream stale for 180s` 出现 54 次，涉及多个 job，确认是 DeepSeek 侧问题而非单个 job 配置异常。

## 修复

### 问题 1：fallback 链有死链

`zai/glm-5.1` 的 API key 已过期（401），导致 fallback 无效，回弹到 DeepSeek 继续失败。

### 问题 2：DeepSeek 长上下文不稳定

DeepSeek streaming 在约 27K tokens 上下文时偶发静默中断（Provider 侧）。

### 落地修复

| 文件 | 旧值 | 新值 |
|------|------|------|
| `~/.hermes/config.yaml` (全局) | 已正确 — fallback_providers 第一个是 `minimax/MiniMax-M3` | 无需修改 |
| `~/.hermes/profiles/xuanwu/config.yaml` | `fallback_provider: deepseek`, `fallback_model: deepseek-v4-flash` | `fallback_provider: minimax`, `fallback_model: MiniMax-M3` |

### 修复后 fallback 链

1. `unicom-cloud/kimi-k2.6` → (429 时有)
2. **`minimax/MiniMax-M3`** ← 新的有效 fallback（1M 上下文窗口，无 stale stream 问题）
3. `deepseek/deepseek-v4-flash`（最后兜底）

## 与 2026-06-13 诊断的关系

2026-06-13 的诊断结论为"Provider 侧偶发中断"（见 `references/cron-broken-pipe-systemic-diagnosis.md`）。本文件提供了更精确的根因确认：

| 维度 | 2026-06-13 | 2026-06-14 |
|------|-----------|-----------|
| 根因 | "Provider 侧偶发中断" | DeepSeek streaming 长上下文静默超时 |
| fallback 问题 | 未发现 | zai/glm-5.1 401 过期（死链） |
| 修复 | 无（归因到偶发） | 换 minimax 做 fallback |
| 是否复发 | 预期可能复发 | 已确认复发，新修复预计阻断 |

## 建议

1. Hermes 内置 `stale_stream_timeout=180s` 是硬编码值，建议考虑增加至 300s 以适配 DeepSeek 偶发长延迟
2. 等下一调度窗口（06-15 00:00 CST）自然触发验证修复生效
