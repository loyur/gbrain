---
title: "AI 工作流程（端到端）"
type: "compiled"
domain: "ai"
category: "工作流程"
sources: []
provenance:
  compiled_at: "2026-06-30T00:00:00+08:00"
  final_compile: "llm"
  final_compiler_role: "xuanwu"
  raw_file: "ai/工作流程/B05-AI工作流程.md"
  workflow: "manual_compile"
created: "2026-04-23"
updated: "2026-06-30"
status: "published"
confidence: "high"
generated_by: "xuanwu"

# AI 工作流程（端到端）

## 摘要

将卧龙系统的完整工作流从任务进入到最终收口串为一条单一参考线，覆盖 Recall Gate、语义类型识别、派发、执行、证据包提交、白起复核、知识闭环和收口七大阶段。各环节的详细规范分别由 B01-B04 覆盖，此处只做串联与交叉引用。

## 全景流水线

```
用户输入 → Phase 0: Recall Gate → Phase 1: 语义类型识别 → Phase 2: 派发 → Phase 3: 执行 → Phase 4: 证据包提交 → Phase 5: 白起复核 → Phase 6: 知识闭环 → Phase 7: 收口
```

## Phase 0: Recall Gate（回忆门禁）

每次派工前，卧龙必须先跑三层回忆：

| 层级 | 内容 | 来源 |
|------|------|------|
| L1 | MEMORY.md 铁律与全局约束 | 项目根目录 |
| L2 | 当前 Skill 的 SKILL.md | skills/<skill>/SKILL.md |
| L3 | fusion_recall_brief + .learnings + wiki | memory/fusion_recall_brief.md |

## Phase 1: 语义类型识别（路由预检）

| 层级 | 类型 | 关键词 | 派给 |
|------|------|--------|------|
| L1 | 研究类 | 研究、调研、分析、综述、评估、对比、学习（知识获取）、前沿技术 | 白起 |
| L2 | 编程代码类 | 代码、编程、实现、修复bug、重构、补测试、CI、PR、patch | 张良 |
| L3 | 执行类 | 自动化、配置变更、cron、SQL、文件操作、批处理、巡检 | 项羽 |
| L4 | 问答/澄清类 | 快速问答、澄清、转述 | 卧龙直接响应 |

铁律：无语义类型识别结论不派工；cron/批处理/巡检一律派项羽。

## Phase 2: 派发

| 角色 | 调用模板 | 默认超时 |
|------|----------|----------|
| 项羽 | sessions_spawn(agentId="xiangyu", ...) | 1200s |
| 张良 | sessions_spawn(agentId="zhangliang", ...) | 1200s |
| 白起 | sessions_spawn(agentId="baiqi", ...) | 900s |

### 超时档位

| 档位 | 时长 | 适用场景 |
|------|------|----------|
| 轻量 | 300s | 简单编辑、查询 |
| 修复+验证 | 600s | bug 修复 |
| 中等 | 1200s | 新模块、爬虫、策略 |
| 大型 | 2400s | 系统重构、回测、多文件联动 |
| 外部 I/O | 基础档 × 1.5+ | 爬虫、回测、外部 API |

## Phase 3: 执行

- **项羽**：自动化脚本、配置变更、cron、SQL、文件操作、数据处理
- **张良**：源代码逻辑修改、多文件实现、重构、代码级 bug 修复
- **白起**：独立调研并输出结论，不涉及代码落地时直接产出研究报告

## Phase 4: 证据包提交

目录：`/Users/loyu/.openclaw/workspace/execution_receipt/`，包含 6 个文件：codex.log、exit_code、before.sha256、after.sha256、changed_files.txt、execution_receipt.json。缺件或 exit_code != 0 → 白起直接 fail。

## Phase 5: 白起复核

流程：检查证据包完整性 → 检查 exit_code=0 → 独立运行验证命令 → 输出 verdict。

| verdict | 含义 | 后续 |
|---------|------|------|
| pass | 功能正确 | 卧龙收口 |
| pass-with-note | 通过但有备注 | 白起收口 |
| pass-with-risk | 有风险 | 需主公确认后收口 |
| fail / block | 不通过 | 打回执行者修正 |

## Phase 6: 知识闭环

- pass 收口：结晶写入（1~5 条原子结论 → pending_fusion_write.jsonl）
- fail 收口：失败归因写入 memory/mid-term.md
- 配置/路由变更：同步更新对应文档

## Phase 7: 收口

卧龙执行：确认任务状态 → 必要时 git commit → 归档执行证据 → 主动同步主公。

## 特殊场景：cron 任务流

cron 任务走独立路径：cron 触发 → isolated session → 绑定 xiangyu → 执行 payload → 飞书 announce（不进入白起复核）。

## 红线清单

1. 卧龙不亲自执行；2. 项羽不手写复杂代码；3. 张良只做编程代码；4. 白起不直接实现功能；5. 不绕过白起复核；6. 不泄露密钥；7. 不做未确认的破坏性操作；8. 不混淆两套股票池；9. 交易时间优先稳定。
