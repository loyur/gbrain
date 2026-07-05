# fxbaogao 入库统计查询

## 场景

查询最近 N 天 fxbaogao 每日入库量（saved 数）。

## 数据源

fxbaogao 爬虫每天随 crawl-02-morning（08:00）运行，日志保存在：
`~/.hermes/logs/supremeformless/crawler_runs/fxbaogao_YYYYMMDD_HHMMSS.log`

## 日志格式

每次运行末尾输出 JSON 摘要行，关键字段：

```
"total": <抓取数>, "saved": <入库数>
```

正常工作日：
- **total** = 发现报告 API 返回的研报总数（关键词聚合去重后）
- **saved** = 实际入库到 `news_data` 的数量（过滤已有记录后）

## 快速查询命令

```bash
# 最近一周逐日统计
for f in ~/.hermes/logs/supremeformless/crawler_runs/fxbaogao_202607{01..07}_*.log; do
  [ ! -f "$f" ] && continue
  date_str=$(basename "$f" .log | sed 's/fxbaogao_//' | sed 's/_.*//')
  dow=$(date -j -f "%Y%m%d" "$date_str" "+%A" 2>/dev/null)
  saved=$(grep -oP '"saved": \K[0-9]+' "$f" 2>/dev/null | tail -1)
  total=$(grep -oP '"total": \K[0-9]+' "$f" 2>/dev/null | tail -1)
  printf "%s (%s) | total=%s saved=%s\n" "$date_str" "$dow" "$total" "$saved"
done
```

```bash
# 最近 N 天汇总（含平均）
for f in ~/.hermes/logs/supremeformless/crawler_runs/fxbaogao_202607*.log; do
  [ ! -f "$f" ] && continue
  saved=$(grep -oP '"saved": \K[0-9]+' "$f" 2>/dev/null | tail -1)
  echo "$saved"
done | awk '{s+=$1; n++} END {printf "共 %d 天, 合计 %d 篇, 日均 %.1f 篇\n", n, s, s/n}'
```

## 典型模式

| 日期类型 | 入库量 | 说明 |
|----------|--------|------|
| 工作日（周一~周五） | 1~14 篇 | 正常日均约 6 篇 |
| 周末（周六~周日） | 0 篇 | 研报机构不上班，无新报告 |
| 异常高值（>50） | 积压补跑 | 某次 cron 未跑导致多日积压被一次性补入 |

## 注意事项

- macOS `date -j -f` 依赖核心日期工具，Windows 不兼容
- 日志文件名中的时间戳是 cron 启动时间，非报告日期
- grep `-oP` 用 Perl 正则，部分环境需换为 `-oE`
