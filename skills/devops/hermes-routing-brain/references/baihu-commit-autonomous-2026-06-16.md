# 白虎自驱 commit 边界 + 实战案例（2026-06-16）

> 本 reference 配套 `SKILL.md` §"Pitfall 49：白虎审查范围内白虎自驱 commit 闭环"。记录白虎自驱 commit 的边界、实战案例、大象派 Brief 模板，以及 v1.8.0 主公精简 2 件套后的"角色汇报"标准格式。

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
     e. auto commit 后跑 2 件套 + path 抽查（2026-06-16 主公精简版——原 4 件套 a/b/c/d 由角色汇报覆盖，只剩 path 抽查；详见 SKILL.md §"派工后 fresh verification 2 件套"）

4. 白虎向大象回传（角色汇报：commit hash + 主题 + 文件数 + tier + verdict）
   - N 个 commit 的 hash + 主题 + 文件数 + tier + verdict
   - 任何 WARN / FAIL 显式列出

5. 大象 2 件套验证 + 状态行汇报主公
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

## 4. 实战案例 4：白虎全链自驱（调研 + 实施 + 自检自修 + commit）—— 首次"自检自修"完整闭环

**背景**（主公 2026-06-16 16:30 指令）："在 auto_evolution 流程最后编入 WIKI 的时候，额外加一遍中文翻译"。

**白虎全链**（自驱 = 不转大象）：

| 阶段 | 白虎动作 | 输出 |
|---|---|---|
| **调研** | 查 `auto_evolution_dispatcher.sh` + `local-imports/auto-evolution/` + 朱雀 profile SOUL + 编译产物样本 | 报告 `/tmp/baihu_auto_evolution_chinese_2026_06_16_v2.md`（248 行）含白虎建议（路径 A + 摘要）+ 3 路径对比表 + 最小 diff 草案 |
| **派单**（白虎 → 白虎自派 v2 brief） | 大象按朱雀建议派白虎**自驱实施**（brief 复用调研结论 + diff 草案） | `proc_335b1669af4e` 后台跑 |
| **实施** | `patch` 工具按 diff 草案改 `auto_evolution_dispatcher.sh`（line 130-140 翻译步骤 + wiki 模板追加 `## 中文摘要`） | dispatcher.sh +11/-1 |
| **自检** | 白虎 review_gate 后**自检发现笔误**：wiki 模板 `|- follow_up_risks: none` 多了一个 `|`（patch 应用时引入） | 笔误 1 行 |
| **自修** | 白虎**自驱 commit follow-up** 修复笔误：`|-` → `-` | dispatcher.sh +1/-1 |
| **回传** | 给大象 2 个 commit hash + 主题 + tier + verdict | 大象 2 件套验证零漂移 |

**commit 链**（白虎自驱，零转大象）：
```
2a2115b feat(cron): auto_evolution dispatcher 加中文翻译步骤（白虎方案落地）  [主 commit]
4e9932e fix(cron): dispatcher wiki 模板修复多余管道符                              [白虎自检自修]
```

**关键创新**：
- 白虎首次**自检发现自己的实施笔误**（不是大象或 review_gate 发现的）
- 白虎**自驱 commit follow-up 修复**（不依赖大象派新工单）
- 这是"白虎自驱"模式从"审查+commit"扩展到"审查+实施+commit+自修"全链自驱

**与"违规示范"对比**：
- 案例 3 违规：大象跑 review_gate + commit 业务改动
- 案例 4 自驱：白虎跑 review_gate + commit + 自检自修业务改动（白虎合规，因为业务改动白虎是作者+审查者+commit 主体）

## 5. 实战案例 5：白虎自驱补全 reference + SKILL.md 引用同步

**背景**（Pitfall 49 落地后）：白虎按 Pitfall 49 + gates.md 80/95/96 铁律，需要 Pitfall 49 的配套 reference 才能让下次大象派工时有模板可依。

**白虎自驱**：
1. 创建 `references/baihu-commit-autonomous-2026-06-16.md`（136 行）—— §1-6 边界速查 + 5 步闭环 + 案例 3 + Brief 模板 + 错误模式 + 关联
2. 修改 `routing-brain/SKILL.md`"按需引用"表新增 1 行指向新 reference
3. 升级 `skills/devops/hermes-self-rules-mutation/SKILL.md` v1.1.0→v1.2.0 + 加 P11（AGENTS.md 改一处必须同步 N 处）+ P12（memory replace > add）+ 验证清单补 2 项
4. **3 改动按主题拆 N commit + 自驱 review_gate + 自驱 commit**：
   - commit `230c13c` feat(routing): Pitfall 49 配套 reference 落地（白虎自驱补全）
   - commit `1b33724` feat(skills): hermes-self-rules-mutation v1.2.0 加 P11 AGENTS.md 同步 N 处 + P12 memory replace>add

**关键模式**：白虎自驱补全 reference 时，**必须同步改 SKILL.md "按需引用"表**——reference 和 SKILL.md 是配套出现的，不更新 SKILL.md 的引用，reference 就是孤儿。

## 6. 实战案例 6：白虎自驱跨 skill meta-rule 升级（hermes-self-rules-mutation v1.2.0）

见上 §5 的 `1b33724` commit。白虎作为**非大象的 profile**修改了 `hermes-self-rules-mutation/SKILL.md`（meta-rule skill）——这是按 gates.md 80+95 允许的（"白虎可修复其审查过程中发现的局部、低风险问题"），因为：

- 白虎"审查范围" = Pitfall 48/49 落地时的 meta-rule 强化需求
- 白虎"修复" = 把 meta-rule skill v1.1.0 升级到 v1.2.0（流程优化型 pitfall，不降低安全）
- 低风险 = tier=medium，纯文档增量

**禁区（白虎不自驱的范围）**：
- **大象元规则变更（AGENTS.md / rules/*.md / skills/devops/hermes-routing-brain SKILL.md / SOUL.md）→ 大象按 gates.md 第 96 行收口 commit**（白虎不自驱大象元规则）
- **高后果改动**（SQL、删除、凭据、对外发送、实盘）→ 不由白虎承接（gates.md 80）
- **`cron/jobs.json` runtime 字段** → 永远不 commit（memory 铁律）

## 7. 大象派白虎一并审查 Brief 模板

```markdown
## 派工 — 白虎 baihu

### 任务
仓库遗留 N 主题改动待补提交（含 1 个 runtime 噪声不提交）。
白虎对 N 主题一并做内容审查（不是自动 review_gate），给每主题独立 verdict（PASS / FAIL / WARN）。

**重要**：本任务是白虎人工审查 + **白虎自驱 commit 闭环**（不转大象）。
白虎审查 PASS 后**白虎自己**跑 review_gate（CODEX_REVIEW_PATHS + CODEX_REVIEW_AUTO_COMMIT_PATHS 限定 pathspec）+ commit + 2 件套。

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
6. auto commit 后跑 2 件套 path 抽查：
   - git show <sha> --name-only --format=（path 对账）
   - 声明文件 = 实际清单，零漂移

### 白虎向大象回传（角色汇报）
- N 个 commit 的 hash + 主题 + 文件数 + tier + verdict
- WARN / FAIL 显式列出（即使不阻塞）
- 任何 commit 阻塞 → flag 大象
```

## 8. 角色汇报标准格式（v1.8.0 主公精简）

白虎向大象回传时（替代原"4 件套"的 a/b/c/d 项），按以下格式（与 `SKILL.md` §"派工后 fresh verification 2 件套" + 件套 1 一致）：

```
白虎自驱 commit 链：
| # | hash | 主题 | 文件 | tier | verdict |
|---|------|------|------|------|---------|
| 1 | xxxx  | <主题 A> | <N files +X/-Y> | <low/medium/high> | <PASS/FAIL/WARN> |
| 2 | xxxx  | <主题 B> | <N files +X/-Y> | <low/medium/high> | <PASS/FAIL/WARN> |

WARN/FAIL 清单（如有）：<列出所有不通过项>
根因（如有）：<stderr_tail 摘录或 self-check 发现>
补救（自检自修）：<follow-up commit hash + 简述>
```

大象收到后**只**跑件套 2（path 抽查 ~10 秒）+ 状态行汇报主公；**不**重跑 review_gate / **不** amend 白虎 commit / **不** commit 业务改动。

## 9. 常见错误模式

| 错误模式 | 修法 |
|---|---|
| 白虎审查 PASS 后大象再跑 review_gate + commit | 改派白虎自驱；大象只验证 2 件套 + 状态行 |
| 大象 commit message 用 `feat(skills):` 但 author 仍是大象 profile | 应改派白虎 commit（author=白虎 profile） |
| `git add -A` 顺手 commit cron/jobs.json runtime 噪声 | 永远明确列出 paths，pathspec 限定 |
| 缺 CODEX_REVIEW_AUTO_COMMIT_PATHS 限定导致审查后 commit 范围漂移 | 永远 PATHS 和 AUTO_COMMIT_PATHS 同步限定 |
| 白虎审查完未跑 review_gate 直接 commit | 白虎必须跑 review_gate 后再 commit |
| 白虎审查完未跑 2 件套 path 抽查（v1.8.0 精简版） | commit 后必跑 path 抽查（防越界 commit） |
| 白虎实施笔误未自检自修就回传大象 | 白虎必须自检 + 自修 follow-up commit（参考实战案例 4：2a2115b 主 commit + 4e9932e 自检自修） |
| 白虎创建 reference 但没改 SKILL.md "按需引用"表 | 白虎自驱补全 reference 必须同步 SKILL.md 引用表（参考实战案例 5：230c13c 同步 1 行） |
| 大象派白虎实施但 brief 没引用 Pitfall 49 | brief 应明确"白虎自驱实施 + 自驱 commit 闭环"+ "不转大象"（Pitfall 49 铁律） |

## 10. 关联

- `SKILL.md` §"Pitfall 48" — 仓库遗留 M + runtime 噪声收口模式（已被本 reference 强化）
- `SKILL.md` §"Pitfall 49" — 白虎审查+commit 自驱闭环铁律（本 reference 是其延伸）
- `SKILL.md` §"Pitfall 50" — 白虎自驱实施（auto_evolution 中文翻译调研+实施+自检自修全链，案例 4 配套）
- `SKILL.md` §"Pitfall 51" — 派工后越界 commit 派工隔离诊断（白虎自驱 vs 并行 dispatcher 合法派工）
- `rules/gates.md` 第 80+95+96 行 — 白虎 commit 边界的规则源头
- `references/baihu-small-repair-pitfalls-2026-06-14.md` — 早期白虎小修 pitfall 归档（rescue / cleanup 模式早期版本）
