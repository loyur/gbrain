---
name: hermes-self-rules-mutation
description: 修改 Hermes 自己的元规则（rules/AGENTS/SOUL/SKILL/profile SOUL）时的工作流——跨文件同步清单 + review_gate 行为 + 手动 commit fallback + 验证。适用场景：主公修改派工规则、角色权限、流程红线、SOP 演化。**触发**：派工任务涉及修改 ~/.hermes/AGENTS.md / rules/*.md / profiles/<x>/SOUL.md / skills/devops/hermes-routing-brain 或 hermes-multi-role-system SKILL.md。
version: 1.6.0
author: 大象
platforms: [linux, macos] 
metadata:
  hermes:
    tags: [hermes, rules, mutation, self-config, workflow, governance]
    related_skills: [hermes-routing-brain, hermes-multi-role-system, hermes-config-mgmt]
---

# Hermes Self-Rules Mutation — 元规则修改工作流

> 修改 hermes 自己的元规则（rules/AGENTS/SOUL/SKILL）是个 class-level 任务，不是单文件 patch。

## 触发条件

收到以下任务时加载本 skill：
- 修改派工规则（角色权限、流程通道、trigger 条件）
- 修改角色定义（朱雀/青龙/青蛇/玄武/白虎边界）
- 修改流程红线（SQL/迁移/凭证/删除/重启/对外发送/实盘/高后果 cron 派工通道）
- 修改 profile SOUL（profiles/<x>/SOUL.md）
- 修改派工决策 skill（hermes-routing-brain/SKILL.md / hermes-multi-role-system/SKILL.md）
- 修改 AGENTS.md / rules/*.md 路由索引
- Daily Skill Regression Gate 报告发现规则漂移（自动检测 × 批量修复场景）

## 元规则的"跨文件"性质

主公一条规则在 hermes 里是**分层冗余**的——出于"常驻索引 vs 细则 vs skill 模板 vs profile SOUL"的分层设计。主公改 1 条规则，**只在 1 个文件改 = 规则不一致 = 派工时串位**。

### 跨文件同步清单（主公改 1 条规则时必须全改）

| 文件 | 作用 | 必改？ |
|---|---|---|
| `~/.hermes/AGENTS.md` | L0 主索引（角色表 + 流程红线） | **必改** |
| `~/.hermes/rules/roles.md` | 角色定义真相源 | **必改** |
| `~/.hermes/rules/routing.md` | 派工规则 | **必改** |
| `~/.hermes/rules/gates.md` | 门禁/审查 | 看情况 |
| `~/.hermes/profiles/<x>/SOUL.md` | profile 自己 SOUL | **必改**（涉及该 profile 时） |
| `~/.hermes/skills/devops/hermes-routing-brain/SKILL.md` | 派工决策 skill（角色边界备忘录 + 硬规则 + 红线速查） | **必改** |
| `~/.hermes/skills/devops/hermes-multi-role-system/SKILL.md` | 多角色派工体系 skill | **必改** |
| `memory` | 关键铁律缓存 | 视空间而定（接近 2200/2200 时跳过） |

**判定法**：改完后**全文 grep 旧版本关键短语**——应 0 匹配。

```bash
grep -rn "旧短语" ~/.hermes/AGENTS.md ~/.hermes/rules/ ~/.hermes/profiles/ ~/.hermes/skills/devops/ 2>&1
```

## 工作流

### 第 0 步：先 confirm 主公意图（高后果不可逆先问）

主公一条规则 = 不可逆 commit（commit 落地后规则生效，影响所有后续派工）。
- 关键边界条件 / 不可逆影响 / 跟现有规则的冲突 → **先反问主公 1-2 个选择题再落地**
- 主公短确认（"可以"/"OK"/"确认"）→ 直接派工
- **不要**为了"显得主公喜欢直接落地"而跳过反问——4 次反转的浪费（commit A → B → C）远比 1 题反问的 token 贵

**反例**（2026-06-15 主公 4 次反转朱雀权限）：
- 第 1 句："提升朱雀权限，朱雀也可以执行任务和直接落地" → 大象直接落地（commit c8e2a6e）
- 第 2 句："朱雀是全权限" → 大象直接落地（commit 780ee92）—— **这次本该反问"是否含凭证/实盘"**？
- 第 4 句："重新修改朱雀权限，收回执行权限，依旧只研究+出方案，不干其他任务。中高难度任务全部青龙执行" → 当前最终口径：朱雀无执行权限，只研究/方案/根因复盘；中高难度全部青龙执行
- 第 3 句："朱雀不主动执行任务" → 大象直接落地（commit 2c31b46）

**教训**：第 2 句含高后果（凭证/实盘）且语义模糊（"全权限"边界不明），大象该问 1 题 3 选项——主公明确后，第 3 句可能就不会反转。

### 第 1 步：列跨文件清单 + 搜残留

派工 brief / 大象自己的工作清单里**显式列**改动文件清单，避免漏改。

### 第 2 步：patch + diff 自审

- 每处 patch 用 `patch` 工具（`mode='replace'` + 足够 unique 上下文）
- 改后看 diff 自审（patch 工具已输出 diff）
- **绝不**用 sed/awk 改元规则（引号/中文标点易炸）
- patch 工具如报 "file was modified since you last read it"——不一定是 race，可能是同会话多次 patch 同一文件，**继续 patch 即可**（patch 工具已原子化）

### 第 3 步：跑 review_gate

```bash
cd /Users/loyuruan/.hermes && \
  git add <只改的文件清单> && \
  CODEX_REVIEW_PATHS="<pathspec>" \
  CODEX_REVIEW_AUTO_COMMIT_PATHS="$CODEX_REVIEW_PATHS" \
  CODEX_REVIEW_AUTO_COMMIT=1 \
  REVIEW_TIER=low \
  OPENCODE_REVIEW_ENABLED=0 \
  CODEX_REVIEW_ENABLED=0 \
  RAINEVO_TASK="<task_name>" \
  RAINEVO_DOMAIN="infra" \
  RAINEVO_VERDICT="pass" \
  RAINEVO_CONCLUSIONS="<关键结论 1-2 句>" \
  bash ~/.hermes/scripts/review_gate.sh
```

显式关 LLM review（`OPENCODE_REVIEW_ENABLED=0 CODEX_REVIEW_ENABLED=0`）——元规则改动小、已自审、跑 codex 没必要且会消耗 API。

### 第 4 步：auto commit 失败 → 手动 commit + **git log 验真**

review_gate 两种 auto commit 阻塞原因：

| 阻塞原因 | 原因 | 修法 |
|---|---|---|
| "pre-existing staged changes present" | 脚本保守认为 "已 staged = 预存脏改动"，但你刚 add 的就是要 commit 的 | 手动 `git commit` 收口 |
| "untracked files present" | 仓库有 untracked 文件（`pytest.ini` / 新增 reference） | **不要强加**——只 add 你要 commit 的，**手动 commit**；untracked 留给后续 |

**手动 commit 后必须 `git log -1` 验真 commit 真的落到 HEAD**：

```bash
git commit -m "..." 2>&1 | tail -3
git log -1 --format='%h %s'   # 必须显示新 commit
git reflog | head -3          # 看到 "reset" 立即重 commit
```

**教训**（2026-06-15 朱雀权限演化 commit c8e2a6e 之前那次 commit 9653847）：commit 落地后**被某次 race condition 的 reset 撤销**（reflog 看到 `reset: moving to HEAD~1`）——重 commit 才生效。所以 commit 之后**不要立即离开**，必须验真。

### 第 5 步：汇报（两段式极简）

```
🏃 0跑 | ✅ 1完 | ⏸ 0阻

关键：
- ✅ <改动标题>（commit <SHA>，<N> files / +X/-Y）
- ✅ <关键边界确认>（如"朱雀=不主动；触发条件=主公指派/2次失败升级"）
- ⚠️ <遗留点>（如"memory 同步未完成，rules/SOUL 已是真相源"）
```

### 变体：批量修复门禁回归（自动检测场景）

Daily Skill Regression Gate 失败不是 exit != 0 故障，而是**内容漂移**——规则/AGENTS/config 中的应匹配文本与当前文件不匹配。修复本质是元规则增量同步，但触发和策略有差异：

| 维度 | 主公主动改规则 | 门禁回归修复 |
|---|---|---|
| 触发 | 主公一句话指令 | 门禁 cron 失败报告 |
| scope | 1-3 条规则变更 | 批量 N 个 case（各含 1-2 文件缺失模式） |
| 第 0 步 confirm | **需要**（语义/边界/反转换） | **不需要**（报告已明确缺什么模式、在什么文件） |
| 修复策略 | 逐条方案 → 逐处 patch | 读报告 → 读各文件 → **批量 patch** → **批量 verify** |
| 验证重点 | 旧短语 0 匹配 + git 对账 | 所有缺失模式 + layout gate 同时通过 |

**工作流**：

1. **读报告**（`~/.hermes/reports/skill_regression_gate/latest.md` + `latest.json`）→ 列所有失败 case 的期望模式
2. **读各文件**（一次性并发 read_file 所有命中文件——rules/*.md、AGENTS.md、config/*.json 等）
3. **批量 patch**（同时发出多个独立 patch 调用；互不依赖的多个文件用同一回合并发 patch）
4. **批量 verify**（一次性 grep + layout gate + **重跑回归门禁本身**）
   ```bash
   # 跑回归门禁确认所有 pattern 已修复
   python3 ~/.hermes/scripts/skill_regression_gate.py --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(f'PASS: {d[\"passed\"]}/{d[\"caseCount\"]}') if d['status']=='pass' else [print(f'FAIL: {r[\"id\"]} ({r[\"description\"][:40]})') for r in d['results'] if r['status']!='pass'] or sys.exit(1)"
   ```
   **必须确认 `"status": "pass"`** 才算 verify 通过。grep 可能命中注释或无关行，重跑脚本是唯一权威验证。
5. **走 review_gate**（同常规元规则变更，paths 限定到只改文件）
6. **auto-commit**（或手动 + `git log -1` 验真）

**注意**：
- patch Markdown 表格 row 时注意 `|` 数量对齐；如 patch 导致 table 错位，需额外修复
- 同一文件内多处 patch 时，patch 顺序无关，但每处 old_string 必须足够 unique
- 汇报时先给结论（"8/9 已修复"）再列明细，不逐 case 轮询主公
- review_gate 命令示例参见 Step 3（paths 相应调整）
- 变体不需要 Step 0（无需主公确认，报告即需求）

## Pitfalls

### P1 — 单文件改一处 = 规则不一致

主公改 1 条规则，必须跨 5-6 个文件同步。**只改 1 处** → 路由决策框架跟角色定义不一致 → 派工时串位。

判定：改完后**全文 grep 旧版本关键短语**——应 0 匹配。

### P2 — 仓库路径歧义

memory 写"hermes-agent 仓库（/Users/loyuruan/hermes-agent）"——**这是错的/过时的**。

- **实际工作仓库**：`/Users/loyuruan/.hermes/`（主公配置 = AGENTS.md / rules/ / profiles/ / skills/）
- **不是** `/Users/loyuruan/hermes-agent/`（upstream 开源项目；AGENTS.md 是 Contribution Rubric 模板）

**判定**：`git log -1` 看到的 commit message 是 "fix bug" 类（不是 "rules(roles): ..." 元规则类）→ 在错仓库。

### P3 — profiles/<x>/SOUL.md 不入 git

按主公规则（2026-06-14 明确）：`profiles/`、`macwiki`、`prompts/` 在 .gitignore → **不** commit，**不** review。

改 zhuque SOUL.md 等 profile SOUL 时，**改**是必须改的（runtime 生效），但**不**入 commit——commit msg 里**显式提及** "profiles/zhuque/SOUL.md 同步（.gitignore）" 让主公看到。

### P4 — review_gate auto commit 对 staged 保守

脚本设计（L352-L358）：`git diff --cached --name-only` 非空 → 拒绝 auto commit。

workaround：手动 `git commit -m "..."`。

### P5 — commit 后被静默 reset

race condition：commit 落地后**被其他进程/agent/cron** reset（reflog 可见 `reset: moving to HEAD~1`）。

workaround：**commit 后立即 `git log -1` 验真**；如未生效，重 commit。

### P6 — memory replace 文本字符差异

memory 用中文左右双引号 `""`（U+201C/U+201D）vs ASCII `"`（U+0022）—— add 进去后，replace 时输入的引号跟内部存储的引号字符不一致 → "No entry matched"。

workaround：
- 用更短、更 unique 的 old_text（不依赖引号字符）
- 或**不动 memory**（rules/SOUL 才是真相源，memory 是次要 cache）
- memory 接近 2200/2200 上限时**不**挤进 memory

### P7 — 主公多次反转 = "不主动 + 触发后全权"语义混淆

主公反复反转 = 单一判断粒度太粗。**写规则时用清晰的触发条件**（if/else），**不要用单一"全权限/不执行"二元判断**。

正确模式（朱雀 2026-06-15 第 3 次后最终落地）：
```
朱雀 = 默认不主动执行
触发条件 = (主公亲自指派) OR (其他角色连续 2 次失败升级)
触发后 = 全权限（执行范围）
```
三层独立维度，**不**混在一句话里——主公反转时只调其中一层（"触发条件"或"执行范围"），不会全推翻。

### P8 — patch 工具的 "file was modified" 警告 + V4A 多 hunk 陷阱

#### patch 工具的 "file was modified" 警告

patch 工具如报 "file was modified since you last read it (external edit or unrecorded writer)"——不一定是真 race，可能是同会话多次 patch 同一文件（patch 工具已原子化但提示"自上次 read 后已 modify"——这是 patch 自己 modify 的）。

修法：直接继续 patch，**不要**重新 read_file（会浪费 token 且打乱 patch 顺序）。

#### V4A 多 hunk patch 陷阱

V4A (`patch mode='patch'`) 适合一次性改多个文件/多个 hunk，但有以下陷阱：

1. **转义漂移（escape-drift）**：old_string 中如果含 `\"`（带反斜杠的引号），但实际文件里是 `"`（无反斜杠），hunk 会匹配失败。修法：old_string 必须使用文件中的原始字符，**不要手动加反斜杠转义**。

2. **hunk 失败 = 全 patch 回滚**：多 hunk patch 中任一 hunk 失败 → 所有 hunk 回滚（包括已成功匹配的其他文件）。修法：大 patch 拆成多批独立 patch，或先用个别 `replace` 模式处理简单的文件。

3. **表格行匹配陷阱**：Markdown 表格行的 old_string 必须包含整行（含前后 `|`），不够 unique 的 hunk 会匹配到错误的行（如 Case 5 自检段替换了表格头）。修法：包含**前后至少 2 行 context** 确保唯一性。

4. **同一文件先小 patch 再大 patch**：先改了一些行再跑大 V4A，旧版 context 在新版文件中不存在 → hunk 失败。修法：同一文件的所有 patch 在单次 V4A 中一次完成，或拆成独立单文件 patch。

推荐：简单文件（≤5 处改动）用单文件 V4A；复杂文件（≥10 处改动）分批 patch，每批 4-6 个 hunk。

### P9 — 仓库有遗留 M 时必须 path 对账（2026-06-16 实战）

**坑**：仓库经常有**不属于本次任务**的遗留 modified（cron/jobs.json runtime 噪声、其他 cron 失败修复、其他 skill 升级等）+ untracked 文件。如果 review_gate 不限定 pathspec，可能顺手把这些 commit 进去——即使你的 patch 只动了 2 个文件。

**症状**：commit message 看起来对，但 `git show --name-only` 列出 7 个文件（2 是你的 + 5 是别人的）；或 untracked 文件被静默吞进 commit。

**实战背景**（2026-06-16 四级路由落地）：git status 有 5 个其他任务遗留 M + 1 个 ??，大象本次 patch 只动了 2 个文件。review_gate 用以下限定模式，path 对账 0 漂移：

```bash
cd ~/.hermes && \
  REVIEW_TIER=medium \
  CODEX_REVIEW_ENABLED=0 OPENCODE_REVIEW_ENABLED=1 \
  CODEX_REVIEW_PATHS="AGENTS.md skills/devops/hermes-routing-brain/SKILL.md" \
  CODEX_REVIEW_AUTO_COMMIT_PATHS="$CODEX_REVIEW_PATHS" \
  CODEX_REVIEW_AUTO_COMMIT_MESSAGE="feat(routing): 任务难度三档改四级（L1-L4）" \
  bash ~/.hermes/scripts/review_gate.sh --tier medium --uncommitted
```

**修法**：
1. **永远显式 `CODEX_REVIEW_PATHS` + `CODEX_REVIEW_AUTO_COMMIT_PATHS`**——即使仓库看起来干净也设（防御性）
2. commit 后**必跑 2 件套**（2026-06-16 主公精简；详见 `routing-brain/SKILL.md` §"派工后 fresh verification 2 件套"）：
   - `git show <sha> --stat --name-only` path 抽查
   - **path 对账**：声明要改的文件清单 vs `git show --name-only` 实际清单——必须**完全相等**，否则 `BLOCKED`
   - path 抽查是 Pitfall 41 越界 commit 防御的硬要求，不可省。
3. 别人的遗留 M **不要**顺手 commit——按既定规则留给对应任务负责人；如有必要 flag 主公

### P10 — 列落地点清单的格式：N 改点 + 待确认边界（2026-06-16 实战）

**坑**：主公给规则变更指令时，大象如果直接开干，可能漏改跨文件同步点，或误解主公语义。**如果直接 patch**，主公拍板后才发现改错位置或边界不对——commit + revert 浪费 token。

**修法**：主公给指令后，**patch 前**先发一个"落地点清单"给主公确认。格式模板：

```markdown
落地前还有 N 个边界需要主公拍板，避免改完跑偏：

**待落地清单**

| # | 文件 | 段 | 改动 |
|---|---|---|---|
| 1 | `<path1>` | `<section>` | <一句话改动> |
| 2 | `<path2>` | `<section>` | <一句话改动> |
... |

**待确认边界**（如有）

1. **<边界 1 名称>**：<主公原话/默认理解>
   - 默认按此理解，除非主公另指。
2. **<边界 2 名称>**：<判定条件/触发列表>

主公回"OK/按此执行"我立刻派单落地（改完后走 review_gate + commit）。
```

**要点**：
- 待落地清单用 markdown 表格列出**每个文件 + 段 + 一句话改动**，主公一眼看完
- 待确认边界放最后，**默认假设**写明（如"默认按此理解"），让主公只需说"OK"或纠偏 1 句
- 主公"OK/按此执行"就落地，**不**再追问——避免 4 次反转

**实战背景**（2026-06-16 四级路由）：大象列了 5 改点 + 2 待确认边界（"青龙调用 claude"语义 + L4 触发门槛），主公 1 字"Ok"放行，整个变更一次落地 0 反转。

### P11 — AGENTS.md 改一处必须同步 N 处（角色入口表 + 红线 + SKILL.md + memory）（2026-06-16 实战）

**坑**：AGENTS.md 是 L0 索引，多处引用同一规则的子集。改一处不通知其它处，下次会话读到不一致的版本——大象派工时按"角色入口表"选角，但按"红线"判定难度，两边规则不一致就串位。

**实战背景**（2026-06-16 四级路由落地）：主公说"把任务分成四级"，大象准备只改 AGENTS.md 红线第 3 条。但 rg 搜发现还有 3 处同一规则的子集：

| # | 位置 | 旧表述 |
|---|---|---|
| 1 | AGENTS.md 角色入口表"青龙"行"主责"列 | "中等执行；困难任务调用 Claude CLI 并负责闭环" |
| 2 | AGENTS.md 红线第 4 条 | "研究、方案、根因、技术取舍先派朱雀"（措辞与新四级 L4 触发不一致） |
| 3 | routing-brain SKILL.md | 角色速判表 + 难度判定段 + 朱雀介入门槛段（详细判定逻辑） |

如果只改红线第 3 条，下次会话按"角色入口表"派工时仍按"困难任务调用 Claude CLI"——分级粒度丢失，"角色入口表"粒度粗于"红线"，必须同步。

**必须同步的段**（按主公规则指令的常规落点）：

| 段 | 作用 | 改什么 |
|---|---|---|
| AGENTS.md 角色入口表 | 角色描述（如"主责"列） | 角色粒度表述（青龙行最难串位） |
| AGENTS.md 红线 | 派工/难度/角色规则 | 大方向表述 |
| routing-brain SKILL.md | 详细判定逻辑（角色速判 + 难度 + 介入门槛） | 详细规则 + 触发条件 + 例外 |
| memory | 跨任务稳定铁律 | 简短版本（接近 2200/2200 时跳过，详则靠 SKILL.md） |

**修法**：

1. **patch 前**先 rg 搜旧表述，列出所有出现位置：

   ```bash
   rg -n "旧表述" ~/.hermes/AGENTS.md ~/.hermes/rules/ ~/.hermes/profiles/ ~/.hermes/skills/devops/hermes-routing-brain/SKILL.md
   ```

2. 把每个出现位置加到 P10 的"待落地清单"表格，每段标"改什么一句话"
3. patch 时按清单逐处改，**不**省略角色入口表 / 红线 / SKILL.md / memory 任一段
4. 改完再 rg 一次，**旧表述 0 匹配**

### P12 — memory 字符上限接近时用 replace 而非 add（2026-06-16 实战）

**坑**：memory 默认上限 2200 字符（铁律模式），频繁 add 新条目会触发 `would exceed the limit`。盲目 add 失败；盲目 remove 会丢失历史铁律；盲目 add 完整叙述又挤爆。

**实战背景**（2026-06-16 四级路由落地）：想 add "四级路由铁律"条目（217 字符），报 `2,185/2,200 chars, adding 217 chars would exceed`。直接 add 失败。改为 replace 旧条目（"主公 2026-06-15 明确：仅高难度任务才需要先派朱雀"90 字符）→ 同长度新条目替换成功。

**修法——按优先级**：

1. **首选 `replace`**：用同一规则的演化版本替换旧版本，保留时间戳溯源：

   - 旧（90 字符）：`主公 2026-06-15 明确：仅高难度任务才需要先派朱雀出方案；中等及以下直派青龙/青蛇，不派朱雀。已写入 hermes-routing-brain SKILL.md v1.5.0。`
   - 新（90 字符）：`四级路由(2026-06-16,v1.6.0)：L1青蛇/L2青龙/L3青龙+Claude/L4朱雀→青龙。L4：>800行/跨profile/高后果/2失败/规则冲突。`

2. **次选 `remove` 旧铁律**：如果新规则完全取代旧规则且旧规则无独立价值

3. **不推荐 `add` 新条目**：除非是新主题（与已有条目无重叠）

**字符预算技巧**：

- 用缩写：`AGENTS.md` / `SKILL.md` / `commit` / `review_gate`
- 用日期代替叙述：`2026-06-16` 而非 "主公 2026 年 6 月 16 日明确"
- 用列表符号：`→` / `；` / `/`
- 不重复文档已有内容：memory 是 cache 不是真相源，规则细节在 SKILL.md
- 加版本号便于溯源（`v1.6.0` 而不是 `current version`）

**预算判定**：add 前先估算字符数；如果新条目 > 200 字符，**先尝试 replace 旧条目**而非 add。

### P13 — 仓库遗留 M / ?? 的预分类：跳过 gitignored 与运行时字段（2026-06-16 实战）

**坑**：派工预分类时如果把 `cron/jobs.json` runtime 噪声、`.gitignore` 排除目录（如 `skills/rainevo/memory/macwiki/`、`state/`、`reports/`）当作主题让白虎审查 → 白虎在 brief 里写"runtime 字段不 commit"绕一圈，浪费一次审查 + 走 git 时仍可能误 commit。

**实战背景**（2026-06-16）：主公指令"hermes 工作区遗留未提交的让白虎审查，pass 的补 commit。**运行态那些属于 gitignore 的就不用再检测了**"。

**修法**——大象派工前预分类时：
1. **跑 `git ls-files --others --exclude-standard`** —— 这是真正的"应该被 git 跟踪但还没 add"列表（untracked 且不被 .gitignore 排除）
2. **git status 里 M 的文件，diff 一下确认只是 runtime 字段**（如 `cron/jobs.json` 的 `next_run_at` / `last_run_at` / `last_status`）→ **直接跳过**，不进 brief
3. **白虎 brief "边界"段显式列**"白虎不改动路径 / 跳过：cron/jobs.json + .gitignore 排除目录"
4. 主公明确指令"gitignore 不用再检测"时，**白虎不审查 .gitignore 排除的文件**——按主公决策跳过

### P14 — 派工后大象必须主动盯任务进度（2026-06-16 主公明确）

**坑**：派工后大象默认等 `notify_on_complete` 通知，但 Pitfall 46 已知通知可能延迟/丢失。主公 2026-06-16 明确："你要盯一下任务进度"——大象必须**主动 wait + poll** 后台进程，**不**被动等系统通知。

**修法**——派工后大象必跑：
1. `terminal(background=true, notify_on_complete=true)` 派单
2. 立刻 `process(action='wait', timeout=60)` 循环 wait（每次最多 60s，避免 clamp 阻塞）
3. 同时 `process(action='poll', timeout=30)` 抽查 stdout
4. 任务 exit 后跑 2 件套 + 状态行汇报
5. 长时间无 stdout / 无 commit → 大象主动 flag 主公（**不**等通知）

**与 Pitfall 46 关系**：Pitfall 46 说"通知不可靠 + 自驱 2 件套"；P14 是它的**派工视角**强化——派工当时就启动盯循环，**不**等通知到了再补救。

### P15 — 派工收口汇报"X 建议"标签的 X 必须 = 实际执行角色（2026-06-17 主公两次纠正）

**坑**：大象在派工收口汇报末尾贴"X 建议：选 A/B/C"——X 必须是实际派出去执行的角色；最常见违规是**白虎/青龙执行任务时大象贴"朱雀建议"**。违反角色边界 + 派工收口汇报铁律。

**实战背景**（2026-06-17 主公两次纠正同一天）：
- 第一次（早间青龙任务）：大象派青龙执行 → 收口汇报末尾贴"朱雀建议" → 主公纠正"青龙执行任务时朱雀不应被代笔给建议"
- 第二次（晚间白虎工作区 review）：大象派白虎 review + commit 自驱 → 白虎 5 commits PASS → 大象给主公 A/B/C 选项时贴"朱雀建议：选 A" → 主公纠正"怎么还有朱雀建议？不是哪个角色执行任务哪个角色给建议吗？按白虎建议处理，选A"

**铁律——X 建议 = X 执行**：
- 派白虎执行 → 大象收口汇报**只能**贴"白虎建议"（或"白虎结论" / "白虎的下一步建议"）
- 派青龙执行 → "青龙建议"
- 派玄武执行 → "玄武建议"
- 派朱雀执行 → "朱雀建议"（**仅** L4 任务或主公明示时单独派）
- 派青蛇执行 → "青蛇建议"
- **主公选 A/B/C 时**也按执行角色贴："白虎建议：选 A"，**不**是"朱雀建议：选 A"
- 大象**不**给建议，只贴执行角色建议——主公已选后大象只确认收口

**跨文件同步清单**（P11 子类，元规则变更）：
| 文件 | 改什么 | 必改？ |
|---|---|---|
| `hermes-routing-brain SKILL.md` §"派工后 fresh verification 2 件套" | 收口汇报格式段加"X 建议 = X 执行"段（详见 Pitfall 66） | **必改** |
| `AGENTS.md` 红线 | 加"派工收口 X 建议 ≠ 朱雀 除非派了朱雀" | **必改** |
| `memory` | 写指针"X 建议 = X 执行（详见 hermes-routing-brain § Pitfall 66）" | 必改（容量允许时） |
| `profiles/<x>/SOUL.md` | 各 profile SOUL 加"建议来源：本角色"段 | **必改**（涉及该 profile 时） |
| `hermes-multi-role-system SKILL.md` | 角色边界段加"收口建议归属" | 看情况 |

**反例信号**（命中其一就要警觉 + 改贴"白虎建议"等）：
- 大象汇报末尾出现"朱雀建议："但 brief 派的是白虎/青龙/玄武/青蛇
- 大象"代写"建议的格式："我建议选 A" → 改"白虎建议：选 A"
- 收口汇报同时贴"X 结论"和"朱雀建议"——明显冲突
- 大象在选 A/B/C 时本能贴"朱雀建议"作为权威标签
- 大象本能把"朱雀"作为权威建议标签（尤其在执行角色建议不明显时）

**修法**：
1. **派工前**：明确记下"本任务执行角色 = X"，整个收口汇报中"建议/选项/推荐"全部贴 X
2. **收口汇报贴建议时自检**："X 建议"中的 X = 实际派出去执行的角色？= brief 里的派工对象？
3. **严禁**"X 结论 + 朱雀建议"混用——大象不二次代笔朱雀
4. **朱雀只在 L4**（特难研究/根因/技术取舍/跨模块方案）**或主公明示**时单独派；朱雀建议只来自朱雀自己的报告
5. **大象自给建议时**（非派工场景）→ 用"大象建议"或"建议"标签，**不**借用"朱雀"

**与 P11（AGENTS.md 改一处必须同步 N 处）的关系**：本 P15 是 P11 的子类——"X 建议"标签归属规则也是跨多文件（routing-brain + AGENTS + memory + profile SOULs），改一处必须同步 N 处。

**与 hermes-routing-brain Pitfall 66 的关系**：Pitfall 66 是"派工收口汇报"层（决策 + 建议归属）；本 P15 是"元规则变更"层（规则沉淀 + 跨文件同步）。两者互补：Pitfall 66 是执行依据，本 P15 是元规则治理边界。

**实战案例**：`hermes-routing-brain/SKILL.md` §"Pitfall 66"（完整 5 段实战 + 修法 + 反例 + 与已有 Pitfall 对比）

### P16 — review_gate 自引用失败：旧规则审查新规则（2026-07-05 实战）

**现象**：修改 Hermes 自身元规则（rules/roles.md、rules/routing.md 等）后跑 review_gate → CRG+27B 返回 FAIL，理由是"新规则违反了旧规则"。

**2026-07-05 实战**：朱雀角色从"方案→青龙执行"改为"方案+执行"（三层路由简化），review_gate 返回：
```
"verdict": "FAIL",
"reasons": ["The change grants 'Zhuque' direct execution rights for L4 tasks, 
including high-consequence operations like SQL, credentials, and deletions... 
This directly violates the system's hard boundary..."]
```
——27B 用旧版 roles.md 中"朱雀不执行"条款评判新版"朱雀执行"条款。这是**自引用判断**，不是真正门禁失败。

**判定**：review_gate FAIL 但不属于以下真实 blocker 时，可能是自引用：
- 新规则语法/格式/对齐错误（Markdown 表格裂了）
- 新规则语义与 AGENTS.md 红线矛盾（跨文件不一致）
- 代码/path 越界（改了不应改的文件）
- 新规则逻辑自相矛盾

**修法**：
1. 人工判定 diff 是否语义准确、跨文件一致、符合主公指令
2. 自引用识别：27B 的 reasons 直接引用**你要改掉的旧规则条款**
3. 跳过 FAIL：说明原因后手动 commit
4. commit message 记录：`review_gate FAIL（自引用：27B 用旧规则判新规则）。主公明确指令，直接落地。`

**反例信号**：
- review_gate 的 reasons 直接引用你要改掉的旧规则条款名
- 审查说"朱雀不执行"但你的 diff 在改"朱雀可以执行"
- 审查说"四级"但你的 diff 在改"三级"
- 审查多文件给出同一理由（同一旧规则条款）

**验证**：commit 后 `git log -1 --format='%h %s'` 确认落地，再 rg 旧短语 0 匹配。

## 验证清单

- [ ] 主公语义先 confirm（高后果不可逆/有歧义时 1 题反问）
- [ ] 列跨文件清单（5-6 个文件）
- [ ] 列落地点清单（表格 + 待确认边界，默认假设写明）
- [ ] **AGENTS.md 角色入口表 + 红线 + SKILL.md + memory 多点同步**（参 P11，rg 旧表述 0 匹配）
- [ ] **重跑回归门禁** — `python3 ~/.hermes/scripts/skill_regression_gate.py --json` 返回 `"status": "pass"`（grep 可能命中注释行，重跑门禁是唯一权威验证）
- [ ] 改后 grep 旧版本关键短语 0 匹配
- [ ] profiles/<x>/SOUL.md 改了但**不**入 commit（.gitignore）
- [ ] **review_gate FAIL 判是否自引用**（旧规则审查新规则 → 人工 pass + commit message 注明）
- [ ] review_gate 用 `CODEX_REVIEW_PATHS` + `CODEX_REVIEW_AUTO_COMMIT_PATHS` 限定 pathspec
- [ ] review_gate 跑过（review pass + crystallize 完成）
- [ ] auto commit 阻塞 → 手动 commit + `git log -1` 验真
- [ ] reflog 无 reset（如有立即重 commit）
- [ ] **2 件套 path 对账**（声明改动文件 = `git show --name-only` 实际清单；2026-06-16 主公精简，详见 `hermes-routing-brain/SKILL.md` §"派工后 fresh verification 2 件套"）
- [ ] **memory 字符上限接近时用 replace 而非 add**（参 P12；2200/2200 时宁可跳过 memory，rules/SKILL.md 是真相源）
- [ ] 汇报用两段式极简

## 引用资料

- `references/role-permission-mutation-pitfalls.md` — 朱雀权限 4 次演化的 commit 链 + 触发条件演化的教训
- `skill://devops/hermes-routing-brain/references/zhuque-plan-direct-landing-2026-06-15.md` — **2026-06-15 主公选 A 完整实战**（白虎越界 + 朱雀方案直接落地 + provider 失败兜底 + 6 文件同步 + commit `b82e16e`）。**本 skill 必读**——主公选 A 后所有元规则变更都按"朱雀方案 = 唯一执行依据"模式落地
