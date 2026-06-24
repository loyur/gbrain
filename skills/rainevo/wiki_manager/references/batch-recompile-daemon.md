# 批量重编个股 Wiki 的背景脚本方案

> 创建：2026-06-24 | 基于 666 只旧格式个股的重编实践

## 适用场景

存量旧格式个股数量大（≥100 只），需要全量刷 V3 模板时，`delegate_task` 逐批模式效率不足。改为后台 Python 脚本一次性处理全部。

## 工作流

### 1. 生成待重编清单

```bash
cd ~/.hermes/skills/SupremeFormless && source .env && \
~/.hermes/skills/SupremeFormless/venv/bin/python3 -c "
import json, os
WIKI = os.path.expanduser('~/.hermes/skills/rainevo/memory/macwiki/finance/个股分析')
MACRAW = os.path.expanduser('~/.hermes/skills/rainevo/memory/macraw/finance/raw/个股分析')
stocks = []
for f in sorted(os.listdir(WIKI)):
    if not f.endswith('.md'): continue
    size = os.path.getsize(os.path.join(WIKI, f))
    if size >= 3000: continue
    name = f[:-3]
    raws = []
    for rf in os.listdir(MACRAW):
        if name.split('-')[0] in rf or name in rf:
            raws.append(rf)
    total_raw = sum(os.path.getsize(os.path.join(MACRAW, rf)) for rf in raws)
    if total_raw > 1000:
        stocks.append({'file': f, 'name': name, 'compiled_size': size, 'raw_files': raws, 'raw_total': total_raw})
stocks.sort(key=lambda x: -x['raw_total'])
with open('/tmp/stock_recompile_list.json', 'w') as f:
    json.dump(stocks, f, ensure_ascii=False, indent=2)
print(f'Generated: {len(stocks)} stocks')
"
```

### 2. 启动后台进程

```bash
cd ~/.hermes/skills/SupremeFormless && source .env && \
nohup ~/.hermes/skills/SupremeFormless/venv/bin/python3 \
  ~/.hermes/scripts/batch_recompile_v3_daemon.py \
  --batch 666 --start 0 > /tmp/stock_recompile_daemon.log 2>&1 &
echo $! > /tmp/stock_recompile_daemon.pid
```

### 3. 监控

```bash
tail -f /tmp/stock_recompile_daemon.log
tail -5 /tmp/stock_recompile_$(cat /tmp/stock_recompile_daemon.pid).log
cat /tmp/stock_recompile_progress.json
ps aux | grep batch_recompile_v3_daemon
```

### 4. 性能参考

| 指标 | 值 |
|------|-----|
| 每只耗时 | ~20-30s |
| 666 只总耗时 | ~3.5-5.5h |
| 成功率 | ~100%（有 raw 的都能编译） |

## 原理

脚本调用 `wiki_manager.llm_adapter.call_with_fallback` 对每只股票独立调用 LLM。prompt 包含 V3 模板 + raw 源摘录 + 编译铁律。每 10 只保存一次进度，支持 `--resume` 断点续跑。

## 注意事项

- Python 需要能 import `wiki_manager` 模块。需将 `~/.hermes` 和 `~/.hermes/skills/rainevo` 加入 sys.path
- 需要 `skills/__init__.py` 存在（包结构要求）
- 不要与 cron 编译窗口同时运行（避免管线冲突）
- 断点续跑：`--resume` 从进度文件恢复，或 `--start N` 指定起始索引
