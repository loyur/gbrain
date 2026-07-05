---
title: OpenMythos — Claude Mythos 架构的理论重建
type: compiled
domain: ai
category: AI技术与模型
sources: []
provenance:
  compiled_at: '2026-06-28T09:54:48+00:00'
  final_compile: llm
  final_compiler_role: wiki_manager_llm
  llm_attempts:
  - error: ''
    latency_ms: 8211.09
    model: astron-code-latest
    ok: true
    provider: xunfei
  llm_provider: xunfei
  raw_file: macraw/ai/ai-architecture-research/openmythos-rdt-architecture-2026-05-06.md
  workflow: wiki_manager.compile
created: '2026-06-28'
updated: '2026-06-28'
status: published
confidence: medium
generated_by: wiki_manager
date: '2026-05-06'
source: https://github.com/kyegomez/OpenMythos
tags:
- ai-architecture
- transformer
- RDT
- 循环深度
- MoE
- MLA
- research
---
<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# OpenMythos — Claude Mythos 架构的理论重建

## 摘要
OpenMythos 是一个开源项目，目标是从公开文献出发，基于第一性原理推测并重建 Claude Mythos 的底层架构。其核心假设为：**Claude Mythos 采用 Recurrent-Depth Transformer（RDT）架构**，而非传统标准 Transformer。该项目给出了 RDT + ACT 的技术路线、关键机制与参数规模方案，但目前处于纯理论研究阶段，无预训练权重可用。

## 关键信息

### 1. 核心架构：RDT（Recurrent-Depth Transformer）
- **结构流程**：Prelude → Recurrent Block（单层 Transformer 参数循环 T 次）→ Coda
- **Recurrent Block**：在单层上重复执行同一套 Attention + FFN 参数共 T 轮；T 不固定，可通过 ACT 动态停止
- **设计含义**：参数量远小于同层数的标准 Transformer，计算量约等于 T×单层

> [!gap] 此处缺少“Claude Mythos 官方文档/源码”等直接证据，待补充以确认该架构假设是否成立。

### 2. 关键技术机制
- **LTI 注入（线性时不变系统注入）**：每轮循环注入 LTI 信号，通过固定或低秩矩阵为循环状态提供保留路径，用于保持训练稳定、避免梯度爆炸/消失
- **ACT（Adaptive Computation Time）**：模型每轮输出 halting score，累加达到阈值即停止循环；实现“根据输入难度动态调整推理深度”（简单问题少走几轮，复杂问题多走几轮）
- **循环索引嵌入（Position in Depth）**：每轮加入当前循环步数嵌入，帮助模型区分“深度位置”，并与 ACT 配合使用
- **MoE + MLA**：FFN 层使用 MoE 扩展容量；注意力采用 MLA（Multi-Head Latent Attention）进行低秩压缩，提升效率
- **深度 LoRA**：在循环深度维度应用类似 LoRA 的低秩适应，进一步减少参数量同时保持表达能力

### 3. 模型规模与配置
- 给出 **1B 到 1T** 参数量的可配置方案
- 可调参数包括 hidden_dim、循环次数 T、MoE expert 数等

### 4. 评估结论
- **学术价值：高**
  - 基于公开文献的严谨理论重建
  - RDT + ACT 组合在理论上具有吸引力（动态深度、参数效率高）
  - 提供了一种理解前沿闭源模型架构的分析方法论
- **实用性：低**
  - 无预训练权重可用
  - 架构假设尚未经过实际验证
  - 项目处于纯理论研究阶段

## 来源锚点

- [S1] `macraw/ai/ai-architecture-research/openmythos-rdt-architecture-2026-05-06` (OpenMythos — Claude Mythos 架构的理论重建) — `macraw/ai/ai-architecture-research/openmythos-rdt-architecture-2026-05-06.md` — 原始分类：AI技术与模型

## 板块归类
- AI技术与模型

## 时间线

### 自动提取时间线

- 2026-05-06 — date: 2026-05-06（来源：[S1] `macraw/ai/ai-architecture-research/openmythos-rdt-architecture-2026-05-06` (OpenMythos — Claude Mythos 架构的理论重建)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes

