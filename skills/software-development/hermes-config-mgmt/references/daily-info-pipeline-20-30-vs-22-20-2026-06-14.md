# 每日信息汇总 Pipeline — 20:30 vs 22:20 区别（2026-06-14）

## 关键区别：20:30 不用玄武 LLM，22:20 才用

| 维度 | 20:30 cron (97ed15dc) | 22:20 cron (wiki-route-22-20-final) |
|---|---|---|
| 模式 | `no_agent: true` | `no_agent: true` |
| 跑的脚本 | `python3 scripts/daily_info_daily_cron.py --window evening` | `python3 scripts/cron/no_agent/wiki-route-22-20-final.sh` (实际调 `wiki_compile_router.py --tiers all`) |
| 实际 LLM 介入 | **无**（无 LLM 调用） | 玄武主模型（xuanwu）走路由 — 简单任务 `xunfei/astron-code-latest`；复杂任务 `deepseek-v4-flash` |
| 输入 | 上游 raw 数据 (`/Users/loyuruan/.hermes/state/daily_info/2026-06-14/evening*.md`) | raw 目录 (finance 全部 raw) |
| 输出 | `finance/compiled/每日信息汇总/2026-06-14.md` (60 行 / 9 parts / 190KB) | 全域 wiki compile 产物 |
| 模板 overlay | **不**用 (no LLM) | **用** `prompts/finance/每日信息汇总.md` (8 类 overlay) |
| local 27b triage | 是（180s 超时，**不**影响产出） | 否 |
| 耗时 | ~6 min (344s) | 1-2h |

## 20:30 pipeline 详细

```
97ed15dc-c3c7-4617-84ed-433c7228e8aa.sh (no_agent)
  → python3 scripts/daily_info_daily_cron.py --window evening
    → preprocess: 读 raw 数据 (60 行 / 9 parts)
    → local 27b triage (180s 超时, 不阻塞)
    → 写入 finance/compiled/每日信息汇总/2026-06-14.md
```

**为什么是 no_agent：** 20:30 任务本质是**数据汇总**（crawler / preprocess 拼装 raw 数据），不是 LLM 编译。LLM 编译是 22:20 的事。

## 22:20 pipeline 详细

```
wiki-route-22-20-final.sh (no_agent)
  → python3 -m skills.rainevo.wiki_manager compile --domain finance --tiers all
    → router 简单任务 → skills/xunfei/ (调用 xunfei/astron-code-latest)
    → router 复杂任务 → xuanwu 自己的 deepseek-v4-flash
    → quality gate (threshold 5)
    → index --incremental
```

**为什么这里也不走 agentTurn：** 编译逻辑全部在 `wiki_compile_router.py` + `wiki_manager.llm_adapter.call_parallel()` 里——是**进程内**调用 LLM API，不启动 agent 循环。

## 玄武的两次介入

| 时间 | 玄武做什么 | 调谁的 LLM |
|---|---|---|
| 20:30 (no_agent, 6 min) | 跑数据汇总脚本 | **不调 LLM**（仅 local 27b triage） |
| 22:20 (no_agent, 1-2h) | 跑 wiki compile | 简单 → xunfei；复杂 → xuanwu main model |

## 当主公问"20:30 是不是没按模板让玄武处理？"

**答（标准）：** 20:30 任务**本来就不**用玄武 LLM——它是 no_agent 脚本。真正用"每日信息汇总 overlay"的是 22:20 全等级路由编译。如要 20:30 也用 LLM → 改 cron 模式为 `agentTurn`（**不**推荐）。

## 已知问题：local 27b triage 180s 超时

**20:30 实测：** 9 parts × 190KB → local 27b 处理超时。但**不**影响产出（`{"ok": true, "date": "2026-06-14", "window": "evening"}`）。

**修法选项：**
- 调小 triage batch（`daily_info_daily_cron.py` 内部参数）
- 跳过 triage（保留 `triage` 段为空）
- 升级 local 27b timeout（从 180s 调 300s+）

**优先级：低**——triage 仅做"预分诊"标注，不是质量门禁。triage 失败 = 没有 confidence/evidence 字段，**不**影响 raw → page pipeline 产出。

## 对其他每日信息汇总窗口的推广

同样的 4 个窗口：

| Window | Cron | 模式 |
|---|---|---|
| morning | 同 pattern (`--window morning`) | no_agent |
| midday | 同 pattern (`--window midday`) | no_agent |
| evening | 20:30 (97ed15dc) | no_agent |
| (合并 3 窗口到 22:20 全等级) | 22:20 (wiki-route-22-20-final) | no_agent + LLM (xunfei/deepseek) |

**模式统一：所有 3 个窗口都是 no_agent 数据汇总；只有 22:20 全等级编译用 LLM。**
