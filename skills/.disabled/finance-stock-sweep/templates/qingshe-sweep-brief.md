# Qingshe sweep 派工 Brief（27B tier）

## 上下文
- run_date: <YYYY-MM-DD>
- mode: manual_single（单轮 sweep）/ manual_multi_round（多轮）
- target: <sweep target>
- cumulative risk: <low / medium-low / medium-high>
- REVIEW_TIER: <low / medium-low / high>
- 模型: 27B only
- working dir: /Users/loyuruan/.hermes
- 朱雀方案文档: <绝对路径>
- daily_cron trace 归档目录: <如有，写明>

## <Round N> 任务

**Goal**: <一句话说明本轮改什么>

**Allowed source files**:
- <path 1>: <允许原因>
- <path 2>: <允许原因>

**Do not modify**:
- wiki/memory/runtime（除 trace_NN.json/log）
- cron/jobs.json
- .env / auth.json / providers config

## Baseline 必跑（朱雀方案 §Baseline/repro）

```bash
cd /Users/loyuruan/.hermes
# 跑朱雀方案指定的 baseline 命令（如 pytest + 静态探针）
```

预期：[朱雀方案指定的 baseline 状态]

## Patch scope（朱雀方案 §Patch scope）

1. <改动 1 描述>
2. <改动 2 描述>
3. <改动 3 描述>

## Metric（朱雀方案 §Metric）
- <metric 1>: baseline → target
- <metric 2>: 不退化

## 三阶段评估（auto-evolution skill 标准）

### quick_validate
- only allowed files changed
- bash/python syntax OK
- 输出格式完整

### grader
- <rule check 1>: passed
- <rule check 2>: passed
- existing tests + new tests 全 pass

### comparator
- baseline <metric>: <value>
- candidate <metric>: <value>
- decision: keep | restore

## Patch 流程
1. preimage hash
2. baseline pytest + 静态探针
3. 改 allowed files
4. patch-after pytest + 静态探针
5. 写 trace_NN.json + trace_NN.log

## Review gate（必须自己跑）
```bash
cd /Users/loyuruan/.hermes
bash -n <changed script if any>
<verification commands>
REVIEW_TIER=<tier> \
CODEX_REVIEW_PATHS='<comma-separated allowed paths>' \
CODEX_REVIEW_AUTO_COMMIT_PATHS='<same as REVIEW_PATHS>' \
CODEX_REVIEW_AUTO_COMMIT_MESSAGE='<commit message>' \
bash scripts/review_gate.sh --uncommitted
```

## 完成后必报
1. commit hash（或 no_commit_reason）
2. pytest 最终结果（≥N/N pass）
3. 静态 probe 输出（run-scoped marker 存在？）
4. trace_NN.json 路径
5. 改了什么（diff 摘要）
6. quick_validate / grader / comparator 各自 verdict
7. 是否需要 escalate

## 边界
- 不动 excluded 高后果
- 不写 wiki entry（5 轮跑完才写）
- 改 dispatcher.sh 范围严格按 brief

## Rollback
```bash
cd /Users/loyuruan/.hermes
git checkout -- <allowed files>
```

## Trace 文件 schema
写到 /Users/loyuruan/.hermes/reports/agent_artifacts/<date>/trace_NN.json
- run_date, round=NN, mode, target, risk_tier, model_tier=27B
- baseline: {command, verdict, metric_value}
- candidate: {diff_summary, files, preimage_hashes}
- after: {command, verdict, metric_value}
- evaluation: {quick_validate, grader, comparator}
- decision: keep | restore | blocked
- commit_hash 或 no_commit_reason
- raw_output_log: trace_NN.log