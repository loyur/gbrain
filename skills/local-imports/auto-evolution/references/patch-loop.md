# Patch Loop（补丁循环流程）

> 从 SKILL.md §Patch Loop 独立提取。
> 每组 candidate patch 的标准循环流程。

## Step 0：MANDATORY preflight

`scripts/review_gate.sh` 必须在任何 write 之前是 functionality 可用的。

- 跑 `bash scripts/review_gate.sh --tier low --uncommitted` 对 NO-OP diff 验证 gate 可完成
- 如果 FAIL：STOP，不要继续。不应用任何 patch。Escalate to 朱雀
- 如果 PASS：proceed to step 1
- **Exception**：test-only changes（allowed_files 全在 `tests/` 下）可用 reduced gate，但必须在 trace 中记录

## Steps 1-6：核心循环

1. **Name allowed files** — 在任何 write 前命名允许的 source 文件
2. **Snapshot** — 快照那些文件或记录精确的 preimage hash
3. **Baseline** — 跑 baseline 或 repro，追加 metric
4. **Hypothesis** — 用 27B tier 产生一个 candidate hypothesis
5. **Apply** — 只应用一个小 patch
6. **Rerun** — 跑相同的 eval 或 regression check

## Step 7：Structured Evaluation（三段评测）

用三阶段判断 candidate，不是单一眼估数字：

| Stage | Question | Fail action |
|---|---|---|
| `quick_validate` | Did the skill trigger? Output has required format/fields? | Discard candidate |
| `grader` | Does output satisfy target's rule checks? | Discard candidate |
| `comparator` | Is candidate strictly better than baseline on same metric/repro? | Restore snapshot, record discard |

记录哪个 stage 决定了结果，以及为什么，在 trace 中。

## Steps 8-11：收口

8. **Keep** — 仅当 comparator decision 是 `keep`（metric 严格改进或 repro 修复）
9. **Restore** — 任何 stage 失败 → restore snapshot + 写 discard trace（与 keep trace 同等重要）
10. **Broken pipe retry** — 27B Broken pipe 不是 candidate failure，retry once with backoff（sleep 30s）。2 次连续失败 → BLOCKED，不 commit
11. **Write trace** — `~/.hermes/reports/agent_artifacts/<date>/trace_<NN>.json`。没有 trace 文件 = round 未完成
12. **Fresh verification + gate** — `scripts/review_gate.sh --uncommitted`。medium-high risk 设 `REVIEW_TIER=high`
13. **时效铁律** — Subagent 回执 1 turn 内 review_gate + auto-commit + trace + wiki。不堆

## 参考

- Structured Evaluation: SKILL.md §Structured Evaluation 段
- Execution Trace: `references/trace-schema.md`
- Review Gate Playbook: `references/review-gate-outage-playbook.md`
- 27B Broken Pipe: `references/27b-broken-pipe-delegate-path.md`
