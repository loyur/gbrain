---
name: skill-index
description: Hermes 系统 skill 综合评价器。扫描所有 skill，从使用频率 + 静态质量（复用 skill_lint）双维度评分，分四档（常用/偶尔用/备用/建议卸载清理）输出评价报告；自动 disable 连续 3 周未用的 active skill，自动恢复 90 天内有命中的 disabled skill；cleanup 档标记建议卸载清理的废弃 skill（只标记不执行）。
---

# Skill Index — Hermes Skill 综合评价 / 分类 / 报告器

> 本 skill 是 Hermes 系统 skill 的**评价中枢**：不只统计使用频率，还从静态质量维度（frontmatter 完整度、description、broken reference、lint 问题）给每个 skill 打综合分，并识别出建议卸载清理的废弃 skill。

## 触发条件

- 用户主动要求评价/盘点/整理 skill（如「哪些 skill 质量差」「哪些该清理」「skill 健康度报告」）
- cron 周期性自动运行（每周一 09:00，job name: `skill-index-weekly`）

## 双维度评价模型

skill-index 对每个 skill 同时计算两个分：

### 1. 频率分（frequency_score）— 使用活跃度

```
frequency_score = 5 * use30d + 2 * use90d + recency_bonus + pinned_bonus(+100) - disabled_penalty(-5)

recency_bonus:
  <= 7d:  +8
  <= 30d: +4
  <= 90d: +1
  > 180d: -2
  其余:    0
```

数据源：`skills/.usage.json`（curator 计数）+ `state.db`（30/90/365 天内 skill_view 调用次数）。

### 2. 质量分（quality_score）— 静态可维护性（复用 skill_lint.py）

```
quality_score = 100
  - qual_error_count × 25        # 结构性 error（封顶 3 个，避免单维度打穿）
  - qual_warn_count  × 5         # 结构性 warn（封顶 4 个）
  - (无 frontmatter) × 30
  - (无 description) × 20
  - broken_ref_count × 8         # 引用了不存在的 references/*.md（封顶 5 个）
clamp 到 [0, 100]
```

**质量分计算时忽略的 lint code**（门禁专用，不反映可维护性）：
- `TOO_MANY_LINES` — 大型核心 skill 行数高是正常的
- `SENSITIVE_KEYWORD / SENSITIVE_KEYWORD_CN / SENSITIVE_NETWORK` — 常为反面教材示例，误报多

- **broken reference 检测**（skill_lint 没做的）：扫 SKILL.md 正文里 `references/*.md` / `modules/*.md` / `scripts/*.md` / `docs/*.md` 形态的相对路径引用，校验文件真实存在。

### 3. 综合分（score）— 双维融合

```
score = frequency_score + quality_score × 0.3 - (10 if qual_error_count > 0 else 0)
```

频率分占主导（70%），质量分加权（30%），有结构性 error 额外扣 10。

## 分类标准（对外 4 档）

报告呈现 4 档；内部 `classify()` 保留 `unused` 中间态供 auto-disable/cleanup 机制用，对外通过 `report_class` 把 `unused` 归并入 `standby`。

| 报告档位 | 内部判定 | 说明 |
|---|---|---|
| **🟢 Core 常用** | `pinned=True` OR `use90d >= 8` OR `use30d >= 3` | 最高频使用，锁定不动 |
| **🟡 Occasional 偶尔用** | `(2 <= use90d <= 7) OR (1 <= use30d <= 2)` | 有使用但不频繁 |
| **⚪ Standby 备用（含长期未用）** | `use90d==0 AND use365d>=1`；或 disabled 且有 unique_capability/被 core 引用；或 `unused`（use365==0 且无依赖）归并入此档 | 曾用过或长期未用，保守保留 |
| **🗑️ Cleanup 建议卸载清理** | `unused` + 闲置度≥6期 + `quality<40` + `非 pinned/referenced_by_core/unique_capability` | 废弃低质量，**只标记不执行** |

> 前 3 档基于**使用频率**；**cleanup 在内部 unused 基础上叠加质量维度 override**，是唯一会单独成档的"可清理"建议。

### 新 skill 豁免

新建 skill（SKILL.md 创建 ≤ `NEW_SKILL_GRACE_DAYS`（默认 30 天））即使零调用也不判 `unused`，直接归 `standby`。

**原因**：新 skill 尚未产生 `skill_view` 历史记录，`use365==0` 属正常，不应被当作长期闲置。否则新 skill 会在连续 3 期（≈3 周）后被 auto-disable 误杀。判定逻辑在 `classify()` 的 `unused` 分支之前，只豁免 active skill（已 disabled 的老 skill 不受影响）。

### Cleanup 闲置度判定

```
idle = consecutive_unused
if disabled AND use365d == 0:
    idle = max(idle, 6)   # 已 disable 且一年内零命中，直接达闲置阈值
```

- `consecutive_unused`：active 状态下连续被分类为 unused 的运行期数（驱动 auto-disable，被 disable 后归零）
- 已 disabled 且一年内无任何 skill_view 命中的 skill，是 cleanup 的典型对象

### Cleanup 保护条件（任一满足则不进 cleanup）

- `pinned` — 置顶保护
- `referenced_by_core` — 被 core skill 引用
- `unique_capability` — 拥有 active skill 都没有的 tag，或被任意 skill 引用

## 数据源

| 数据源 | 路径 | 用途 |
|---|---|---|
| skills 目录 | `~/.hermes/skills/`（含 `.disabled/` 子目录） | 扫描所有 SKILL.md，解析 name/description/tags/related_skills |
| usage 文件 | `~/.hermes/skills/.usage.json` | curator 计数（use_count / view_count / patch_count / pinned / 时间戳） |
| 状态数据库 | `~/.hermes/state.db`（只读查询） | 统计 30/90/365 天内 skill_view 调用次数 |
| 质量门禁 | `~/.hermes/scripts/skill_lint.py`（import 复用） | 静态质量检查：frontmatter / token / 代码块 / 敏感词 / references |

## 运行方式

```bash
# 默认 dry-run：只采集+评价+报告，不移动文件
python3 ~/.hermes/scripts/skill_index_collector.py

# --apply：真实执行 disable/enable（移动目录）；cleanup 永远不执行
python3 ~/.hermes/scripts/skill_index_collector.py --apply
```

## 报告位置

`~/.hermes/reports/skill-index/`

| 文件 | 说明 |
|---|---|
| `latest.json` | 本次完整数据（JSON），每个 skill 含 frequency_score / quality_score / score / lint 维度 |
| `latest.md` | 本次可读报告（Markdown），四档分段，cleanup 段含质量/lint/broken 列 |
| `diff-latest.md` | 与上次运行的 diff（分类变化、状态翻转、评分变化 Top10） |
| `state.json` | 跨运行持久化状态（每个 skill 的连续 unused 期数等） |
| `YYYY-MM-DD.json` | 按日期归档 |

## state.json 说明

`state.json` 记录每个 skill 的跨运行累计状态，核心字段：

```json
{
  "skills": {
    "some-skill": {
      "consecutive_unused": 2,    // 连续被分类为 unused 的运行次数 (仅 active 累计)
      "last_class": "unused",      // 上次分类结果
      "last_run": "...",           // 上次运行时间
      "disabled": false           // 当前 disabled 状态
    }
  },
  "last_run": "..."
}
```

- 每次运行时：active skill 仍为 unused → `consecutive_unused += 1`；否则归零
- 连续 unused >= 3 且非 pinned 的 active skill → 自动 disable（移入 `.disabled/`）
- disabled 但 90d 内有 skill_view 命中的 skill → 自动 enable（移回主目录）
- **前 3 次 cron 运行只 dry-run，让 state.json 累计期数，不执行实际移动**

## Cron 自动化

- **Job**: `skill-index-weekly`
- **Schedule**: `0 9 * * 1`（每周一 09:00）
- **Wrapper**: `~/.hermes/scripts/skill_index_cron.sh`
- **Deliver**: `feishu`（仅在出错时推送）

wrapper 脚本逻辑：
1. 判断 `state.json` 中的累计运行次数：`run_count < 3` 时 dry-run，`>= 3` 时 `--apply`
2. 执行 collector
3. 读取 `diff-latest.md` 作为输出摘要

## 已知 Pitfall（2026-06-23 朱雀复盘，run_count >= 3 首次 APPLY 必触发）

> 完整根因分析与 Brief 模板见 `references/skill_index_collector_pitfalls_2026-06-23.md`

**症状**：`run_count >= 3` 首次触发 `--apply` 时，`shutil.move` 抛 `FileNotFoundError: skills/<parent>/<submodule>`，同时 SupremeFormless / 带子模块的 skill 完整性被破坏（子模块目录被整体搬到 `.disabled/`）。

**两类并存根因**：

1. **结构性 bug — submodule 误收录**：`scan_skills` 递归扫描时未识别嵌套 SKILL.md，把 `SupremeFormless/modules/strategies/SKILL.md` 当独立 skill 收录（`name_lower=supremeformless-modules-strategies` 与父 `supremeformless` 不同 → `dedup_skills` 不合并），全分类 unused → 进 `disable_list`。
2. **顺序 bug — 父先于子被搬走**：`compute_actions` 返回的 `disable_list` 按 os.walk 天然顺序遍历，**父目录 `supremeformless-modules` (path=`SupremeFormless/modules`) 排在子目录 `supremeformless-modules-strategies` 之前**，`_apply_disable` 先 shutil.move 父目录成功，子目录 src 变悬挂引用 → 后续 shutil.move FileNotFoundError。

**修复**：`filter_submodules()` 过滤 path 是其他 skill 前缀的项 + `compute_actions` 后按 `len(path.split("/"))` 倒序排 disable_list（双层防御、零回归，已落地）。

## 已知 Pitfall（2026-07-04）：Feishu 投递格式 — `deliver: "origin"` 在话题群不适用

> 根因：hermes-agent 平台层限制（#54498/#55067），非 collector 脚本逻辑问题。

**症状**：cron 本身的脚本执行成功（`last_status=ok`），但投递到 Feishu 报错 `[99992402] field validation failed`。

**根因**：cron 配置为 `deliver: "origin"` 且 origin 携带了 `thread_id`（`om_` 前缀 = Feishu 话题群标识）。Scheduler 将 thread_id 传给 Feishu create 消息 API。但 Feishu 话题群必须使用 reply API —— create API 不接受 `om_` 前缀的 receive_id，返回 99992402。

**修复**：在 `jobs.json` 和 `jobs.config.json` 中将 `deliver: "origin"` 改为 `deliver: "feishu"`，并确保存在 `delivery` 块：`{"mode": "errors", "channel": "feishu", "bestEffort": true}`。保留 origin 字段供 refer 使用，但 scheduler 不再以 thread_id 方式投递。

**注意**：该 cron 的投递意图是「仅在出错时推送」（本 skill SKILL.md 写明 `Deliver: feishu（仅在出错时推送）`），`delivery.mode: "errors"` 正是此意。`deliver: "origin"` 原本试图发回 origin 对话，但 Feishu 话题群的 thread_id 让这条路径失败。

## 禁止事项

1. **不自动删除** — disable 是移入 `.disabled/` 目录，永远不删除任何 skill
2. **cleanup 只标记不执行** — cleanup 档是「建议卸载清理」，不执行任何文件操作，由人工审查后决定
3. **不跨 profile 修改** — 只操作当前 profile 的 skills 目录
4. **disabled ≠ unused ≠ cleanup** — disabled skill 仍可能被重新启用（90d 内有命中即恢复）；cleanup 需要 disabled/长期闲置 + 低质量双重条件，不要混淆
5. **不绕过 pinned** — pinned skill 永远不会被自动 disable，也不会进 cleanup
6. **不手动改 state.json** — state.json 由 collector 自动维护，手动修改会导致统计失准
