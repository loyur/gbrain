---
title: "knowledge b03 白起复核回路"
type: "compiled"
domain: "ai"
category: "Agent与自动化系统"
sources: []
provenance: {"compiled_at": "2026-06-30T03:58:22+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25168.8, "model": "glm-4.7",
        "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 7596.92, "model": "deepseek-v4-flash",
        "ok": true, "provider": "deepseek"}], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-b03-白起复核回路.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-b03-白起复核回路"
ingestedAt: "2026-04-23 01:02:35.646000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-b03-白起复核回路.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:02:35.646000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge b03 白起复核回路

## 摘要

白起复核回路是卧龙系统中连接“执行”“验收”“沉淀”的关键节点，通过强制门禁机制确保执行结果的可验证性。该回路以标准化的证据包为审核依据，采用 pass、fail、pass-with-note、pass-with-risk 四档 verdict 实现质量分级管控，并通过知识闭环规则将任务结果沉淀为可复用的原子知识。从系统设计角度看，白起复核回路不仅承担质量门禁职能，还通过 verdict 控制任务的收口与返工方向，最终将完成的任务转化为系统知识库的一部分，形成完整的“执行—验收—沉淀”闭环。

## 关键信息

### 一、证据包门禁机制

白起复核回路以标准化的证据包作为审核基础，体现了可验证性工程实践的核心原则。证据包目录固定为 `/Users/loyu/.openclaw/workspace/execution_receipt/`，其中必须包含六项文件：codex.log、exit_code、before.sha256、after.sha256、changed_files.txt 以及 execution_receipt.json。门禁规则具有强制性特征：任何文件缺失或 exit_code 不等于 0，白起均直接给出 fail verdict。这一设计确保了复核过程的可追溯性和执行结果的不可否认性。

**核心观点**：证据包门禁通过文件清单约束和退出码校验，为复核回路提供了客观、可量化的准入标准。

**支撑论据**：素材明确指出“缺件，或者 exit_code != 0，白起直接给出 fail”，体现了二元判断逻辑的刚性约束。

### 二、verdict 四档质量体系

白起复核回路采用四档 verdict 体系实现质量判断的精细化分级。该体系包括：
- **pass**：功能正确、审核通过、可直接收口
- **fail**：审核不通过、打回修正
- **pass-with-note**：通过但有备注、由白起收口
- **pass-with-risk**：通过但有风险、需用户确认后收口

这一分级设计使复核结论不仅是质量判断，更成为后续动作的分流规则，确保不同质量状态的任务获得差异化的处理路径。

**核心观点**：四档 verdict 体系实现了质量判断与后续动作的联动，避免了单一 pass/fail 二元判断的粗粒度局限性。

**支撑论据**：素材指出“这 4 档 verdict 既是质量判断，也是后续动作的分流规则”，明确揭示了 verdict 的双重功能定位。

### 三、复核流程的结构化设计

白起复核流程遵循严格的设计顺序：执行者提交证据包 → 白起检查完整性 → 检查 exit_code → 若门禁未通过直接 fail → 若通过则输出 verdict → 根据 verdict 决定后续动作。这一流程体现了“形式审核先于实质审核”的设计原则，确保基础条件不满足时不会浪费资源进行深度审核。同时，流程明确区分了门禁检查与质量审核两个阶段，体现了审核活动的层次性。

**核心观点**：复核流程的结构化设计通过“先形式后实质”的审核顺序，优化了复核效率并确保了审核的完整性。

**支撑论据**：素材明确列出六步顺序，并强调“白起不是形式化盖章，而是执行结果进入最终收口前的独立审核节点”。

### 四、verdict 闭环动作映射

四档 verdict 与后续闭环动作形成明确的一一对应关系：
- **pass** → 直接收口
- **fail** → 打回执行者修正后再复核
- **pass-with-note** → 白起收口
- **pass-with-risk** → 需用户确认后收口

这一映射关系通过表格形式固化，确保不同 verdict 触发的后续动作无歧义、可预期。素材强调“这套闭环保证了风险不会被静默带过，也保证了不合格结果不会直接进入完成态”。

**核心观点**：verdict 与闭环动作的明确映射消除了质量审核后的动作不确定性，实现了从判断到执行的平滑过渡。

**支撑论据**：素材通过表格形式清晰列出 verdict 与动作的对应关系，体现了系统设计的规范性要求。

### 五、知识闭环门禁机制

白起复核回路在完成质量审核职能后，叠加了知识沉淀的门禁要求：
- 对于 **pass** 收口的任务：要求提炼 1-5 条原子结论并写入 `pending_fusion_write.jsonl`
- 对于 **fail** 任务：要求将失败归因写入 `memory/*.md`
- 若涉及配置、路由、规则变更：必须同步写入对应层

这一机制将复核回路的功能边界从“判定完成”延伸到“知识生产”，强调通过和失败的任务均应转化为可复用知识。

**核心观点**：知识闭环门禁将任务结果转化为系统知识资产，实现了复核回路的增值功能，确保组织知识在每个任务周期后持续积累。

**支撑论据**：素材明确指出“还负责把任务结果沉淀为后续可复用的知识”，并列举了 pass 和 fail 两种情境的具体沉淀要求。

## 来源锚点

- [S1] `macraw/ai/knowledge-b03-白起复核回路` (knowledge b03 白起复核回路) — `macraw/ai/knowledge-b03-白起复核回路.md` — 原始分类：Agent与自动化系统

## 板块归类

- Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b03-白起复核回路` (knowledge b03 白起复核回路)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-b03-白起复核回路` (knowledge b03 白起复核回路)）
- 2026-04-02 — Updated: 2026-04-23T01:02:35.646Z（来源：[S1] `macraw/ai/knowledge-b03-白起复核回路` (knowledge b03 白起复核回路)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
