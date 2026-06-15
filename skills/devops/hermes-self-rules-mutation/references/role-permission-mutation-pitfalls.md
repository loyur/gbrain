# Role Permission Mutation — 3 次演化实战记录（2026-06-15）

朱雀权限在 2026-06-15 一天内被主公反转 3 次。本文档记录 commit 链 + 教训。

## 演化时间线

| # | 主公原话 | commit SHA | 关键变更 | 是否触发过 1 题反问？ |
|---|---|---|---|---|
| 1 | "提升朱雀权限，朱雀也可以执行任务和直接落地，而且其他角色连错两次就必须升级到朱雀兜底处理" | `c8e2a6e` | 朱雀可执行 + 2 次失败兜底；高后果仍走"朱雀方案→青龙云端+主公确认" | ❌ 直接落地 |
| 2 | "朱雀是全权限" | `780ee92` | 拆旧高后果通道；朱雀=顶级模型+全权限直接执行（含 SQL/迁移/凭证/删除/重启/对外发送/实盘/高后果 cron/commit） | ❌ 直接落地——**本该反问"是否含凭证/实盘"** |
| 3 | "朱雀不主动执行任务，只有当我亲自指派或其他角色连续2次失败才升级到朱雀接手处理" | `2c31b46` | 撤销"全权限主动"；朱雀=不主动+触发条件（主公指派 OR 2 次失败升级）+触发后全权 | ❌ 直接落地 |

## 教训（按重要性）

### T1 — 第 2 次该反问没反问，浪费 1 次 commit

第 2 次"朱雀全权限"在 4 类边界（代码/cron/删除/重启/对外发送 vs SQL/迁移/凭证 vs 实盘）下语义完全不同：
- 字面"全"=含凭证/实盘 = 不可逆风险
- 主公本意可能=含代码/删除/重启，不含凭证/实盘

大象**反问 1 题 3 选项**就能让主公明确边界——主公明确后第 3 次反转可能就不会发生。

**修正**：以后主公给"全权限/完全放权/直接动手"类短语时，**先反问边界**（3-4 个选项覆盖最可能语义），不直接落地。

### T2 — 单一判断粒度太粗，导致反复反转

第 1 次 + 第 2 次都用"是否执行" 二元判断：
- 第 1 次：朱雀=可执行
- 第 2 次：朱雀=全权限

第 3 次主公把"执行" 拆成"触发条件" + "执行范围" 两个独立维度——这才是稳定的语义。

**正确模式**（朱雀最终落地）：
```
朱雀 = 默认不主动执行
触发条件 = (主公亲自指派) OR (其他角色连续 2 次失败升级)
触发后执行范围 = 全权限（含高后果）
```

**修法**：写规则时**用三层独立维度**（默认行为 / 触发条件 / 触发后范围），不要用"是否 X"二元判断。

### T3 — 跨文件同步 5-6 个文件是常态

主公改 1 条规则必须同步：
- `AGENTS.md`（主索引 + 流程红线）
- `rules/roles.md`（角色定义真相源）
- `rules/routing.md`（派工规则）
- `profiles/zhuque/SOUL.md`（朱雀自己 SOUL，.gitignore）
- `skills/devops/hermes-routing-brain/SKILL.md`（派工决策 skill）
- `skills/devops/hermes-multi-role-system/SKILL.md`（多角色体系 skill）

只改 1 处 = 路由决策框架 vs 角色定义 vs profile SOUL 不一致 → 派工时串位。

**修法**：派工 brief 第一段就**列改动文件清单**（避免漏改）；改完后**全文 grep 旧版本关键短语** 0 匹配。

### T4 — commit 后被 race condition 静默 reset

第 1 次 commit `9653847` 落地后**被某次 race condition 的 reset 撤销**（reflog 看到 `reset: moving to HEAD~1`）——重 commit `c8e2a6e` 才生效。

**修法**：commit 后**立即 `git log -1` 验真**；如未生效，重 commit。

### T5 — 仓库路径歧义

memory 写"hermes-agent 仓库（/Users/loyuruan/hermes-agent）"——**错的/过时的**。

- **实际工作仓库**：`/Users/loyuruan/.hermes/`（主公配置 = AGENTS.md / rules/ / profiles/ / skills/）
- **不是** `/Users/loyuruan/hermes-agent/`（upstream 开源项目，AGENTS.md 是 Contribution Rubric 模板）

**修法**：patch 工具用绝对路径 `/Users/loyuruan/.hermes/...` 改文件（不依赖 cwd），commit 时 `cd /Users/loyuruan/.hermes && git ...`——避开路径歧义。

## 未来预防

- 主公给"全权限/完全放权/直接动手"类短语 → **先反问边界**（1 题 3 选项覆盖最可能语义）
- 写规则用三层维度（默认行为 / 触发条件 / 触发后范围）——避免主公反复反转
- 派工 brief 第一段**显式列改动文件清单**（5-6 个文件）
- commit 后**立即 `git log -1` 验真**（防止 race condition reset）
- 改后**全文 grep 旧版本关键短语**——0 匹配才算改完
- profiles/<x>/SOUL.md 改了但**不**入 commit（.gitignore）——commit msg 显式提及 "profiles/zhuque/SOUL.md 同步（.gitignore）"
