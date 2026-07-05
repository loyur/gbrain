---
title: "Wiki知识库深度整合研究报告"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources: []
provenance:
  compiled_at: "2026-06-30T00:00:00+08:00"
  final_compile: "llm"
  final_compiler_role: "xuanwu"
  raw_file: "ai/经验沉淀/wiki-integration-research-report.md"
  workflow: "manual_compile"
created: "2026-04-25"
updated: "2026-06-30"
status: "published"
confidence: "high"
generated_by: "xuanwu"

# 个人 Wiki 知识库深度整合研究报告

## 摘要

对 AI Wiki 和 Finance Wiki 的知识库整合研究，涵盖 Wiki 在记忆系统中的定位、召回机制设计、维护治理方案，以及与经验结晶（mem0）的整合路径。

## 1. Wiki 在记忆系统中的定位

- **AI Wiki (L0/L1)**: 系统宪法。存储跨会话、跨任务的绝对铁律（路由、角色、底线）。
- **Finance Wiki (L1)**: 领域百科。存储行业分析框架、交易规则细节、宏观变量监控指标。
- **定位结论**: Wiki compiled 应作为 L1 级召回来源，高于 mem0 的碎片化经验。Wiki 负责"规则与框架"，mem0 负责"个案与教训"。

## 2. AI Wiki 现状评估

- 结构完整，核心文件（A01-A03）清晰定义了卧龙系统的运作方式
- 结论：Pass
- 改进建议 (P2): 增加 Emergency Playbooks（API 529、Codex 超时等故障排查手册）；同步 AGENTS.md 变更

## 3. Finance Wiki 现状评估

- 交易规则部分（持仓股票池）非常详实
- 宏观分析和行业研究多为空壳模板，数据新鲜度不足
- 结论：Pass-with-risk
- 改进建议 (P1): 数据自动化回填；风险管理参数中心化维护

## 4. 召回机制设计

- memory_search 生效方案：将 corpus=wiki 路径指向 memory/obsidian-export/wiki/*/compiled/
- 自动 Fallback：fusion_recall 相似度 < 0.7 时触发 Wiki 全文检索
- 铁律优先原则：系统/路由类查询强制路由至 AI Wiki L0 节点

## 5. 维护治理方案

- 更新频率：每日 cron 自动 compile，每周日质量巡检
- 晋升机制：经验原子被引用 > 3 次或标记 High Importance 时自动生成 Wiki Raw
- 回归测试 (P2): Wiki 编译后自动运行黄金 Query 集合验证召回结果

## 6. 与经验结晶（mem0）的整合

- pending_fusion_write 是 Wiki 的预备役
- Wiki 是 pending_fusion_write 的升维终点
- 落地 index_wiki_to_gbrain.py 实现 Wiki 内容的向量化检索

## 落地优先级

### P0（基础设施 - 1-2天）
1. 修正召回路径，解除对 compiled/ 的过滤
2. AGENTS.md 同步脚本接入 Wiki compile 流水线

### P1（核心功能增强 - 3-5天）
1. 落地 index_wiki_to_gbrain.py
2. 启用 Finance Wiki 宏观/热点自动回填流水线
3. 建立 wiki_promoter.py 经验晋升脚本

### P2（质量优化 - 持续）
1. 编写 AI Wiki 应急排查 Playbook
2. 建立 Wiki 召回回归测试集
