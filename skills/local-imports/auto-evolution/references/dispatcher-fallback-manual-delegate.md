# Dispatcher Pipeline Fallback: 直接从大象派 delegate_task

当 cron dispatcher → qingshe 管道因 Broken pipe / 27B 离线 / 超时而不可用时，**可以从主会话（大象）直接通过 `delegate_task` 执行 auto-evolution 手动轮次**。此模式已在 2026-06-18 三圈手动优化中验证通过。

## 何时使用

| 条件 | 说明 | 是否适合 fallback |
|---|---|---|
| dispatch 报 `[Errno 32] Broken pipe` | SDK aiohttp 死连接，LLM 后端可能健康 | ✅ |
| 27B 模型服务不在运行 | `curl :11434/v1/models` 失败 | ✅ 先修 27B |
| dispatcher 超时（600s） | qingshe 子进程跑满超时 | ✅ |
| 主公直接要求手动跑 | "跑三遍"、"手动跑一次" | ✅ |
| cron 自然触发成功 | 无需 fallback | ❌ |

## 前置条件

1. **27B 模型服务在运行**（`curl -sf --max-time 3 http://127.0.0.1:11434/v1/models` 返回模型列表）
   - 启动：Ollama.app 开机自启（常驻），模型按需加载/卸载
   - 首次加载时间：60-120s（17GB MTP 模型，Ollama 懒加载到内存）
2. **当前会话有 `delegate_task` 工具**（本会话模式都有）
3. **工作目录在 `~/.hermes/`**

## delegate_task 模板

```python
delegate_task(
    context="Today is YYYY-MM-DD HH:MM Asia/Shanghai (...day/optimization/bugfix).\n"
            "27B model at http://127.0.0.1:11434/v1 is running (verified).\n"
            "Working dir: ~/.hermes/\n"
            "Previous rounds: <list prior commits/targets if multi-round>\n"
            "IMPORTANT: Ollama lazy-loads the qwen27b model on first request. "
            "The first API call after idle may take 60-120s to load; budget for it.",
    goal="按 auto-evolution 合约执行本轮手动优化（manual_single/multi_round 模式），\n"
         "日期 YYYY-MM-DD。\n"
         "## 任务\n"
         "1. 读 skills/local-imports/auto-evolution/SKILL.md\n"
         "2. 选一个安全目标（偶数日优化/奇数日修错）\n"
         "3. 三段评测（quick_validate → grader → comparator）\n"
         "4. fresh verification + scripts/review_gate.sh\n"
         "5. 写 trace 到 ~/.hermes/reports/agent_artifacts/YYYY-MM-DD/trace_<NN>.json\n"
         "6. 写 wiki record 到 .hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md\n"
         "7. 更新 index.md\n"
         "## 边界\n"
         "- 禁止 provider/key/权限/交易/删除/迁移/重启/系统 crontab\n"
         "- 落地门禁：scripts/review_gate.sh --uncommitted\n"
         "- 禁止 wiki/memory/runtime record 放入 CODEX_REVIEW_PATHS\n"
         "- runtime memory 不 commit\n"
         "## 输出\n"
         "- 终态 DONE / BLOCKED / NO_CHANGE\n"
         "- 目标摘要 + 三段评测结果\n"
         "- trace 路径\n"
         "- commit hash 或 no_commit_reason",
    toolsets=["terminal", "file", "search"]
)
```

## 多轮（manual_multi_round）模式

每轮一个独立目标，独立 commit，独立 trace 文件，最后合并到一个 wiki record：

- Round 1 → trace_01.json, commit A
- Round 2 → trace_02.json, commit B (不同目标)
- Round 3 → trace_03.json, commit C (不同的新目标)

每轮 brief 的 context 中带上「上轮已做的目标」避免重复。

## 2026-06-18 实战验证

3 轮全部成功：

| 轮次 | 目标 | commit | 耗时 |
|---|---|---|---|
| 1 | SKILL.md token reduction (5966→4936) | `298b69ea` | ~3min |
| 2 | rules/gates.md self-check dedup (32→26行) | `e67d0d2a` | ~4min |
| 3 | rules/routing.md redundant section trim (6→2行) | `a0a426c9` | ~2min |

## 场景二：dispatcher 执行成功但后处理失败

这是比「dispatcher 完全不可用」更常见的模式：**qingshe 执行成功（产生了 commits + traces），但 dispatcher 脚本的 post-processing（baihu 翻译步骤）因 27B Broken pipe 超时**。

### 诊断

| 信号 | 含义 |
|---|---|
| `qingshe_raw.log` 无更新（仍停留在旧的 `API call failed`） | dispatcher 后处理未能写入 raw log |
| `trace_<NN>.json` 文件存在且时间戳新 | ✅ qingshe 真实执行成功 |
| `git log` 有新 commit | ✅ 优化/修错已落地 |
| `brief.md` 未更新（mtime 旧） | post-processing 跳过 brief 写入 |
| wiki 文件存在但只有 qingshe 写入的部分 | post-processing 跳过翻译 |

### 修复：直接派 qingshe（2026-06-18 实战验证）

比 `delegate_task` 更简单——直接调用 qingshe profile 的 Hermes CLI，跳过 dispatcher 包装：

```bash
# 1. 写 brief 文件
cat > /tmp/ae_brief.md << 'EOF'
... auto-evolution brief ...
EOF

# 2. 直接派 qingshe
cd ~/.hermes && HERMES_PROFILE=qingshe hermes --cli --yolo -z "$(cat /tmp/ae_brief.md)"
```

**优势**：
- 不经过 dispatcher 的翻译后处理（baihu → 27B Broken pipe 源）
- qingshe 仍用 27B 执行（profile config 不变）
- 产出正常：trace + wiki + commit + gate
- 耗时可控：每轮 ~2-5min

### 证据链检查（确认 dispatcher 是否真执行了）

dispatcher 超时后，先查证据再决定重跑：

```bash
# 1. 查新 trace
ls -lat ~/.hermes/reports/agent_artifacts/$(TZ=Asia/Shanghai date +%Y-%m-%d)/trace_*.json

# 2. 查新 commit
cd ~/.hermes && git log --oneline -5

# 3. 查 wiki 记录
cat ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/$(TZ=Asia/Shanghai date +%Y-%m-%d).md
```

有 trace + commit = 已成功，无需重跑。无 trace 且无 commit = 重跑（走 delegate_task 或直接派 qingshe）。

## 陷阱

1. **Broken pipe 仍可能发生**：即使 27B 在线，qingshe profile 的 `provider: custom` + aiohttp keep-alive 死连接可能导致 Broken pipe。`delegate_task` 不经过 qingshe profile，走当前会话模型，规避此问题。
2. **27B idle sleep**：`--sleep-idle-seconds 300` 导致 5min 空闲后断连。delegate_task 的 subagent 需在每次重大 API 调用前发 warmup ping。
3. **不要和 cron 同时跑**：手动多轮和 cron 自然触发可能冲突。补跑前先确认 cron 已完成或跳过。
4. **目标去重**：多轮时需在上轮 context 中标记已做目标，避免重复。
5. **dispatcher 超时 ≠ qingshe 失败**：先检查 trace/commit 证据再决定重跑。2026-06-18 实战：dispatcher 两次 600s 超时，但 qingshe 实际完成了 4 轮优化（4 commit）。见 §证据链检查。
6. **禁止 marker-only 判 SIGKILL**（硬规则）：0 字节 `.start` marker 不是 SIGKILL 的充分证据——`: > "$RUN_MARKER"` 本来就创建 0 字节文件。判 SIGKILL 必须满足三者之一：(a) cron output 明确 rc -9/137；(b) launchd 日志中 hermes/qingshe/auto_evolution `exited due to SIGKILL`；(c) status timeout + qpid dead + 无 trace/commit。dispatcher 自 2026-06-20 起写 `${RUN_ID}.status.json` runtime artifact，应优先读 status phase 链做存活判定。

## 历史参考（合并自 2026-06-13-tool-gap-fallback.md，已下线）

以下保留精华：

### Write-then-readback 模式

在 tool-gap 模式（无 delegate_task/terminal）中，write_file + read_file 必须在同一 turn 执行。2026-06-13/14 的 wiki record 虽然报告成功但文件在 disk 找不到——write_file 返回值不可单独信任。

### Path classification trap（wiki 路径两种根歧义）

skills/rainevo/memory/MacClaw/ai/compiled/自动进化/YYYY-MM-DD.md 如果从 hermes-agent/ 源 repo 根判断而非 .hermes 根判断，会被错误地 git tracked 并 commit。2026-06-11/12 两天 wiki record 被 commited in 3d36729 就是此 trap 触发。

### 对 dispatcher fallback 的增强

- Tool-gap 会话（2026-06-13/14/15 三次连续 blocked）：当当前会话缺少至少一个执行工具（delegate_task/terminal/cronjob/Kanban），必须走 write-only 模式：出 Brief、写 wiki（blocked）、跳过执行。不要伪造 dispatch。
- 2026-06-15 rainevo MCP 自动恢复 → 6/13 bugfix candidate（HTTP 401）自然溶解。lesson：tool-gap 中也先 probe 可用的子系统（mcp_rainevo_whoami 是低成本 1-call 检查）再下结论。
