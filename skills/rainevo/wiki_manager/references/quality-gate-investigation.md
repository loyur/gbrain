# Quality Gate 失败排查参考

> 排查 `quality_gate_hard_blocked` 记录的标准化流程

## 触发场景

编译日志（`macwiki/{domain}/log.md`）中出现：
```
- `{raw_path}` → 失败：quality_gate_hard_blocked
```

## 排查四步流程

### Step 1: 确认文件路径

Log 中记录的 raw 路径相对于 `macraw/` 仓库根。但注意：
- 有些 log 条目带 `raw/` 段（如 `finance/raw/每日信息汇总/...`），实际文件在 `macraw/finance/raw/每日信息汇总/...`
- 有些 log 条目不带 `raw/` 段（如 `ai/raw/hermes-session/2026-06-29/...`），实际文件在 `macraw/ai/raw/hermes-session/...`
- 部分 log 中编译运行时间与 raw 文件创建日期不同（compiled 运行时间 ≠ raw 文件日期）

**查找命令：**
```bash
# 按文件名片段搜索
find ~/.hermes/skills/rainevo/memory/macraw -name "*<关键词>*" -type f 2>/dev/null

# 按 news_data_id 搜索（finance 域常见）
find ~/.hermes/skills/rainevo/memory/macraw -name "*125682*" -type f 2>/dev/null
```

### Step 2: 读取 raw 文件

```bash
cat <找到的文件路径>
```

检查：
- 文件是否为空或接近空（< 10 行）
- YAML frontmatter 是否存在、完整
- 正文是否有实质信息
- 是否有 URL 编码乱码（`%23`、`%E6` 等）在标题/内容中

### Step 3: 对照 quality gate 的 10 个 blocking codes

质量门禁 `prompts/stages/quality_gate.md` 定义以下 blocking codes：

| Code | 含义 | 触发条件 |
|------|------|---------|
| `unsupported_fact` | 正文断言在 raw 中找不到对应 | LLM 编译体编造了 raw 没有的信息 |
| `wrong_category` | 分类与 raw 实际内容不符 | 路由判断的分类错了 |
| `wrong_stock_target` | 股票归属判断错误 | 个股分析跳到错误股票 |
| `cross_stock_pollution` | 跨股票污染 | 一只股票的 raw 被编入另一只的 compiled |
| `private_trade_record_leak` | 私密交易记录泄露 | raw 含交易记录被编入 compiled |
| `missing_source_anchor` | 缺少来源锚点或 [Sx] 标记 | compiled 体没有标明每条信息的出处 |
| `stale_or_conflicting_unmarked` | 未标注的过期或冲突信息 | 矛盾数据无标注 |
| `section_schema_failed` | 缺少必需 section | 缺少 `## 摘要` 或 `## 来源锚点` |
| `too_much_raw_copy` | 照搬 raw 原稿过多（>30%） | compiled 体与 raw 原文高度相似 |
| `manual_notes_overwritten` | Manual Notes 被覆盖或修改 | 手动编辑的内容被 LLM 覆盖 |

**自动降级规则**（总分 ≥50 仍 blocking）：
1. `private_trade_record_leak: true`
2. `hallucination_risk: high`
3. `category_correct: false`
4. 缺少 `## 摘要` 或 `## 来源锚点`

### Step 4: 判断内容质量 + 归类误判原因

#### 确实低质量的信号
- **文件过短**（< 30 行，无实质信息）
- **助理消息为空**（hermes-session raw：cron session 的 assistant 输出为空，说明无信息产出）
- **纯 raw 照搬**（raw 本身就是原文，不做编译直接入库）
- **重复内容**（全文无新增信息量）
- **建议**：标记为「建议忽略」，raw 源头加过滤逻辑

#### 可能误判的信号
- **`too_much_raw_copy` 误触**：raw 文件本身来自知识星球/研报传声，原文就是简短摘要。LLM 编译体必然与 raw 高度相似 → 照搬率 > 30% blocking。实际上内容有信息量（行业研判、标的推荐），不应被 gate 阻。
- **URL 编码字符干扰**：文件名含 `%23%E6%AE%B5%E5%AD%90%23` 等编码字符，raw_bundle 传给 LLM 时可能带编码乱码，LLM 误以为内容有问题。
- **短内容偏见**：文件虽短（30-40 行）但信息密度高。LLM 在"来源覆盖"和"结构完整性"维度打低分，但内容实质性强。
- **session raw 误入**：hermes-session raw 是原始会话归档，不应被 wiki 编译扫描。它本身是 meta/日志类文件，不是知识内容。应在编译管线入口过滤 `ai/raw/hermes-session/` 目录。

## 处置选项

| 结论 | 建议 |
|------|------|
| ✅ 内容正常，误判 | 重试编译（清理 URL 编码文件名/降 gate mode 为 soft/shadow/确认太像原文是正常行为） |
| ❌ 确实低质量 | 标记为「建议忽略」；考虑在 raw 采集侧或编译入口侧加过滤 |
| ⚠️ 需进一步判断 | 报告给主公，附 raw 文件内容 + 怀疑的 blocking code 分析 |

## 误判常见模式（2026-07-04 验证）

| 文件类型 | 误判可能性 | 典型 blocking code | 建议 |
|---------|-----------|-------------------|------|
| 知识星球传声（短摘要） | ⚠️ 高 | `too_much_raw_copy` | 这是正常行为，不应 gate 阻断 |
| hermes-session raw（空助理） | ❌ 确实低质量 | `hallucination_risk: high` | 应排除在 wiki 编译扫描范围外 |
| 带 URL 编码文件名 | ⚠️ 中 | 多种 | 在入库时做一次 URL 解码 |
| 二维码/图片 raw（无文字） | ❌ 确实低质量 | 多种 | 应在采集侧加过滤 |
