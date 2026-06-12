# 每日信息汇总编译管线 — 路径配置审计点

> 当需要迁移 compiled 输出目录、修改知识库根路径、或排查编译路径问题时参考。

## 当前编译产出路径

```
/Users/loyuruan/.hermes/skills/rainevo/memory/MacClaw/finance/compiled/每日信息汇总/YYYY-MM-DD.md
```

## 路径硬编码点（需同步修改）

| 文件 | 变量/参数 | 说明 |
|---|---|---|
| `scripts/daily_info_daily_cron.py` L21 | `PAGE_ROOT` | 编译产出根目录（最关键） |
| `scripts/daily_info_append_raw.py` | `--page-root` 参数 | raw append 目标 |
| `scripts/daily_info_compile_detached.sh` | （如有引用 PAGE_ROOT） | 独立编译入口 |
| `skills/rainevo/wiki_manager/cleanup_expired.py` L21 | `DEFAULT_COMPILED_ROOT` | 过期清理路径 |
| `skills/rainevo/wiki_manager/daily_info_compile.py` | 编译器内部路径 | AI 编译逻辑 |
| `skills/rainevo/scripts/daily_info_important_report.py` | JSON 产出路径 | 重要资讯摘要 |

## Cron Job 路径引用

3 个每日信息汇总 cron job 的 prompt 中写有 `compiled/每日信息汇总/YYYY-MM-DD.md` 路径描述：
- `68f17d30` — 08:45 早间（prompt 写 `morning`）
- `d2a1df47` — 12:25 中午（prompt 写 `noon`，但 CLI `--window` 实际值为 `midday`）
- `97ed15dc` — 20:30 晚间（prompt 写 `evening`）

⚠ **窗口命名映射**：cron prompt 中用 `noon`，但 `daily_info_daily_cron.py --window` 接受的枚举值为 `{morning, midday, evening}`（无 `noon`）。若手动重跑需用 `--window midday`。

迁移时需同步更新 cron job payload message（通过 `cronjob action=update`）。

## 编译总控脚本位置

`daily_info_daily_cron.py` 位于 `~/.hermes/scripts/`（不在 wiki_manager skill 目录内），是三步合一的入口：
```bash
python3 ~/.hermes/scripts/daily_info_daily_cron.py --window midday --date 2026-06-12
```
子脚本同理在 `~/.hermes/scripts/`：`daily_info_preprocess.py`、`daily_info_append_raw.py`、`daily_info_compile.py`。

## 已知问题

### 清理脚本（已修复 2026-06-11）
`wiki-daily-info-essay-retention-cleanup-saturday` cron job 引用：
```
skills/rainevo/cron/wiki_daily_info_essay_retention_cleanup_saturday.sh
```
白虎已于 2026-06-11 重建该脚本（commit `4decfc8`），清理 `每日信息汇总/` 和 `小作文/` 下超过 60 天的 compiled 文件，raw 永久保留。支持 `--dry-run` 验证。

## Raw 数据路径

```
/Users/loyuruan/.hermes/state/daily_info/YYYY-MM-DD/raw_page/daily_raw.md
```
`STATE_ROOT` 定义在 `daily_info_daily_cron.py` L20：
```python
STATE_ROOT = WORKSPACE_ROOT / "state" / "daily_info"
```

## 迁移检查清单

1. 修改 `PAGE_ROOT` / `DEFAULT_COMPILED_ROOT` 等硬编码路径
2. 更新 3 个 cron job prompt 中的路径描述
3. 更新 `--page-root` / `--state-root` 参数默认值
4. 创建或修复周六清理脚本
5. 确认 `daily_info_compile.py` 内部路径
6. 跑一次 dry-run 验证：`python3 scripts/daily_info_daily_cron.py --window morning --dry-run`
7. 检查 tests：`tests/test_daily_info_*.py`
