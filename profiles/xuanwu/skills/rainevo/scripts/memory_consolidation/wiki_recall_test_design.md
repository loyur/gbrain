# Wiki 召回回归测试方案 (Recall Regression Test Design)

> 设计者：白起 | 日期：2026-04-25
> Verdict: pass-with-note

## 1. 测试目标
验证 `fusion_recall` + `cascade_recall` + `index_memory` 的集成功能，确保 Wiki 知识在召回流程中具备正确的优先级和可靠性。

## 2. 测试环境准备
- 确保 `memory/obsidian-export/wiki/ai/compiled/` 下有测试样本。
- 确保已执行 `python3 skills/rainevo/scripts/memory_consolidation/index_memory.py --domain ai`。

## 3. 测试用例集

### TC-1: 基础 Wiki 命中心跳测试
- **Query**: "卧龙系统总览"
- **预期结果**:
  - 命中 `wiki-ai-a01-卧龙系统总览`。
  - `source_kind` 为 `wiki`。
  - `final_score` 应该较高。

### TC-2: 权重加权验证 (1.2x Multiplier)
- **Query**: 选择一个在 Wiki 和 Daily Memory 中都存在的关键词（如 "Rainevo"）。
- **预期结果**:
  - 对比 `source_kind=wiki` 和 `source_kind=ai_memory` 的 hits。
  - 验证 Wiki hits 的 `final_score` 计算公式中包含了 `WIKI_SCORE_MULTIPLIER` (1.2)。

### TC-3: Cascade Recall 级联回退验证
- **Query**: 一个 L1 (local keyword) 难以命中但 Wiki 存在的生僻词。
- **预期结果**:
  - `cascade_triggered` 为 `true`。
  - `source` 为 `fusion_recall` 或 `wiki_l1_fallback`。
  - 最终结果包含预期的 Wiki 条目。

### TC-4: L2 Drilldown 证据链验证
- **Query**: "Wiki 编译工作流"
- **预期结果**:
  - 命中 Summary 类型的 Wiki 节点。
  - 展开 L2 (使用 `--layers L1,L2`) 能够看到关联的证据（Evidence）或原文片段。

## 4. 手动触发测试命令
```bash
# 测试 fusion_recall (Mode: hybrid)
python3 skills/rainevo/scripts/memory_consolidation/fusion_recall.py recall "卧龙系统" --mode hybrid

# 测试 cascade_recall
python3 skills/rainevo/scripts/memory_consolidation/fusion_recall.py cascade-recall "任务路由" --min-confidence 0.8

# 验证 L1 索引
python3 skills/rainevo/scripts/memory_consolidation/memory_l1_search.py search "记忆系统"
```

## 5. 自动化断言逻辑建议
- 检查 `results` 列表非空。
- 检查 `results[0]['metadata']['source_kind'] == 'wiki'`。
- 检查 `latency_seconds` 不超过阈值（L1 < 0.2s, L3 < 30s）。
