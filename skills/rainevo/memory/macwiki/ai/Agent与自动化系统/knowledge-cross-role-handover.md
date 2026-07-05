---
title: "knowledge cross role handover"
type: "compiled"
domain: "ai"
category: "Agent与自动化系统"
sources: []
provenance: {"compiled_at": "2026-06-30T05:11:57+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [], "llm_provider": "deepseek", "raw_file": "macraw/ai/knowledge-cross-role-handover.md",
  "workflow": "wiki_manager.compile"}
created: "2026-06-30"
updated: "2026-06-30"
status: "published"
confidence: "medium"
generated_by: "wiki_manager"
id: "source.knowledge-cross-role-handover"
ingestedAt: "2026-04-23 01:02:48.992000+00:00"
pageType: "source"
sourcePath: "/Users/loyu/.openclaw/workspace/memory/obsidian-export/wiki/ai/compiled/knowledge-cross-role-handover.md"
sourceType: "local-file"
updatedAt: "2026-04-23 01:02:48.992000+00:00"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# knowledge cross role handover

## 摘要

本规范定义了卧龙系统中四个角色（卧龙、项羽、张良、白起）之间的任务交接数据契约与状态管理流程。交接通过 `sessions_spawn` 消息协议实现，执行结果通过 `execution_receipt/` 证据包进行验证，白起复核回路作为质量终环形成闭环。规范覆盖交接消息结构、证据包最低要求、状态流转逻辑（pass/fail/pass-with-note/pass-with-risk）以及执行者与复核者之间的冲突解决机制。

## 关键信息

### 一、交接协议（Handover Protocol）

**1. 派发消息结构要求**

所有通过 `sessions_spawn` 派发的任务消息必须包含以下三要素：

| 要素 | 说明 | 示例 |
|------|------|------|
| 任务目标 | 一句话描述预期产出 | "实现 XX 功能" |
| 执行边界 | 明确允许与禁止范围 | "只修改 src/ 目录，不动配置" |
| 验收标准 | 可执行的验证命令或输出证据 | "pytest 通过 + git diff 无意外改动" |

**2. 路由规则（固定优先级）**

| 任务类型 | 执行者 | 超时 |
|----------|--------|------|
| 快速问答/澄清/结果转述 | 卧龙直接响应 | — |
| 自动化/配置/cron/SQL/文件操作/数据处理 | 项羽 | 600~1200s |
| 批处理/巡检/回填/周期性流水线 | 项羽 | 600~1200s |
| 复杂编程代码（实现/重构/bug修复） | 张良 | 1200s |
| 高质量审查/验收复核/定点研究 | 白起 | 900s |

**3. 关键词硬触发**
- 命中 `代码/编程/实现/修复bug/重构/补测试/CI/PR/patch/diff` → 张良
- 命中 `审核/复核/验收/review/code review/风险评估/研究/调研/定点研究/方案对比/根因分析` → 白起
- 即使文案中出现上述关键词，只要任务载体是 `cron/批处理/巡检/回填/自动化流水线`，一律派项羽

### 二、证据标准（Evidence Standard）

`execution_receipt/` 是所有编程/执行任务的验证基座，位于 `/Users/loyu/.openclaw/workspace/execution_receipt/`。

**必含文件清单**：

| 文件 | 说明 |
|------|------|
| `codex.log` | 执行过程的完整日志 |
| `exit_code` | 执行退出码（0 表示成功） |
| `before.sha256` | 执行前关键文件 SHA-256 |
| `after.sha256` | 执行后关键文件 SHA-256 |
| `changed_files.txt` | 变更文件列表 |
| `execution_receipt.json` | 结构化执行元数据 |

**门禁规则**：
- 缺件 → 白起直接 `fail`
- `exit_code != 0` → 白起直接 `fail`
- 非代码执行任务无硬性 evidence 包要求，但需提供执行结果截图/日志/输出

### 三、状态流转逻辑

**Verdict 四档定义**：

```
pass ──────────→ 直接收口
pass-with-note ─→ 白起备注后收口
pass-with-risk ─→ 需用户确认后收口
fail ──────────→ 打回原执行者修正后复核
```

**流转规则**：
1. 项羽/张良完成任务后，结果进入白起复核
2. 白起检查 evidence 包完整性 + 执行结果正确性
3. `fail`：白起输出具体问题清单 → 打回对应执行者 → 执行者修正 → 再次复核
4. `pass-with-risk`：白起标注风险项 → 卧龙转呈主公确认 → 确认后收口
5. `pass-with-note`：白起输出备注 → 白起自行收口
6. `pass`：白起确认无问题 → 直接收口

**知识闭环门禁**：
- `pass` 收口时提炼 1~5 条原子结论 → 写入 `pending_fusion_write.jsonl`
- `fail` 时将失败归因写入 `memory/*.md`
- 涉及配置/路由/规则变更必须同步写入对应层

### 四、冲突解决机制

**执行者与复核者意见不一致时的处理**：

1. **事实性分歧**（如"代码是否正确"）：白起的判断为最终判断，执行者必须按白起意见修正
2. **方案性分歧**（如"实现方式选择"）：白起可标注 `pass-with-note` 给出建议方案，最终由主公决定
3. **范围性分歧**（如"是否超出任务边界"）：回溯任务派发消息中的执行边界定义，按原始契约判定
4. **连续 fail 循环**：同一任务连续两次 `fail` → 卧龙介入，判断是否需要拆分任务、更换执行者或升级处理

**角色红线（不可逾越）**：
- 项羽禁止手写复杂源代码实现
- 张良只承接复杂编程代码任务
- 卧龙禁止亲自执行任何任务
- 不绕过白起复核直接宣告完成
- 不泄露密钥、token、隐私数据
- 不做未确认的破坏性操作

## 来源锚点

- [S1] `macraw/ai/knowledge-cross-role-handover` (knowledge cross role handover) — `macraw/ai/knowledge-cross-role-handover.md` — 原始分类：Agent与自动化系统

## 板块归类

Agent与自动化系统

## 时间线

### 自动提取时间线

- 2026-04-01 — created: 2026-04-18（来源：[S1] `macraw/ai/knowledge-cross-role-handover` (knowledge cross role handover)）
- 2026-04-01 — provenance: wiki-gap-fill-2026-04-18（来源：[S1] `macraw/ai/knowledge-cross-role-handover` (knowledge cross role handover)）
- 2026-04-01 — updated: 2026-04-18（来源：[S1] `macraw/ai/knowledge-cross-role-handover` (knowledge cross role handover)）
- 2026-04-02 — Updated: 2026-04-23T01:02:48.992Z（来源：[S1] `macraw/ai/knowledge-cross-role-handover` (knowledge cross role handover)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
