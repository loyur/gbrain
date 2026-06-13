# Wiki 编译模板架构 — `templates/` vs `prompts/`

> 创建：2026-06-12 | 基于领益智造/捷佳伟创编译排查 + 代码溯源

## 核心结论

**`templates/` 目录是人工参考，零代码依赖。编译流水线实际读的是 `prompts/` 目录。**

以下所有文件在 `~/.hermes/skills/rainevo/wiki_manager/` 下。

---

## 一、两个模板系统，互不关联

### 系统 A：`templates/` — 输出结构模板（人工参考）

| 文件 | 说明 |
|------|------|
| `templates/stock_analysis.md` | V3 模板（2026-06-10），定义五章节+附录输出结构 |

**代码引用**：❌ 没有任何 `.py` 文件读取或引用这个目录下的内容。

**用途**：纯人类可读的参考文档。编译时由操作者手动参照（如本次 session 的手动重编译）。

### 系统 B：`prompts/` — LLM 编译指令（实际被调用）

三层结构：

```
prompts/
├── {domain}.md                    # 域级模板（必需，3个域）
├── {domain}/
│   ├── {category}.md              # 类别级 overlay（可选）
│   └── stages/                    # LLM 阶段层 prompt（route/quality/repair 等）
```

**代码引用**：✅ `normalizers.py::_load_prompt(domain, category)` 是唯一加载入口。

---

## 二、加载机制 (`normalizers.py:L109-L120`)

```python
def _load_prompt(domain: str, category: str | None = None) -> str:
    prompt_root = Path(__file__).with_name("prompts")
    # 1) 加载域级模板（必选）
    prompt = (prompt_root / f"{domain}.md").read_text(encoding="utf-8")
    # 2) 如果有 category overlay，拼接在末尾（可选）
    overlay_name = _prompt_overlay_name(category)
    if overlay_name:
        overlay_path = prompt_root / domain / f"{overlay_name}.md"
        if overlay_path.exists():
            overlay = overlay_path.read_text(encoding="utf-8").strip()
            prompt = f"{prompt.rstrip()}\n\n{overlay}\n"
    return prompt
```

调用者：`_build_unified_prompt()` → 被 `stock_merge.py`、`batch.py`、`recompile.py` 调用。

**实际载入效果**（以 `个股分析` 为例）：
1. `prompts/finance.md`（28行）：通用 finance 编译指令（摘要/关键信息/来源锚点/板块归类）
2. `prompts/finance/个股分析.md`（43行）：覆盖层，含 5 大编译铁律 + 输出格式 + 写作风格

---

## 三、两组模板的输出结构差异

| 维度 | `templates/stock_analysis.md` (V3) | `prompts/finance/个股分析.md` (实际) |
|------|-----------------------------------|---------------------------------------|
| 章节标题 | 一、这家公司靠什么赚钱？ | 摘要（一句话定位 + 核心结论） |
|  | 二、现在赚得怎么样？ | 关键信息（表格驱动的核心事实） |
|  | 三、未来增长点在哪？ | 来源锚点（[Sx] 编号列表） |
|  | 四、有什么风险？ | 冲突与待核实 |
|  | 五、现在值得关注吗？ | 板块归类 |
|  | 附录：关键验证点 | （无） |
| 风险分级 | 🔴🟡🟢 三级 | 无 |
| 增长点确定性 | ✅ 高/中高/中/中低/低 | 无 |
| 弹性预测表格 | 有 | 无 |
| 预测 vs 事实分格 | ✅ 前缀 / 弹性预测表格 | 有（铁律第 3 条） |
| 体积门禁 | ≤15KB 上限 20KB | 有（铁律第 5 条） |

---

## 四、各 category 的 prompt 特点

| category | 文件 | 行数 | 关键指令 |
|----------|------|------|---------|
| 个股分析 | `prompts/finance/个股分析.md` | 43 | 5 铁律、输出格式、写作风格、体积门禁、禁止污染/交易 |
| 小作文 | `prompts/finance/小作文.md` | 6 | 追加到每日信息汇总当日页、30 天清理、未验证标记 |
| 宏观分析 | `prompts/finance/宏观分析.md` | 4 | 事件/政策/数据/流动性拆分 |
| 市场热点 | `prompts/finance/市场热点.md` | 4 | 短期 vs 长期、时间窗口 |
| 行业基本面研究 | `prompts/finance/行业基本面研究.md` | 4 | 产业链/竞争格局/供需/景气度 |
| 每日信息汇总 | `prompts/finance/每日信息汇总.md` | 4 | 日期聚合、可二次编译条目 |

约 80% 的 category overlay 仅 4-6 行，只有 `个股分析.md` 用了 43 行（含完整输出规范）。

---

## 五、实际影响

### 如果不了解这个架构

- 修改 `templates/stock_analysis.md` → **不影响实际编译输出**
- 修改 `prompts/finance/个股分析.md` → **直接影响所有个股编译的 LLM 输出**
- 两个地方改不一致 → compiled 页面结构取决于编译方式（手动重编译 vs 自动流水线）

### 修正建议

- ✅ V3 结构已写入 `prompts/finance/个股分析.md`（**done，commit 58b1460**）
- 确保 `_load_prompt` + `_build_unified_prompt` 调用路径正确传递模板 → 已验证，路径正常
- 考虑是否需要为其他 category（宏观分析、行业基本面等）也设计 V3 级别的输出模板
- 确认结构变更后存量页面的兼容性（新旧结构混存 vs 全部重编译）

---

## 六、关联文件

- `normalizers.py:L109` — `_load_prompt()` 函数
- `normalizers.py:L188` — `_build_unified_prompt()` 函数
- `stock_merge.py:L1383` — 个股编译调用 `_build_unified_prompt()`
- `recompile.py:L106` — 批量重编译入口
- `prompts/stages/` — LLM 阶段层 prompt（route/quality/repair，独立于模板系统）
