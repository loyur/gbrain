# 白虎自驱 commit 边界 + 实战案例（2026-06-16）

> 本 reference 配套 `SKILL.md` §"Pitfall 49：白虎审查范围内白虎自驱 commit 闭环"。记录白虎自驱 commit 的边界、实战案例和大象派 Brief 模板。

## 1. 边界速查（gates.md 第 80+95+96 行）

| 改动类型 | 谁 commit | 依据 |
|---|---|---|
| 白虎审查范围内低风险改动（如遗留 skill 文档增量、cleanup、rescue 模式收口） | **白虎自驱** | gates.md 80：白虎可修复审查发现的局部、低风险问题并 commit |
| 高后果改动（SQL、删除、凭据、对外发送、实盘） | 不由白虎承接，回朱雀方案或青龙执行 | gates.md 80 |
| 业务改动（其他角色 skill / 业务代码）由大象 commit | **违规** | gates.md 96：大象不提交业务改动 |
| 大象自身元规则变更（AGENTS.md / rules/*.md / SKILL.md / SOUL.md） | 大象按 gates.md 96 可收口 commit | gates.md 96 |
| `cron/jobs.json` runtime 字段（next_run_at / last_run_at / last_status / state） | **永远不 commit** | memory 铁律 |

## 2. 白虎自驱 commit 闭环流程（5 步）

```
1. 预分类 (大象派工前做)
   - git status --short 看遗留 M / ??
   - git diff cron/jobs.json 确认是否只是 runtime 字段
   - 按主题归属分组（cron-health-watcher / wiki-content-management / ...）

2. 派白虎一并审查 (大象派工)
   - 1 个 Brief 涵盖 N 主题
   - 要求白虎给 N 主题各独立 verdict (PASS / FAIL / WARN)
   - 明确"白虎审查范围内白虎自驱 commit"，不转大象

3. 白虎审查 + 自驱 commit
   - 对每个主题：
     a. git add <files> (明确列出，不 add -A)
     b. CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定 pathspec
     c. REVIEW_TIER 按风险：文档增量 low / meta-rule medium
     d. bash scripts/review_gate.sh --tier <tier>
     e. auto commit 后跑 4 件套 + path 对账

4. 白虎向大象回传
   - N 个 commit 的 hash + 主题 + 文件数 + tier + verdict
   - 任何 WARN / FAIL 显式列出

5. 大象 4 件套验证 + 状态行汇报主公
   - 大象不重跑 review_gate（白虎已跑过）
   - 大象不 amend / reword 白虎 commit
   - 大象不 commit 业务改动
```

## 3. 实战案例：2026-06-16 仓库遗留 3 主题收口

**背景**：4 级路由落地后，git status 有 6 处 M + 2 个 ??，分 3 主题 + 1 个 cron/jobs.json runtime 噪声。主公指令"让白虎一并审查，pass 就补提交"。

**主题清单**（白虎一并审查）：
| 主题 | 文件 | 性质 | 风险 |
|---|---|---|---|
| A: cron-health-watcher | 2 M + 2 ?? | 文档增量 + 2 新 reference（encoding utf8 + no_agent subprocess orphan pgrp） | low |
| B: wiki-content-management | 2 M | 审计改 informational-only 事后纠正 + 路由三档化未完成标记 | low |
| C: hermes-self-rules-mutation | 1 M | v1.0.0→v1.1.0 + P9 path 对账 + P10 落地点清单 pitfall | medium |
| cron/jobs.json | 1 M | runtime 噪声（next_run_at / last_run_at） | **不 commit** |

**白虎 verdict**（实际派工结果）：
- A: PASS ✅
- B: WARN（行号引用脆弱 + TODO 缺乏追踪，不阻塞提交）
- C: PASS ✅

**白虎自驱 commit 链**（正确流程）：
```
<baihu> 7c228f6 feat(skills): cron-health-watcher 加 no_agent 嵌套超时 pitfall + 多 error job 判定矩阵 (4 files +358/-7, tier=low)
<baihu> 155a9b8 docs(skills): wiki-content-management 审计改 informational-only 事后纠正 (2 files +47/-7, tier=low)
<baihu> 751f770 feat(skills): hermes-self-rules-mutation v1.1.0 加 P9 path 对账 + P10 落地点清单 pitfall (1 file +65/-2, tier=medium)
```

**违规示范**（主公 2026-06-16 16:05 纠正）：当时大象多转了一道，自己跑 review_gate + commit 3 个（违反 gates.md 96"大象不提交业务改动"）。未 revert（已落盘），但更新 Pitfall 48/49 强化规则避免重复违规。

## 4. 大象派白虎一并审查 Brief 模板

```markdown
## 派工 — 白虎 baihu

### 任务
仓库遗留 N 主题改动待补提交（含 1 个 runtime 噪声不提交）。
白虎对 N 主题一并做内容审查（不是自动 review_gate），给每主题独立 verdict（PASS / FAIL / WARN）。

**重要**：本任务是白虎人工审查 + **白虎自驱 commit 闭环**（不转大象）。
白虎审查 PASS 后**白虎自己**跑 review_gate（CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定 pathspec）+ commit + 4 件套。

### 角色与通道
- 角色：白虎 baihu
- 通道：审查 + 自驱 commit
- 载体：hermes --profile baihu --cli --yolo -z "<brief>"

### 边界
- **白虎可改动路径**（白虎审查 PASS 后自驱 commit）：
  - 主题 A：<paths>
  - 主题 B：<paths>
  - 主题 C：<paths>
- **白虎不改动路径**：
  - cron/jobs.json（runtime 噪声，**永远不 commit**）

### 各主题概要
- 主题 A：<文件 + 改动 + 风险 tier>
- 主题 B：<文件 + 改动 + 风险 tier>
- 主题 C：<文件 + 改动 + 风险 tier>

### 白虎自驱 commit 闭环步骤
1. 对每个主题跑 git diff --stat 确认改动范围
2. git add <该主题的具体文件>（明确列出，禁止 git add -A）
3. CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定 pathspec
4. REVIEW_TIER 按风险：文档增量 low / meta-rule medium
5. bash scripts/review_gate.sh --tier <tier>
6. auto commit 后跑 4 件套：
   - git log --oneline -1
   - git show <sha> --name-only --format=
   - git status --short
   - path 对账（声明文件 = git show --name-only 实际清单）

### 白虎向大象回传
- N 个 commit 的 hash + 主题 + 文件数 + tier + verdict
- WARN / FAIL 显式列出（即使不阻塞）
- 任何 commit 阻塞 → flag 大象
```

## 5. 常见错误模式

| 错误模式 | 修法 |
|---|---|
| 白虎审查 PASS 后大象再跑 review_gate + commit | 改派白虎自驱；大象只验证 4 件套 + 状态行 |
| 大象 commit message 用 `feat(skills):` 但 author 仍是大象 profile | 应改派白虎 commit（author=白虎 profile） |
| `git add -A` 顺手 commit cron/jobs.json runtime 噪声 | 永远明确列出 paths，pathspec 限定 |
| 缺 CODEX_REVIEW_AUTO_COMMIT_PATHS 限定导致审查后 commit 范围漂移 | 永远 PATHS 和 AUTO_COMMIT_PATHS 同步限定 |
| 白虎审查完未跑 review_gate 直接 commit | 白虎必须跑 review_gate 后再 commit |
| 白虎审查完未跑 4 件套 path 对账 | commit 后必跑 4 件套 |

## 6. 关联

- `SKILL.md` §"Pitfall 48" — 仓库遗留 M + runtime 噪声收口模式（已被本 reference 强化）
- `SKILL.md` §"Pitfall 49" — 白虎审查+commit 自驱闭环铁律（本 reference 是其延伸）
- `rules/gates.md` 第 80+95+96 行 — 白虎 commit 边界的规则源头
- `references/baihu-small-repair-pitfalls-2026-06-14.md` — 早期白虎小修 pitfall 归档（rescue / cleanup 模式早期版本）
