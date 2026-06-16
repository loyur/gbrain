# convertible_bond — 可转债分析模块

A 股可转债（CB）扩展资产分析，当前为 MVP 版本。

## 模块结构

```text
convertible_bond/
├── __init__.py      # 导出全部接口
├── SKILL.md         # 本说明文件
├── fetcher.py       # 数据获取（DB → tushare MCP 降级）
└── valuation.py     # 估值分析 + 双低排名
```

## 接口

| 函数 | 说明 |
|------|------|
| `fetch_cb_info(bond_code)` | 获取可转债基本信息 |
| `fetch_cb_price(bond_code)` | 获取可转债最新行情 |
| `analyze_cb(bond_code)` | 全量分析（债底/转股/双低/条款） |
| `rank_double_low(bond_codes)` | 双低排序 |
| `format_cb_report(data)` | 格式化 Markdown 报告 |

## 数据源优先级

1. DB `convertible_bond_basic`（信息）
2. Tushare MCP `cb_basic` / `cb_daily`（降级）
3. 正股行情通过 tushare daily 获取（用于转股价值计算）

## 禁止事项

- 不引入额外第三方数据依赖
- 双低排名不构成投资建议
- 条款预警仅为提示，不保证时效
