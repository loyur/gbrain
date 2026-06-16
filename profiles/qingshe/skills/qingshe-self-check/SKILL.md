---
name: qingshe-self-check
description: >-
  青蛇自检门禁——借鉴 PerfCodeBench 四件套结构 + ICR 思想的 1 轮 self-critique。
  每任务 LLM 增量 ≤ +1，self-check 开销 ≤ 5 秒本地（不含 LLM 网络时间）。
  单 profile、单文件、零外部依赖。
triggers:
  - "self-check"
  - "自检"
  - "门禁"
  - "qingshe 回传前"
  - "DONE 前验证"
  - "self-critique"
---

# qingshe-self-check

> 青蛇任务回传 DONE 前的自我门禁。本地读 4 件套 → 调 1 次 LLM → 输出 verdict。

## 触发条件

- qingshe profile 任何任务在回传 DONE 前必须跑一次 self-check（gates.md 规则规定）。
- 其他 profile 可选使用，但 LLM 调用走 qingshe profile 默认 model。

## 四件套填写规范

任务开始时填写 baselines + intent；改动产生后填写 candidate；验证前填写 harness。

| 文件 | 路径 | 填写时机 | 必填 |
|---|---|---|---|
| `baseline.md` | `templates/baseline.md` | 任务开始时（git HEAD + 工作区状态 + 关键文件 hash） | 是 |
| `intent.md` | `templates/intent.md` | 任务开始时（用户意图 + 改动预期 + 验收标准） | 是 |
| `candidate.md` | `templates/candidate.md` | 改动完成后（candidate.diff + 改了什么 + 为什么） | 是 |
| `harness.md` | `templates/harness.md` | 验证前（fresh verification 命令序列 + 期望输出） | 是 |

### baseline.md
- 记录 `git rev-parse HEAD`（当前 commit）
- 记录 `git status --short`（工作区状态）
- 记录关键文件 hash（`shasum -a 256 <files>`）
- 记录任何 pre-existing 脏状态（已有未提交改动）

### intent.md
- 记录用户原始请求 / Brief 里的任务要点
- 写明本任务改动的预期效果
- 写明验收标准（可量化/可验证的条件）
- 写明禁止碰的文件/路径

### candidate.md
- 附 `candidate.diff`（`git diff` 或 `git diff --cached`）
- 列出改动的每个文件和摘要
- 对每个改动说明：为什么这么改、有没有替代方案、选当前方案的原因

### harness.md
- 写 fresh verification 命令序列（pip install? compile? test? run?）
- 写每个命令的期望输出或 exit_code
- 写回传前手动检查项

## verdict 输出格式

self-critique 脚本 `qingshe_self_critique.py` 输出 JSON：

```json
{
  "verdict": "PASS|PASS_WITH_NOTE|FAIL",
  "reasons": ["...", "..."],
  "risks": ["...", "..."]
}
```

| verdict | 含义 | 后续 |
|---|---|---|
| `PASS` | candidate.diff 完全符合 intent，无新增风险 | 可正常回传 DONE |
| `PASS_WITH_NOTE` | 基本符合但有注意事项/轻微风险 | 可回传 DONE，但需在回传中附 note |
| `FAIL` | candidate.diff 不符合 intent 或引入明显风险 | 必须回派 qingshe 重做一次（最多重试 1 次） |

## 与 review_gate 的边界

- **qingshe-self-check 是前置自检**：在 `scripts/review_gate.sh` 之前跑。跑完后把 verdict 附在回传中。
- **review_gate 是正式门禁**：跑 `scripts/review_gate.sh [--tier ...]`，做代码质量审查、路径边界检查、fresh verification 验证。
- 两个门禁各司其职：self-check 防方向错误 / 意图偏差；review_gate 防代码质量 / 路径越界 / 语法错误。
- self-check FAIL 不阻止 review_gate（review_gate 独立运行），但失败任务必须回派重做。
- self-check 脚本崩溃时 fail-open，输出 `PASS_WITH_NOTE` fallback，不阻塞门禁流程。

## 模板目录

`templates/` 下存放 4 个标准模板文件：`baseline.md`、`intent.md`、`candidate.md`、`harness.md`。
