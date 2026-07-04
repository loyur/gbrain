# 27B idle sleep → httpx stale connection（Broken pipe）

## 症状

27B idle sleep 导致长任务中后段 httpx stale connection。llama-server `--sleep-idle-seconds 300` 导致长任务中后段 httpx stale connection。prewarm 只保护第一跳，不保护后续模型调用。

当 27B 模型调用（llama-server 通过 httpx/aiohttp keep-alive）产生 `[Errno 32] Broken pipe`、httpx `ConnectionError`、或 `API call failed after N retries`：

- 这是 client-side keep-alive stale-connection 问题，不是模型/eval 失败
- 不应退出 0（视为 candidate failure）

## 根因

- llama-server 设置了 idle sleep（300s），但 httpx/aiohttp client 保持 keep-alive 连接
- 模型空闲 300s 后 server 侧关闭连接，client 侧不知道
- 下次请求时 client 尝试用已关闭的连接 → Broken pipe

## 修法/纪律

**27B Broken pipe retry-with-backoff**：

```bash
if [[ "$rc" -eq -9 || "$rc" -eq 137 ]] || echo "$stderr" | grep -qi "Broken pipe\|ConnectionError\|API call failed after"; then
  echo "[RETRY] Broken pipe, sleeping 30s then retrying once" >> "$run_log"
  sleep 30
  # retry the model call / evaluation step
fi
```

- **2 次连续 Broken pipe 失败** → 不放 candidate。Outcome `BLOCKED`，wiki record 写 `reason: 27B_broken_pipe_persistent`，不 commit
- 详见 `references/27b-broken-pipe-delegate-path.md`

## 涉及文件（已修复）

- SKILL.md §Patch Loop 步骤 8a — 已加 retry-with-backoff 段
- `references/27b-broken-pipe-delegate-path.md` — 完整诊断跨引
