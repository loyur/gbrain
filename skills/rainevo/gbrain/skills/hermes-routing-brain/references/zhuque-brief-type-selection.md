# 朱雀设计简报与根因简报的选用指南

> 朱雀 (zhuque) 有两种简报模板，按任务类型选用。本文件记录选用规则和典型场景。

## 模板速查

| 任务类型 | 选用模板 | 输出终态 | 核心证据 |
|----------|----------|----------|----------|
| **根因调查** — 报错/SIGKILL/行为异常需复盘 | `templates/zhuque_research_brief.md` | `ROOT_CAUSE_FOUND` | 日志/crash trace/launchd/jobs.json |
| **设计方案** — 代码优化/重构/新能力、范围已知 | `templates/zhuque_design_brief.md` | `DESIGN_READY` | 目标文件全量代码 + 需求清单 |

## 决策流程

1. 主公说"研究根因" / "复盘" / "调查为什么 X 失败了" → 根因调查模板
2. 主公说"输出优化方案" / "出统一设计方案" / "XX 项优化落地" → 设计方案模板
3. 任务开始时不确定类型 → 根因调查模板（更保险，可输出 `INCONCLUSIVE` 降级）

## 派工参数差异

| 参数 | 根因调查 | 设计方案 |
|------|----------|----------|
| file 命名 | `/tmp/zhuque_<scope>_<topic>_brief.md` | `/tmp/zhuque_design_<scope>_brief.md` |
| 优先级标记 | `ROOT_CAUSE_FOUND` / `BLOCKED` / `INCONCLUSIVE` | `DESIGN_READY` |
| 输出核心 | 根因定位 + 修复建议 | 代码 diff + 合并策略 + 执行 brief |

## 典型案例

### Rainevo Provider 8 项优化（2026-06-20）
- **场景**：主公确认"全部落地"，范围明确（`plugins/rainevo/__init__.py` 的 8 项优化）
- **选用**：设计方案模板
- **差异点**：不需要日志/crash/jobs.json 证据，需要目标文件完整代码
- **Brief 结构**：优化清单（逐项列现状+改进方向） + 关键证据（文件路径+行数） + 5 段输出要求 + 边界
