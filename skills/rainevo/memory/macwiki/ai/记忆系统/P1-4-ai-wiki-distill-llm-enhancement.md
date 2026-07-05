---
title: "P1-4 AI域Wiki蒸馏LLM增强"
type: "compiled"
domain: "ai"
category: "记忆系统"
sources:
  - "conclusion:2026-05-01:p1-4-ai-wiki-llm"
provenance:
  compiled_at: "2026-06-30T00:00:00+08:00"
  final_compile: "llm"
  final_compiler_role: "xuanwu"
  raw_file: "ai/经验沉淀/P1-4-ai-wiki-distill-llm-enhancement.md"
  workflow: "manual_compile"
created: "2026-05-01"
updated: "2026-06-30"
status: "published"
confidence: "high"
generated_by: "xuanwu"

# 任务经验结晶：P1-4 AI域Wiki蒸馏LLM增强

## 摘要

AI 域 Wiki 蒸馏引入 LLM 综合分析改进的完整记录，包括三层 fallback 设计、域隔离方案和关键配置。

## 核心结论

1. **AI域蒸馏应包含LLM综合分析而非纯索引**
   - 早期实现仅输出索引列表，缺乏LLM对内容的综合理解
   - 改进后：蒸馏结果包含主题分类、关键洞察、关联建议
   - 价值：从"查得到"升级为"看得懂"

2. **LLM调用失败需三层fallback不中断流程**
   - Layer 1: import失败 → 跳过该批次，记录日志
   - Layer 2: API异常 → 降级到备用模型(DeepSeek)
   - Layer 3: 空响应 → 使用原始内容作为fallback输出
   - 原则：宁可降级也不中断，保证流水线连续性

3. **蒸馏新增功能应限定域范围不影响其他域逻辑**
   - 问题：早期改动影响finance域编译输出格式
   - 修复：增加domain参数校验，ai域专用逻辑隔离
   - 验证：finance域编译结果格式保持不变

## 技术细节

### 蒸馏Pipeline架构
```
raw/素材 → hash检查 → LLM蒸馏(opencode-go/deepseek-v4-flash) → frontmatter注入 → compiled/
              ↑
         增量编译：source_memory_id + content hash
```

### 关键配置
- 主模型: opencode-go/deepseek-v4-flash
- 备用模型: deepseek-v4-flash
- 增量状态: `memory/obsidian-export/.state/wiki_compile_state.json`
- Prompt模板: `skills/memevo/prompts/wiki_compile_prompt.md`

## 踩坑记录

| 问题 | 根因 | 修复 |
|------|------|------|
| 编译产物缺少domain字段 | 早期prompt未要求 | prompt模板追加schema约束 |
| generated_by不一致 | 多脚本写入未统一 | 统一为zhangjuzheng-wiki-* |
| finance域被ai域改动污染 | 缺少domain隔离 | 编译脚本增加--wiki参数校验 |
