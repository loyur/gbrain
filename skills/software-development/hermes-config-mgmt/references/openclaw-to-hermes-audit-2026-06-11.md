# OpenClaw → Hermes 全面审计报告

**日期**: 2026-06-11 | **执行**: 朱雀 | **结论**: P0 已修复，P1 待分批执行

## P0 修复清单（已全部完成）

| # | 文件 | 问题 | 修复 |
|---|------|------|------|
| P0-1 | `SOUL.md` L16 | `hermes.json` → 不存在 | 改为 `profile config.yaml` |
| P0-2 | `AGENTS.md` L19-29 | 模型矩阵与 profile config 重复且冲突 | 整表删除 |
| P0-3 | `AGENTS.md` L56/63 | 引用不存在的 `TOOLS.md` | 删除引用 |
| P0-4 | `AGENTS.md` L65 | 引用不存在的 `USER.md` | 改为"Hermes user_profile 自动注入" |
| P0-5 | `roles.md` L7-14 | 模型矩阵与 AGENTS.md 冲突（青龙 fallback 不同） | 整表删除 |
| P0-6 | `memory.md` L17 | `hermes.json` 残留 | 改为 `profile config.yaml` |
| P0-7 | `config.yaml` L376 | `display.language: en` | 改为 `zh` |

## P1 待执行

### Batch 1: config.yaml providers 去重
- `providers` 块（L5-146）与 `custom_providers` 块（L690-819）95% 重复
- 建议删除 `providers` 块，保留 `custom_providers`
- **风险：中** — 需验证 Hermes 启动正常

### Batch 2: Profile config 精简
- 当前每个 profile 500+ 行，大量复制主 config 内容
- 建议精简为 ~30 行 override-only（只保留 model、fallback、delegation 超时、memory 开关）
- **风险：中** — 需逐个验证子会话能正常调用模型
- 建议顺序：qingshe（最简单）→ zhuque → xuanwu → qinglong → baihu

### Batch 3: rules/ 文件精简
- `routing.md`：与 AGENTS.md/gates.md 大量重叠，建议精简 60%
- `roles.md`：朱雀模板/缓存/并行规则已在其他地方定义，建议删除
- `gates.md`：轻剪重复内容
- **风险：低** — 纯 markdown 编辑

### Batch 4: AGENTS.md 流程精简
- 删除已在 rules/ 中定义的红线细则
- **风险：低**

## 关键发现

1. **青龙 fallback 三方不一致**：AGENTS.md 有 `zhipu/glm-5.1`，roles.md 有 `smallcode-local/27b-mtp → zhipu/glm-5.1`，profile config 实际只有 `zhipu/glm-5.1`。根因是模型矩阵在 3 处手工维护。
2. **`MEMORY.md` 放错位置**：OpenClaw 惯例放根目录，Hermes 规范应在 `rules/memory.md`。已迁移。
3. **`hermes.json` 残留引用**：2 处（SOUL.md + memory.md）。这是 OpenClaw 时代的配置文件名，Hermes 用 `config.yaml`。

## 不需要改的文件

- `rules/wiki/*`（6个文件）：格式最佳实践，有正确 frontmatter
- `rules/hermes_layout_policy.md`：目录结构政策，正确
- `rules/wiki_compile_policy.md`：编译策略，正确
- `scripts/review_gate.sh`：Hermes 没有原生 review gate，此脚本必要

## Commit 记录

- `f01878f` — P0 全面 Hermes 化配置文件（OpenClaw 残留清理）
- `0bc6d2c` — MEMORY.md → rules/memory.md（Hermes 规范）
- `ce63add` — 模型 fallback 配置更新 + gitignore processes.json
