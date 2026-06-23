---
name: understand-anything
description: >-
  Use when an OpenClaw agent needs to understand a codebase, repository, or
  knowledge base architecture through the upstream Understand-Anything
  knowledge graph plugin and its eight slash skills.
triggers:
  - "understand-anything"
  - "知识图谱"
  - "代码理解"
  - "理解仓库"
  - "code graph"
  - "knowledge graph"
  - "架构图"
  - "onboarding"
  - "understand"
  - "/understand"
  - "/understand-diff"
  - "/understand-explain"
  - "看代码"
  - "仓库结构"
  - "新仓库"
  - "陌生模块"
---

# Understand-Anything

OpenClaw 的代码库和知识库理解辅助 skill。这是一个薄包装层：真正实现来自上游
`~/.understand-anything-plugin/`，由 `https://github.com/Lum1104/Understand-Anything`
安装到 `~/.understand-anything/repo/` 并通过符号链接暴露。

## 定位

- 默认使用角色：朱雀用于陌生模块研究和方案边界，玄武用于 Wiki、知识图和 onboarding，青龙用于复杂改动前置理解。
- 只读辅助：输出只能作为候选上下文，不替代源码阅读、fresh verification、`scripts/codex_review_gate.sh` 或人工风险判断。
- 产物落盘：上游会在目标仓库写入 `.understand-anything/knowledge-graph.json`、`meta.json` 等运行态文件；这些文件不得提交。
- 更新机制：周日 01:20 的 `understand-anything-update-weekly` 只更新 candidate checkout，激活需人工审核。

## 路由表

| 上游 slash | 触发场景 | 推荐角色 | 需要已有图 | 备注 |
|---|---|---|---|---|
| `/understand` | 第一次接触新仓库，需要建图 | 朱雀、青龙 | 否 | 默认增量；`--full` 强全量；`--auto-update` 启用 hook |
| `/understand-chat` | 对已建图代码库提问 | 朱雀、玄武、青龙 | 是 | 复用图 JSON 做语义检索 |
| `/understand-dashboard` | 需要 web UI 看架构 | 玄武、主公 | 是 | 通过上游 dashboard 打开 |
| `/understand-diff` | PR 评审或改动影响分析 | 青龙、白虎 | 是 | 只作为风险候选，不替代 review |
| `/understand-explain <path>` | 单文件或函数深挖 | 朱雀、青龙 | 是 | 不输出新图，只读图和源码 |
| `/understand-domain` | 业务领域或流程提取 | 玄武、朱雀 | 否 | 适合横向业务流理解 |
| `/understand-knowledge` | 知识库材料转知识图 | 玄武 | 否 | 可作为 Rainevo compiled 候选素材 |
| `/understand-onboard` | 新人 onboarding 文档生成 | 玄武、主公 | 是 | 输出 tour 和解释 |

## 调用方式

Agent 触发后优先使用上游 slash skill，而不是在本 skill 中重复实现：

```text
use understand-anything /understand --language zh <path/to/repo>
use understand-anything /understand-chat "这个模块的核心数据流是什么？"
use understand-anything /understand-diff HEAD~1
```

自然语言也可触发：

```text
用 understand-anything 看下这个新仓库的结构
对比 HEAD 和上一个 commit 的图
```

## 与 CodeGraph 的边界

| 维度 | CodeGraph | Understand-Anything |
|---|---|---|
| 形态 | npm 全局包 + 本地 graph.db | pnpm plugin + slash skills + 知识图 JSON |
| 用途 | 青蛇 SmallCode 受限执行链路的影响检索 | 朱雀/玄武/青龙的仓库理解和架构鸟瞰 |
| 数据 | `~/.hermes/state/smallcode-codegraph/graph.db` | `.understand-anything/knowledge-graph.json` |
| 角色 | 执行期只读后端 | 研究期候选上下文 |

## 禁止事项

- 不修改 `.understand-anything/` 内的上游运行态 JSON。
- 不把知识图当 source of truth；关键判断必须回到源码。
- 不接 SQL、迁移、重启、权限、实盘或高后果 cron。
- 不让青蛇 simple/simple-code tier 跑 `/understand` 建图；青蛇最多在 medium tier 把现有图当只读定位输入。
