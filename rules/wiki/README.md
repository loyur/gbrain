---
title: Wiki 规则体系
type: index
domain: rules
category: wiki
created: 2026-05-17
date: 2026-05-17
tags: [wiki, rules, index, rainevo]
---

# Wiki 规则体系

> 核心原则：人机共读。AI 整理维护，人阅读判断。
> 规则是 wiki 知识库的核心，优先级高于任何单次编译任务。

## 文件索引

> 来源：各文件规则从 `skills/rainevo/wiki_manager/` 模块代码中提取。
> 具体来源标注在每个文件头部。

| 文件 | 内容 |
|------|------|
| `compile_prompts.md` | LLM 编译 prompt 模板与约束 |
| `scenario_map.md` | 常见操作场景到文件/命令/验收标准的快速入口 |
| `page_structure.md` | 页面结构标准（frontmatter / sections / markers） |
| `quality_gates.md` | 健康检查阈值（staleness / schema / contradictions） |
| `thesis_standards.md` | 论据链与矛盾检测规范 |
| `cross_references.md` | 关联化规范 |

## 核心分层

| 层 | 目录 | 维护者 | 特性 |
|---|------|--------|------|
| 原始资料 | `raw/` | 人挑选→AI 入库 | 只读，不改 |
| 知识库 | `compiled/` | AI 整理→人阅读 | 人机共读 |
| 规则 | `rules/wiki/` | 人制定→AI 遵守 | 唯一权威 |
