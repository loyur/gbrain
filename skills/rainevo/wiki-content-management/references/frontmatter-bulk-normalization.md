# Frontmatter Bulk Normalization — 实战记录

> 2026-07-04 — macwiki 3758 篇文件 status/confidence 字段统一

## 扫描范围

- **路径**: `~/.hermes/skills/rainevo/memory/macwiki/`
- **域**: ai (203) + finance (3510) + reading (43) + root (hot.md, index.md) = 3758 篇
- **工具**: `ruamel.yaml 0.19.1` (round-trip mode)

## 归一化前快照

### Status 异体（14 种）

| 值 | 出现次数 | 映射结果 |
|-----|------|---------|
| MISSING (无键) | 2152 | → `draft` |
| `published` | 1181 | → `published` |
| `archived` | 221 | → `archive` |
| `active` | 110 | → `published` |
| `compiled` | 31 | → `published` |
| `raw` | 22 | → `draft` |
| `superseded` | 5 | → `archive` |
| `draft` | 5 | → `draft` |
| `unprocessed` | 2 | → `draft` |
| `needs_review` | 2 | → `draft` |
| `已定根因` | 2 | → `draft` |
| `stale` | 1 | → `archive` |
| `verified` | 1 | → `published` |
| `待分析` | 1 | → `draft` |

### Confidence 异体（5 种）

| 值 | 出现次数 | 映射结果 |
|-----|------|---------|
| MISSING (无键) | 2404 | → `"medium"` |
| `medium` | 1299 | → `"medium"` |
| `high` | 25 | → `"high"` |
| `0.95` | 4 | → `"high"` |
| `low` | 4 | → `"low"` |

## Skip 列表

### 日期日志文件（10 篇）

`ai/自动进化/2026-06-24.md` 到 `ai/自动进化/2026-07-03.md` — 这些是 cron 自动生成的运行日志，frontmatter 设计如此（`type: note, status: compiled`），非内容型页面。

### 无 frontmatter 文件（7 篇）

- `ai/log.md`, `finance/log.md`, `reading/log.md` — 纯日志
- `finance/每日简报/2026-07-01.md`, `finance/每日简报/2026-07-02.md` — 空模板
- `ai/自动进化/2026-07-02.md`, `ai/自动进化/2026-07-03.md` — 日期日志（自动进化目录下无 frontmatter 的特例）

## 解析失败的 13 篇

**根因**: Body 内容（`<!-- AUTO-GENERATED...` 或 `text-align: left` 等）被 ruamel.yaml 误解析为 YAML simple key。这些文件 body 紧接 frontmatter 后没有空行隔开，或 body 中 CSS-like 内容包含 `:` 被解析器接管。

**清单**（finance/个股分析 为主）：
- `000066.SZ-中国长城.md`, `000701.SZ-厦门信达.md`, `000895.SZ-双汇发展.md`, `002428.SZ-云南锗业.md`, `002980.SZ-华盛昌.md`, `300502.SZ-新易盛.md`, `300811.SZ-铂科新材.md`, `601138.SH-工业富联.md`, `688012.SH-中微公司.md`
- `finance/AI算力/机器人.md`
- `finance/散户情绪/20260702_160137-知识星球-23E6AEB5E5AD9023-亨通光电Meta布局云计算点评---26070-126050.md`

## 修后分布

```
status: draft     → 2187 篇（含 33 篇引号版 "draft"）
status: published → 1178 篇
status: archive   → 227 篇
（剩余 13 篇解析失败 + 17 篇跳过文件未纳入）

confidence: "medium" → 3510 篇
confidence: "high"   → 25 篇
confidence: "low"    → 4 篇
```

## 关键教训

1. **ruamel preserve_quotes 保留原始引号**：`"published"` 和 `published` 都保持原样。YAML 语义等价，但 `grep '^status: published'` 会漏掉 `status: "published"` 的文件。统计时要用 `yaml.safe_load` 解析后比较 str 值。

2. **0.95 数值类型比较陷阱**：`old_conf = data.get('confidence')` 返回 float `0.95`。`str(old_conf) != "0.95"` 判断为 True（`str(0.95)` = `"0.95"` 没问题），但 `str(old_conf) != new_conf` 对比时需确保 new_conf 也是 string。

3. **跨行 flow mapping 的 safe_load 失败**：`provenance: { "key": "long\n  value", ... }` 跨行时 `yaml.safe_load()` 报 ScannerError，但 ruamel round-trip 模式可正常读取。采用 hybrid 策略：round-trip 读 + 写，safe 验证。

4. **背景进程 Python 环境隔离**：`pip install ruamel.yaml` 安装到 user site-packages（`~/Library/Python/3.9/`），但 `terminal(background=true)` 启动的子进程不继承 `PYTHONPATH`。需要使用 `sys.path.insert(0, ...)` 或在 `-c` 参数中显式导入。建议在脚本内部 `sys.path.insert(0, os.path.expanduser('~/Library/Python/3.9/lib/python/site-packages'))`。

5. **双重 frontmatter 罕见但破坏性强**：`finance/个股分析/000652.SZ-泰达股份.md` 在 body 中嵌有第二个 frontmatter 块 `--- type: entity status: stub ---`。ruamel 只处理第一个 `---...---`，body 中的 `status: stub` 不会被重写。需单独处理。

## 可复用脚本模板

脚本设计模式（见 `scripts/bulk_frontmatter_normalize.py`）：

```
1. 定义 SKIP_FILES (frozenset) + DATE_LOG_PATTERN (regex)
2. 定义 normalize_status() / normalize_confidence() 映射函数
3. os.walk + process_file() 单文件处理器
4. DRY_RUN 全局开关
5. 收集 stats: status_changed / confidence_changed 两个 defaultdict(int)
6. 最终 compute_final_summary() 再扫描一次验证
```
