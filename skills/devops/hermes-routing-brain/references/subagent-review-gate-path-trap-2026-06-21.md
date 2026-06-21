# delegate_task subagent Review Gate 路径陷阱 (2026-06-21)

## 问题

Subagent（通过 delegate_task 派工）在本地 repo 根目录找 `scripts/review_gate.sh`，但实际在 `~/.hermes/scripts/review_gate.sh`。

## 症状

- Subagent 汇报 `No review gate script found` 或 `committed directly`
- 实际 review_gate 没跑过
- 主公问"review gate 跑了吗"才被发现

## 根因

- subagent 的 terminal 工作目录在 target repo（如 SupremeFormless）
- `scripts/` 不是 `~/.hermes/scripts/`，而是 repo 根下的 scripts/ 目录
- review_gate.sh 是 Hermes 基础设施脚本，不属于业务 repo

## 修法

派工 brief 中写 review gate 路径时**禁用**相对路径 `scripts/review_gate.sh`，必须写**绝对路径** `~/.hermes/scripts/review_gate.sh`。

## 派工前自检

brief 出现 `scripts/review_gate.sh` 未加全路径 → 改 `~/.hermes/scripts/review_gate.sh`

## 典型案例

2026-06-21 重构 stock_analysis 时，Task 1/3/5/6 的 subagent 因路径错未跑 review gate。
