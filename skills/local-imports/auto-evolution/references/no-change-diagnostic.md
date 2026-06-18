# no_change 不等于 auto-evolution 实际跑成功

`no_change` wiki record **可能由以下 3 种不同路径产生, 真伪必须鉴别**:

| 路径 | 含义 | 鉴别 |
|---|---|---|
| **A. 真正的 no_change** | qingshe 真跑了, 评估了所有候选, 没找到安全目标 | `qingshe_raw.log` 有完整 stdout + `trace_*.json` 文件存在 + `commits=none` + `no_commit_reason: no safe target found` |
| **B. dispatcher 早退 + qingshe 失败** (5:00 SIGKILL / 8:09 Broken pipe) | qingshe 实际**没跑**或 SDK 内部 hang, dispatcher 写 no_change wiki 凑数 | `qingshe_raw.log` 56 字节 "API call failed..." 或 0 字节; `trace_*.json` 文件**不存在**; LLM 服务端 log 时间窗 0 请求 |
| **C. dispatcher 补跑产物** (8:09 manual `cronjob run`) | 手动 run 不算 daily cron, wiki 是补跑产物 | `qingshe_raw.log` 写时间 vs cron 自然触发时间不一致 (pitfall 20: 手动 run 不更新 jobs.json last_run_at) |

**鉴别流程** (大象看到 no_change wiki 必跑):

1. `ls ~/.hermes/reports/agent_artifacts/<date>/trace_*.json 2>/dev/null` → 有 = 路径 A; 无 = 路径 B
2. `cat ~/.hermes/reports/agent_artifacts/<date>/qingshe_raw.log` → 完整 stdout = 路径 A; "API call failed" = 路径 B
3. `awk '/^<date>/' ~/.hermes/logs/llama/llama-27b.log` → 时间窗内有 chat 请求 = 路径 A; 0 请求 = 路径 B (LLM 端没触达, 客户端 SDK 病)
4. `ls -la ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/<date>.md` mtime 对比 cron 自然触发时间 → mtime ≈ 自然触发 = 路径 A; mtime ≈ 手动 run 时刻 = 路径 C

**反例信号** (踩坑清单):
- 看到 `no_change` wiki 就报主公 "auto-evolution 今日跑过了, 没事" → 错!可能是路径 B (qingshe 根本没跑)
- `no_change` 算 "今日任务完成" → 错!路径 B 实际是 0 真实产出, 0 评分, 0 候选
- 多次连续 no_change 没追根因 → 错!连续 2 次路径 B = 升级朱雀 (红线 5)

**关联**: `hermes-cron-ops` Pitfall 21 (Broken pipe 误判 LLM 后端) + Pitfall 22 (ps -o etime 误读) + Pitfall 20 (手动 cronjob run 不更新 jobs.json). 三者构成 "dispatcher 跑没跑" 的完整诊断链路.

auto-evolution dispatcher A-3 函数 `set -e` + `wait` 真 bug（2026-06-18 commit 15c998aa 引入，commit 86dd19b9 fix-up）：wait 必须在 set +e 期间，否则子进程任何非零 rc 触发 set -e 立即 exit，QINGSHE_OUTPUT/QINGSHE_EXIT 永不赋值，下游 parse/translate/wiki/raw_log 全部跳过——比修复前更糟。修法：wait 前后加 set +e / set -e 2 行（commit 86dd19b9 +2 -0）。完整 recipe + 4 修法变种见 `references/bash-set-e-wait-bug-2026-06-18.md`.

auto-evolution dispatcher fix-up commit 收口 SIGKILL 家族（2026-06-18 I-003 fix-up 6 次 SIGKILL 实战）：青龙 SIGKILL 3 次 + 朱雀 1 次 + 青蛇 1 次（27B 未启）+ 白虎 1 次（SIGKILL 前完成 commit 但 message 是 review_gate 默认 'chore: apply reviewed changes' 而非预期 fix-up message）。**SIGKILL 阻断 commit 写入 ≠ 失败**——`git status` M 状态证明 diff 已落，只需 commit 收口。收口路径：白虎（主公授权）> 青蛇（27B 健康时）> 青龙（fallback glm-5.2/deepseek）> 大象违规（最后兜底）。白虎 chat 默认 message 是 `chore: apply reviewed changes`（review_gate 脚本），brief 里要 `git commit -F msg_file` 强制指定 message。详见 hermes-cron-ops Pitfall 24。
