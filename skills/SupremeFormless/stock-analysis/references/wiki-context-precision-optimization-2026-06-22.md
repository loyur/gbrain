# wiki_context 提取精度优化方案（朱雀 2026-06-22）

## 问题现象

高测股份（688556.SH）分析报告：
- Part 1 行业概念引用化工数据（化学制品 BK0538），实际主营为光伏设备
- Part 2 基本面 key_info 混杂信捷电机等无关信息

## 根因确认

爬虫→raw→compile 链路正常（compiled_at 2026-06-22T08:26:17Z，10 个 raw 源文件）。
问题在 pipeline 的上下文提取层。

## 优化改动（commit c4600b60）

### 1. industry_concept.py 行业映射精准化

- 新增 `_extract_stock_taxonomy(code, stock_name, compiled_dir)`：从个股 compiled 页 frontmatter `板块归类` 提取 taxonomy tags
- 新增 `_CONCEPT_ALIASES` 别名表（光伏→光伏/光伏设备/光伏-行业分析/太空光伏等）
- `_scan_industry_pages()` 改为加权评分制（`_score_industry_page()`）

### 2. wiki_context.py key_info 去噪

- 扩展 `_SECTION_HEADINGS["key_info"]`：增加数字编号模式 + taxonomy 关键词
- 新增 `_extract_numbered_sections()` 匹配 `### 1. xxx` 格式
- 去噪：过滤含非目标股票 A 股代码的句子
- `_find_related_pages()` 引入评分制，related_stocks-only 不再足以入选

### 3. 评分规则

| 类型 | 分值 |
|------|------|
| 文件名精确匹配 query | +100 |
| frontmatter concept/tag 精确匹配 | +80 |
| title 含 query | +70 |
| path/stem 含 query | +60 |
| 正文 H1-H3 含 query | +50 |
| 所在目录是 candidate_dirs | +40 |
| 正文核心段含 stock_name/code | +30 |
| related_stocks 含 code | +20 |
| placeholder/素材不足 | -120 |
| 只在 related_stocks 出现 code | -100 |
| query 与 category 冲突 | -80 |
| 入选阈值 | ≥60（或 ≥40 且正文明确含 stock_name/code） |

### 4. stock_fundamental.py

- wiki_key_info 后新增过滤：非目标股票的 A 股代码替换为 `...`

## 验证

- 高测股份：行业=光伏，定位=光伏切片设备龙头三重驱动 ✅
- 贵州茅台：行业=白酒，定位=高端白酒龙头 ✅

## 排查 Checklist

当个股分析报告中行业/基本面信息不准确时：
1. 确认 compiled 页 provenance（raw_files、compiled_at）
2. 确认 raw 页最近更新时间（`ls -lt .../finance/raw/stock/<code>/`）
3. 确认 cron 运行状态（`hermes_cron_lookup.py --include-crontab`）
4. 检查 wiki_context 提取逻辑的 heading 匹配是否覆盖该页结构
5. 检查 industry_concept 评分是否正确匹配行业目录
