# Skill Frontmatter 接口标准化 — 执行摘要

> 方案 A 落地：在 SKILL.md YAML frontmatter 中增加 `requires`/`ensures` 字段，使每个 skill 的依赖和产出显式化。纯 frontmatter 协议 + 校验脚本，不改框架源码。

## 字段定义

### `requires`: 前置依赖

数组格式，每条为 `"类型:值"`：

| 类型 | 含义 | 示例 |
|------|------|------|
| `skill` | 依赖另一个 skill | `"skill:requesting-code-review"` |
| `module` | 依赖 Python 模块 | `"module:psycopg"` |
| `env` | 依赖环境变量 | `"env:SF_DB_URL"` |
| `tool` | 依赖 Hermes 工具 | `"tool:terminal"` |
| `service` | 依赖外部服务 | `"service:ollama:18085"` |
| `file` | 依赖配置文件 | `"file:AGENTS.md"` |
| `table` | 依赖数据库表（文档用途） | `"table:news_data"` |
| `command` | 依赖系统命令 | `"command:psql"` |

### `ensures`: 产出/影响

| 类型 | 含义 | 示例 |
|------|------|------|
| `output` | 生成结构化输出 | `"output:reports"` |
| `state` | 维护运行时状态 | `"state:memory-l1-index"` |
| `side-effect` | 副作用 | `"side-effect:auto-commit"` |
| `data` | 写入持久化数据 | `"data:brain-pages"` |
| `report` | 生成报告 | `"report:stock-analysis-report"` |
| `wiki` | 维护 wiki 页面 | `"wiki:compiled-page"` |
| `database` | 写入数据库 | `"database:news_data"` |
| `memory` | 写入记忆系统 | `"memory:l1-index"` |

## YAML 格式示例

```yaml
---
name: my-skill
description: "xxx"
requires:
  - "skill:some-other-skill"
  - "env:DATABASE_URL"
  - "tool:web_search"
ensures:
  - "output:report-json"
  - "state:wiki-compiled-page"
---
```

## 试点 Skill（P0 — 5 个）

| Skill | 路径 | requires | ensures |
|-------|------|----------|---------|
| **hermes-agent** | `autonomous-ai-agents/hermes-agent/SKILL.md` | 6 tools + 3 env + 2 files | `state:hermes-agent`, `state:memory-l1-index`, `state:cron-state`, `output:reports`, `data:frontmatter-contracts` |
| **hermes-review-gate** | `software-development/hermes-review-gate/SKILL.md` | `env:HERMES_HOME`, `file:scripts/review_gate.sh`, `skill:requesting-code-review`, `tool:terminal` | `state:review-gate-passed`, `output:commit`, `side-effect:auto-commit`, `report:review-gate` |
| **ingest** | `rainevo/gbrain/skills/ingest/SKILL.md` | 5 sub-skills + 5 tools + `service:gbrain` | `data:brain-pages`, `state:wiki-compiled-page`, `data:memory-l1-index` |
| **news-data-ingest** | `local-imports/news-data-ingest/SKILL.md` | `table:news_data`, `service:postgresql`, `service:ollama:18085`, `env:SF_DB_URL`, `module:psycopg`, `skill:news-data-refine` | `data:news_data-record`, `database:news_data`, `state:llm-preprocessed` |
| **stock-analysis** | `SupremeFormless/stock-analysis/SKILL.md` | 3 skills + `env:SF_DB_URL` + `tool:web_search` + `file:AGENTS.md` | `report:stock-analysis-report`, `output:analysis-pipeline`, `data:wiki-context`, `database:analysis-results` |

## 校验工具

脚本：`~/.hermes/scripts/skill_frontmatter_lint.py`

```bash
# 全量扫描
python3 ~/.hermes/scripts/skill_frontmatter_lint.py

# 扫描单个 skill
python3 ~/.hermes/scripts/skill_frontmatter_lint.py --skill hermes-agent

# cross-reference 检查
python3 ~/.hermes/scripts/skill_frontmatter_lint.py --check-refs

# 全局状态摘要
python3 ~/.hermes/scripts/skill_frontmatter_lint.py status

# JSON 输出
python3 ~/.hermes/scripts/skill_frontmatter_lint.py --json
```

## 状态

- ✅ 256 skills scanned (2026-06-29)
- ✅ 5 skills with requires/ensures (P0 试点完成)
- ✅ 0 ERROR (全部合法通过校验)
- ⚠️ 251 WARN (无 requires/ensures — 预期行为，逐步补充)

## 兼容性说明

- YAML frontmatter 解析器静默忽略未知字段，现有 256 个 skill **不受任何影响**
- 不加 requires/ensures 仅产生 WARN，不报 ERROR
- 后续可扩展到所有 active skill (P1) 和常用 disabled skill (P2)

## 相关文件

| 文件 | 说明 |
|------|------|
| `scripts/skill_frontmatter_lint.py` | 校验脚本 |
| `docs/plans/skill-frontmatter-standardization-and-cron-fingerprint-skip.md` | 完整设计文档 |
| `reports/skill-frontmatter-status.md` | 当前全量扫描报告 |
