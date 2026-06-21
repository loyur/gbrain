---
name: baihu-self-check
description: >-
  白虎自检门禁——调用 baihu-self-check-impl 的 self-critique 脚本和 4 件套模板。
  每任务 LLM 增量 ≤ +1，self-check 开销 ≤ 5 秒本地（不含 LLM 网络时间）。
  极简适配，避免技能冗余。
triggers:
  - "self-check"
  - "自检"
  - "门禁"
  - "白虎 回传前"
  - "DONE 前验证"
  - "self-critique"
---

# baihu-self-check

> 白虎任务回传 DONE 前的自我门禁。调用本 profile 的 self-critique 脚本和 4 件套模板（原青蛇 qingshe-self-check 物理合并至 baihu-self-check-impl），仅通过 gates.md 规则 + profile-agnostic 调用实现。

## 规则

白虎所有任务在回传 DONE 前必须跑一次 self-critique，并附 verdict（gates.md 规则规定）。

## 使用方式

1. 任务开始时，在任务工作目录下创建 `baseline.md`、`intent.md`（参考 `profiles/baihu/skills/baihu-self-check-impl/templates/` 下的模板）。
2. 改动发生后填写 `candidate.md`（含 candidate.diff）。
3. 验证前填写 `harness.md`（fresh verification 命令序列）。
4. 跑 self-critique：

```bash
python3 profiles/baihu/skills/baihu-self-check-impl/scripts/baihu_self_critique.py \
    --work-dir <task_dir> \
    --output <task_dir>/self_critique_verdict.json
```

5. verdict（PASS / PASS_WITH_NOTE / FAIL）附在 DONE 回传中。
6. verdict=FAIL 时回派白虎重做一次（最多重试 1 次）；再次 FAIL 则升级朱雀。

## 与 review_gate 的边界

- **self-check 是前置自检**：在 `scripts/review_gate.sh` 之前跑。跑完后把 verdict 附在回传中。
- **review_gate 是正式门禁**：跑 `scripts/review_gate.sh [--tier ...]`，做代码质量审查、路径边界检查、fresh verification 验证。
- 两个门禁各司其职：self-check 防方向错误 / 意图偏差；review_gate 防代码质量 / 路径越界 / 语法错误。
- self-check FAIL 不阻止 review_gate，但失败任务必须回派重做。
- self-check 脚本崩溃时 fail-open，输出 `PASS_WITH_NOTE` fallback，不阻塞门禁流程。

## 模板参考

4 件套模板位于 `profiles/baihu/skills/baihu-self-check-impl/templates/`：

- `baseline.md` — 任务开始时记录 git HEAD、工作区状态、关键文件 hash
- `intent.md` — 用户意图、改动预期、验收标准、禁止路径
- `candidate.md` — candidate.diff、改动列表、方案理由
- `harness.md` — fresh verification 命令序列、期望输出、手动检查项
