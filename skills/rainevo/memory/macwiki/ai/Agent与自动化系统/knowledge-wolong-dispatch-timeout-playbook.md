---
title: "knowledge wolong dispatch timeout playbook"
type: "compiled"
domain: "ai"
category: "Agent与自动化系统"
sources: []
provenance: {"compiled_at": "2026-06-30T05:12:14+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-wolong-dispatch-timeout-playbook.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-wolong-dispatch-timeout-playbook"
ingestedAt: "2026-04-23 01:04:55.606000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-wolong-dispatch-timeout-playbook.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:04:55.606000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# 卧龙调度超时管理 playbook

## 摘要

本 playbook 建立了一套针对卧龙调度系统的超时控制与任务派发标准化流程，旨在将“任务拆解—派发—超时控制—升级复盘”整合为可复现的稳定操作规范。系统通过明确角色边界（卧龙、张良、项羽、白起）的职责划分，配合四段式拆解方法与三问前置审查机制，降低任务执行风险。超时处置采用分级策略，从单次超时不换人、连续超时强制决策、到固定复核回路的三层递进结构，确保任务可追溯、可控制。本规范适用于卧龙（main）系统，版本更新至2026年4月16日。

## 关键信息

### 一、角色边界与路由决策机制

卧龙系统的核心设计原则是“调度权与执行权分离”。卧龙作为调度中枢，负责问题回答、任务拆解、路由派发与进度收口，但不亲自执行写任务或落盘实现。这一边界划分确保了调度决策的独立性与专业性，避免角色混淆导致的效率损失。

角色路由遵循固定优先级决策树：
- **纯问答类任务**：由卧龙直接回复
- **编程、代码、重构及多文件实现任务**：派发至张良
- **复核、研究、学习及多文件综合分析任务**：派发至白起
- **其余执行类任务（配置、自动化、数据处理等）**：派发至项羽

三类执行角色完成后，均须进入白起复核回路，形成闭环质量控制。

特殊预审触发条件：涉及 cron、配置、部署、数据库、权限或实盘操作的任务，须先经白起预审，体现安全优先的设计理念。

### 二、三问前置审查与四段式拆解方法

**三问前置审查**是防止模糊指令进入执行阶段的关键闸门：
1. 需明确最终可验证交付结果
2. 识别资金或权限相关的风险点
3. 确立验收标准与验证命令

三问中任一项无法清晰作答时，系统强制要求补充信息后再行派工，从源头减少返工与超时风险。

**四段式拆解方法**为每个子任务提供标准化框架：
- **任务目标**：一句话描述
- **执行边界**：明确允许与禁止范围
- **验证标准**：规定必须提供的命令结果或输出证据
- **超时上限**：按任务类型预设分钟数

拆解粒度遵循“单次上下文闭环”与“依赖明确无环”原则，能并行则并行，但写入范围不可冲突，确保任务可分解性与可执行性的平衡。

### 三、角色差异化的超时设置矩阵

超时配置依据角色能力与任务复杂度进行差异化设计：

| 角色 | 任务类型 | 超时上限 |
|------|----------|----------|
| 项羽 | 执行类（含外部 I/O、cron、数据回填或配置变更） | 10-20 分钟 |
| 张良 | 编程任务（涉及重构或兼容性需求） | 15-20 分钟 |
| 白起 | 纯阅读复核 | 5 分钟 |
| 白起 | 代码复核加本地验证 | 8 分钟 |
| 白起 | 需补充外部证据 | 10 分钟 |

超时非失败，超时后执行者必须回传：已完成进度、已落地改动、下一步建议（续跑、拆分或升级）。这一设计将超时转化为信息交换节点而非阻断事件，保持流程流动性。

### 四、分级超时升级处置与复核回路

**超时升级三级递进策略**：
1. **首次超时**：不换人，依据回传证据判断能否收口，不能则补发短任务续跑
2. **连续两次超时**：强制要求三选一（拆任务、延长时限、升级处理）并说明理由
3. **固定复核回路**：项羽或张良任一路径执行完成后，均须白起独立复核

**白起复核结论四档**：
- `fail`：打回原执行者修正
- `pass-with-risk`：打回原执行者修正
- `pass-with-note`：由白起自行收口
- `pass`：直接收口

该结构确保任务风险始终可控，避免单点超时演变为系统性阻塞，同时通过明确的复核标准保证交付质量。

### 五、模型层级与回退策略

卧龙系统采用四角色四模型的分层架构，每个角色绑定专属模型，无自动 fallback 切换机制。这一设计是有意为之的“锁定”策略——确保角色能力边界清晰、行为可预测。

> 模型配置以运行态 `openclaw.json` 为准。此处不再维护副本。

### 六、降级触发条件

虽然系统设计上不使用自动模型降级，但以下情况会触发“任务级降级”——将任务从高阶角色降级到低阶角色处理：

| 触发条件 | 降级动作 | 示例 |
|----------|----------|------|
| 张良任务连续 2 次 fail | 卧龙评估是否拆分后派项羽执行简单部分 | 大型重构拆为配置变更（项羽）+ 核心逻辑（张良） |
| 白起复核超时 2 次 | 卧龙自行评估或降级为 `pass-with-risk` | 非关键任务的审查可接受降级 |
| Provider 完全不可用 | 卧龙标记任务阻塞，通知主公 | OpenAI API 全面中断时 |
| 任务实际复杂度低于预期 | 卧龙在派发前重新评估路由 | 原判断为“复杂编程”实际只需改配置 |

**降级红线**：
- 张良任务**不可**降级到卧龙执行（卧龙禁止亲自写代码）
- 白起复核**不可**跳过（不绕过白起直接宣告完成）
- 降级决策必须由卧龙做出，子 agent 不可自行降级

### 七、级联故障预防

级联故障指单个子 agent 故障导致整个任务链路阻塞的情景。系统通过以下机制预防：

**1. Verdict Loop 作为熔断机制**
白起复核回路的四档 verdict 本身就是熔断器：
- `fail` → 阻断错误结果流向下游，强制修正
- `pass-with-risk` → 在风险可控前提下允许继续，但标记风险项
- 连续 fail 循环（≥ 2 次）→ 卧龙介入升级处理，打破死循环

**2. 超时分级策略**
- 单次超时不换人（避免因偶发延迟频繁切换执行者）
- 连续超时强制升级（2 次超时后必须三选一：拆/延/升）
- 超时后必须回传进度信息，将超时从“阻断事件”转化为“信息交换节点”

**3. 角色隔离防止故障扩散**
- 子 agent 之间无直接通信，全部通过卧龙中转
- 一个子 agent 的故障不会直接影响另一个子 agent 的执行
- 卧龙作为调度中枢是单点，但其职责仅为路由（轻量），故障概率低

**4. 证据包门禁作为质量闸门**
- `exit_code != 0` 或证据包缺件 → 白起直接 `fail`
- 阻止不完整的执行结果进入下游流程

## 来源锚点

- [S1] `macraw/ai/knowledge-wolong-dispatch-timeout-playbook` (knowledge wolong dispatch timeout playbook) — `macraw/ai/knowledge-wolong-dispatch-timeout-playbook.md` — 原始分类：Agent与自动化系统

## 板块归类

Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-16（来源：[S1] `macraw/ai/knowledge-wolong-dispatch-timeout-playbook` (knowledge wolong dispatch timeout playbook)）
- 2026-04-01 — updated: 2026-04-16（来源：[S1] `macraw/ai/knowledge-wolong-dispatch-timeout-playbook` (knowledge wolong dispatch timeout playbook)）
- 2026-04-01 — 本 playbook 建立了一套针对卧龙调度系统的超时控制与任务派发标准化流程，旨在将“任务拆解—派发—超时控制—升级复盘”整合为可复现的稳定操作规范。系统通过明确角色边界（卧龙、张良、项羽、白起）的职责划分，配合四段式拆解方法与三问前置审查机制，降低任务执行风险。超时处置采用分级策略，从单次超时不换人、连续超时强制决策、到固定复核回路的三层递进结构，...（来源：[S1] `macraw/ai/knowledge-wolong-dispatch-timeout-playbook` (knowledge wolong dispatch timeout playbook)）
- 2026-04-02 — Updated: 2026-04-23T01:04:55.606Z（来源：[S1] `macraw/ai/knowledge-wolong-dispatch-timeout-playbook` (knowledge wolong dispatch timeout playbook)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。

## Manual Notes

- 待补充：该 playbook 中废弃的 `acpx` 与 `runtime="acp"` 机制的具体历史背景与迁移过程，可供后续系统演进参考
- 待验证：超时上限的具体数值是否与实际任务复杂度统计匹配，建议基于运行数据周期性校准
- 观察点：白起复核回路中的 `pass-with-note` 与 `pass` 边界判定标准在不同执行者间的一致性
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
