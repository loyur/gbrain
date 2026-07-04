# Pitfall 目录

> 本目录归档 auto-evolution skill 在实战中发现的全部 Pitfall。
> 分类：#基础设施 / #流程 / #执行 / #治理

## 分类索引

### 🏗️ 基础设施（INFRA）

| 文件 | Pitfall | 状态 |
|------|---------|------|
| [infra-ollama-thinking.md](infra-ollama-thinking.md) | AE-21: qwen27b thinking → empty content | ⚠️ 需持续监控 |
| [infra-broken-pipe.md](infra-broken-pipe.md) | 27B idle sleep → httpx stale connection | ⚠️ 软约束 |
| [infra-crystallize-limit.md](infra-crystallize-limit.md) | AE-14: Crystallize ≤5 条限制 | ⚠️ CLI 硬限制 |
| [infra-glm-heredoc-blind.md](infra-glm-heredoc-blind.md) | AE-2: GLM-5.2 heredoc 盲区 | ⚠️ 模型限制 |

### 🔄 流程（PROCESS）

| 文件 | Pitfall | 状态 |
|------|---------|------|
| [process-review-gate.md](process-review-gate.md) | AE-2/3/4/6/7: review gate 故障/假阳性 | ✅ 大部分已代码修复 |
| [process-trace-collision.md](process-trace-collision.md) | AE-1: trace namespace 冲突 | ✅ 已修复（preflight archive） |

### ⚙️ 执行（EXECUTION）

| 文件 | Pitfall | 状态 |
|------|---------|------|
| [exec-mixed-commit.md](exec-mixed-commit.md) | AE-5/9/16/17: 27B 越界 & mixed commit | ⚠️ 纪律已完善 |
| [exec-dispatcher-hang.md](exec-dispatcher-hang.md) | dispatcher SIGKILL false positive 等 | ✅ 已修复 |

### 🏛️ 治理（GOVERNANCE）

| 文件 | Pitfall | 状态 |
|------|---------|------|
| [governance-timeliness.md](governance-timeliness.md) | AE-10/12/13/19: 时效铁律/no_commit/空 brief/interrupt 收口 | ✅ 已固化为纪律 |
