---
title: Wiki 论据链标准
type: procedure
domain: rules
category: wiki
created: 2026-05-17
date: 2026-05-17
tags: [wiki, thesis, evidence, contradictions, rainevo]
---

# Wiki 论据链标准

> 由 `compiler.py` `_ensure_thesis_section` / `thesis_tracker.py` 维护
> **当前状态：P0-2 落地后生效，部分检查仍在代码中实现**

## Canonical Stock 论据结构

来源：`heal_canonical_sections.py` canonical sections 定义、`compiler.py` `STOCK_CANONICAL_PAGE_KIND`

### 看多/看空逻辑

每条逻辑需附带证据来源引用：
```
- 逻辑描述 [S1][S2]
```

来源引用格式：
- `[S1]` 对应 `provenance.raw_files` 列表中的第一个 raw 文件
- `[S2]` 对应第二个 raw 文件

### 风险因素

```
- 风险描述（状态：[已触发/未触发/待验证]）
```

### 退出条件

```
- [触发条件] — 初始设定于 YYYY-MM-DD
```

## 矛盾检测规则

来源：`compiler.py` 编译流程中调用 `detect_thesis_contradictions`（`L1702-L1716`）

在新 raw 入库编译时，编译器自动执行矛盾检测：

1. **扫描 theses** — 对比新 raw 与现有 compiled 结论
2. **新数据支持 thesis** → 标记 `reinforced`
3. **新数据削弱 thesis** → 标记 `weakened`，写入 `provenance.contradictions`
4. **新数据否定 thesis** → 标记 `invalidated`

检测结果写入：
- `provenance.contradictions` — 矛盾报告字典
- theses log（通过 `append_thesis_log`）

## 保存记录

来源：`compiler.py` 编译后 thesis 处理

```python
if thesis_report.get("contradictions") or thesis_report.get("new_risks") or thesis_report.get("exit_triggers"):
    provenance["contradictions"] = thesis_report
    append_thesis_log(thesis_report)
```

## 确保论据章节

来源：`compiler.py` `_ensure_thesis_section`

每个 canonical stock compiled 文件在生成时通过 `_ensure_thesis_section` 确保：
- 已存在 `## 当前有效结论` 章节
- 已存在 `## 冲突与待核实` 章节
- 必要时补充占位内容
