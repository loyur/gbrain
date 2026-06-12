# 存量个股 Wiki 重编译流程

> 创建：2026-06-12 | 基于领益智造/捷佳伟创重编译实践

## 触发场景

- 主公点名询问某只股票的 compiled 是否用最新模板
- 模板（`templates/stock_analysis.md`）版本升级后
- 发现存量 compiled 文件体积严重超标、格式异常、含污染内容
- 定期巡检发现大量存量落后

## ⚠️ 核心前提

**模板/流水线优化不会自动触发存量页面重编译。** P0-P7 全部 ✅ 只影响新 raw 入库后的增量编译。存量 compiled 页面永远是旧流程产物，直到你显式触发重编译。

**注意（2026-06-12 后）**：`prompts/finance/个股分析.md` 已更新为 V3 结构（commit 58b1460）。这意味着新 raw 入库触发的增量编译会自动输出 V3 格式。但 **存量已编译的页面仍然保持旧格式**，需要单独重编译。

## 诊断步骤

先确认存量页面是否用了最新模板：

1. 读模板：`read_file ~/.hermes/skills/rainevo/wiki_manager/templates/stock_analysis.md`
2. 读目标文件（如 `002600.SZ-领益智造.md`）
3. 对照 8 维度检查（`references/template-compliance-audit.md`）
4. 确认：
   - 是否用 V3 五章节结构
   - Frontmatter 是否精简
   - 体积是否 ≤20KB
   - 是否有 raw 照搬、跨股票污染、交易记录

## 重编译流程

### 1. 确定目标列表

一次处理一个或一批。主公明确指定时精确操作；批量时按优先级排序（持仓 → 频繁查询 → 超体积大）。

### 2. 收集所有 raw 源

两个来源目录都要扫：

```bash
# 按 stock code 的专用目录
ls ~/.hermes/skills/rainevo/memory/MacClaw/finance/raw/stock/{代码}/
# 个股分析/ 目录下所有含该代码/名称的文件
ls ~/.hermes/skills/rainevo/memory/MacClaw/finance/raw/个股分析/ | grep -E "{代码}|{名称}"
```

### 3. 读取 V3 模板

```bash
read_file ~/.hermes/skills/rainevo/wiki_manager/templates/stock_analysis.md
```

模板结构：
```
## 一、这家公司靠什么赚钱？
## 二、现在赚得怎么样？（{报告期}）
## 三、未来增长点在哪？确定性如何？
## 四、有什么风险？严重程度？
## 五、现在值得关注吗？为什么？
## 附录：关键验证点
```

### 4. 编译核心逻辑

由 LLM（推荐 xunfei astron-code-latest）根据 raw 源 + 模板结构生成 compiled 内容，需要：

- **精准摘取**：只摘与目标股票直接相关的段落/数据/观点，不整篇 raw 照搬
- **过滤无关**：其他公司内容、宏观/行业分析、板块周观点全部过滤
- **禁止跨股票污染**：出现其他股票代码/名称的行跳过
- **禁止交易记录**：个人证券买卖记录全部删除
- **Frontmatter 精简**：只保留 title/type/domain/stock_code/stock_name/compiled_at/tags
- **来源锚点精简**：只写 `- [Sx] {简述}`，不列文件路径
- **预测 vs 事实分离**：已确认用 ✅ 前缀，预测放在「弹性预测」表格
- **空章节不占位**：数据不足的章节不写
- **体积 ≤15KB，上限 20KB**（输出后校验）

### 5. 调用 LLM

```python
from wiki_manager.llm_adapter import call_with_fallback
from wiki_manager.llm_stages import _render_stage_prompt

# 推荐直接构造一个完整 compile prompt，一次性调用
response = call_with_fallback(
    system="你是个股分析编译专家...",
    prompt=f"根据以下模板和 raw 源，重新编译 {stock_name}({stock_code}) 的 Wiki 页面...",
    provider="xunfei"  # 或留空走 fallback 链
)
```

编译 prompt 应包含：
- 完整 V3 模板（含章节结构）
- 所有 raw 源的摘录内容（按重要性排序，非全文）
- 明确的分段指令（哪些信息放哪个章节）
- 10 条铁律约束

### 6. 输出与验证

输出路径：
```
~/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/个股分析/{股票代码.SZ}-{股票名称}.md
```

直接 overwrite 现有文件。写入后验证：

```bash
# 体积
wc -c <输出文件>

# Frontmatter 精简度
head -10 <输出文件>

# 模板结构
grep -c "## 一、" <输出文件>
grep -c "## 二、" <输出文件>
# ... 检查 5 个章节全部存在

# 无交易记录
grep -i "成交日期\|委托编号\|证券买入\|融资开仓\|卖出担保品" <输出文件>
```

### 7. 并行处理模式（多只股票）

用 `delegate_task` 的 batch（tasks 数组）模式并行处理：

```python
delegate_task(tasks=[
    {"goal": "按 V3 模板重编译 {stock1}", "context": "...", "toolsets": ["terminal","file"]},
    {"goal": "按 V3 模板重编译 {stock2}", "context": "...", "toolsets": ["terminal","file"]},
])
```

每只股票一个独立 task，各 task 内部读取自己的 raw 源 + 调用 LLM + 写文件 + 自验证。

## 2026-06-12 实践参考

| 指标 | 领益智造 | 捷佳伟创 |
|------|---------|---------|
| 原体积 | 55KB | 39KB |
| 重编译后 | 8.7KB（-84%） | 8.1KB（-79%） |
| 耗时 | 4分21秒 | 1分04秒 |
| 模型 | xunfei astron-code-latest | xunfei astron-code-latest |
| dispatch | delegate_task batch | delegate_task batch |
