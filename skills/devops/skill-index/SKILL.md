---
name: skill-index
description: 定期扫描、分类、报告所有 skill 使用状况，自动 disable 连续 3 周未使用的 active skill，自动恢复 90 天内有命中的 disabled skill。
---

# Skill Index — 技能索引采集 / 分类 / 报告

## 触发条件

- 用户主动要求整理/盘点 skill（如「帮我看看哪些 skill 长期没用」）
- cron 周期性自动运行（每周一 09:00，job name: `skill-index-weekly`）

## 分类标准（四档，与 collector 脚本完全一致）

| 档位 | 阈值 | 说明 |
|---|---|---|
| **Core 核心高频** | `pinned=True` OR `use90d >= 8` OR `use30d >= 3` | 最高频使用，锁定不动 |
| **Occasional 偶尔使用** | `(2 <= use90d <= 7) OR (1 <= use30d <= 2)` | 有使用但不频繁 |
| **Standby 待命保留** | `use90d==0 AND use365d>=1`；或 disabled 且有 unique_capability 或被 core 引用 | 曾用过但现在闲置，保守保留 |
| **Unused 长期未用** | `use365d==0 AND NOT pinned AND NOT referenced_by_core` | 兜底未匹配到以上任何档位 |

### 评分公式

```
score = 5 * use30d + 2 * use90d + recency_bonus + pinned_bonus(+100) - disabled_penalty(-5)

recency_bonus:
  <= 7d:  +8
  <= 30d: +4
  <= 90d: +1
  > 180d: -2
  其余:    0
```

## 数据源

| 数据源 | 路径 | 用途 |
|---|---|---|
| skills 目录 | `~/.hermes/skills/`（含 `.disabled/` 子目录） | 扫描所有 SKILL.md，解析 name/description/tags/related_skills |
| usage 文件 | `~/.hermes/skills/.usage.json` | curator 计数（use_count / view_count / patch_count / pinned / 时间戳） |
| 状态数据库 | `~/.hermes/state.db`（只读查询） | 统计 30/90/365 天内 skill_view 调用次数 |

## 运行方式

```bash
# 默认 dry-run：只采集+报告，不移动文件
python3 ~/.hermes/scripts/skill_index_collector.py

# --apply：真实执行 disable/enable（移动目录）
python3 ~/.hermes/scripts/skill_index_collector.py --apply
```

## 报告位置

`~/.hermes/reports/skill-index/`

| 文件 | 说明 |
|---|---|
| `latest.json` | 本次完整数据（JSON） |
| `latest.md` | 本次可读报告（Markdown） |
| `diff-latest.md` | 与上次运行的 diff（分类变化、状态翻转、评分变化 Top10） |
| `state.json` | 跨运行持久化状态（每个 skill 的连续 unused 期数等） |
| `YYYY-MM-DD.json` | 按日期归档 |

## state.json 说明

`state.json` 记录每个 skill 的跨运行累计状态，核心字段：

```json
{
  "skills": {
    "some-skill": {
      "consecutive_unused": 2,    // 连续被分类为 unused 的运行次数
      "last_class": "unused",      // 上次分类结果
      "last_run": "...",           // 上次运行时间
      "disabled": false           // 当前 disabled 状态
    }
  },
  "last_run": "..."
}
```

- 每次运行时：如果 skill 仍为 unused，`consecutive_unused += 1`；否则归零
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

## 禁止事项

1. **不自动删除** — disable 是移入 `.disabled/` 目录，永远不删除任何 skill
2. **不跨 profile 修改** — 只操作当前 profile 的 skills 目录
3. **disabled ≠ unused** — disabled skill 仍可能被重新启用（90d 内有命中即恢复），不要把 disabled 当废弃处理
4. **不绕过 pinned** — pinned skill 永远不会被自动 disable
5. **不手动改 state.json** — state.json 由 collector 自动维护，手动修改会导致统计失准
