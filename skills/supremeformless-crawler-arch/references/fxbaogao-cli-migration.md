# fxbaogao CLI 迁移参考

## 现有浏览器爬虫问题（2026-06-22 实际观测）

- `fxbaogao_crawler.py` 用 CloakBrowser/Playwright 登录 → 翻页 → 抓详情
- preprocess_lock 排队导致 300s 超时（其他爬虫进程占锁 + Playwright EPIPE 崩溃）
- 需要 FXBAOGAO_PHONE/PASSWORD 登录 + storage_state 管理

## CLI 能力（已验证）

```bash
# 搜索
fxbaogao search "光模块 800G AI算力" --time last1day [--json]
# 返回：reportId\ttitle\torgName\tpubTime\turl（tab 分隔）

# 段落 + summary
fxbaogao paragraph <reportId> --keyword <kw> [--json]
# 返回 JSON：{code, data: {title, paragraphs[], summary}}
# summary 是结构化 markdown（核心观点/行业背景/财务/风险）
# keyword 必填，不带 keyword 返回 auth error
# 同一篇用 2-3 个 keyword 各调一次可覆盖大部分内容

# PDF
fxbaogao pdf-url <reportId>        # 部分 ID 返回空
fxbaogao download <reportId> --dir <dir>  # 部分 ID "no PDF download URL found"

# 环境变量
FXBAOGAO_API_KEY=sk-...  # 必需，已配置在 ~/.hermes/.env
```

## 迁移改造要点

1. **替换数据获取层**：`_fetch_report_list` → 调 CLI `search --json`；`_fetch_detail` → 调 CLI `paragraph --json`
2. **多关键词组合覆盖热门**：固定关键词列表（AI/半导体/新能源/消费/医药/金融/周期/军工等 + "每日精选"），每个关键词 search 取 top N，合并去重
3. **去重**：reportId 去重 + news_data msg_id ON CONFLICT DO NOTHING（保持现有）
4. **summary 清洗**：strip `<em>` HTML 标签（CLI 返回的 paragraph content 含 `<em>` 高亮）
5. **去掉 CloakBrowser 依赖**：不需要 browser/Playwright/login
6. **入库链路不变**：`news_data` PostgreSQL 表 → `finance_change_push` 飞书推送

## summary vs PDF 全文对比

| 维度 | paragraph summary | PDF 全文 (pdftotext) |
|------|-------------------|---------------------|
| 信噪比 | 高（纯干货） | 低（页眉页脚免责 ~15%） |
| 结构化 | 天然（观点/背景/财务/风险） | 无结构需后处理 |
| 图表 | 无 | 丢失 |
| 表格 | 无 | 列对齐丢失 |
| 覆盖度 | 需多 keyword 组合补全 | 完整 |

**结论**：summary 优先，PDF 仅按需下载。
