# dxwx 扫描模块 — 派工上下文种子

## 关键路径
- 入口：`workspace/dxwx/scripts/sentiment/market_sentiment_scan.py`
- 爬虫管理：`workspace/dxwx/crawler_manager.py`
- 数据源配置：`workspace/dxwx/data_sources/`
- 数据库：dxwx 专用 PostgreSQL（连接串见 `workspace/dxwx/.env`）

## 数据库
- 连接方式：通过 `workspace/dxwx/.env` 获取连接串
- 核心表：`news_data`（新闻数据）、`stock_mentions`（个股提及）
- 查询验证：`SELECT count(*) FROM news_data WHERE created_at >= current_date`

## 已知数据源状态
- 韭研公社：公开页面无需登录（/timeline, /study_hot, /study_publish, /study_action, /study_30），分类过滤已放宽（空分类放行）
- 知识星球：需 cookie，定时抓取
- 其他源：参见 `workspace/dxwx/data_sources/` 目录

## 核心能力索引
| 能力 | 脚本 | 输出 |
|------|------|------|
| 大盘散户情绪扫描 | `workspace/dxwx/scripts/sentiment/market_sentiment_scan.py` | 情绪分(0-100)、看多/看空/中性样本数、热点主题 |
| 新闻情绪分析 | `workspace/dxwx/scripts/scoring/batch_news_sentiment.py` | 每条新闻L1/L2情绪标签+量化评分 |
| 四维评分（中线） | `workspace/dxwx/scoring/` | 中线评分，技术/资金/数据/消息四维 |
| 趋势评分（短线） | `workspace/dxwx/trending/` | 短线评分，与四维独立的两套评分体系之一 |

## 路径架构说明
- **Skill Shell**：`skills/dxwx/`（OpenClaw skill 加载点）
- **实际代码**：`workspace/dxwx/`（所有 cron 脚本的实际位置）
- **所有脚本路径均相对于 `workspace/dxwx/`**

## 验收标准
- 新增数据成功写入 news_data 表
- 无重复入库（msg_id 去重）
- 脚本 0 错误退出
