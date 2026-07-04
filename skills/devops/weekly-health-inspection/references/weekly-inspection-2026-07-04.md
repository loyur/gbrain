# Weekly Health Inspection — 2026-07-04 实战记录

> 排查范围：2026-06-27 ~ 2026-07-04
> 检查角色：朱雀(zhuque)

## 总体评分

**健康度：良好** — 74 cron 中 70 ok、2 error、2 新建未跑

## 数据源快照

### 1. Cron 状态分布

| 状态 | 数量 |
|------|------|
| ok | 70 |
| error | 2 |
| none（新建未跑） | 2 |
| disabled | 2 |

**error 详情**：

| job | schedule | last_error | 状态 |
|-----|----------|------------|------|
| 爬虫-金斧头离峰补预处理 | 30 3 * * * | Script timed out after 14400s | disabled=True，已停用 |
| rainevo-provider-full-check | 0 6 * * 1-5 | 脚本写入停滞 (latest=2026-06-24) | 脚本已修复（查 state.db 替代 gbrain page），next_run 待验证 |

**新建未跑**：
- macwiki-patrol-morning (0 9 * * *)
- macwiki-patrol-evening (0 21 * * *)

### 2. Git working tree — 32 文件堆积

```
16 modified + 16 untracked
```

Modified 文件（核心改动待过门禁）：
- `profiles/baihu/config.yaml`
- `skills/SupremeFormless/modules/pnl/SKILL.md`
- `skills/SupremeFormless/portfolio_pool/SKILL.md`
- `skills/content-to-wiki/SKILL.md`
- `skills/devops/hermes-cron-health-watcher/SKILL.md`
- `skills/devops/hermes-routing-brain/SKILL.md`
- `skills/devops/pending-tree-rollup/SKILL.md`
- `skills/finance/portfolio-accounting-rules/SKILL.md`
- `skills/rainevo/wiki-content-management/SKILL.md`
- `skills/rainevo/wiki_manager/SKILL.md`（含 compiler.py、wiki_health_patrol.py）
- `skills/software-development/hermes-config-mgmt/SKILL.md`

Untracked 文件（主要为排查/调研产物）：
- 11 个 skills 下的 `references/` 文件
- `scripts/cron/macwiki_patrol_dispatch.sh`
- `profiles/baihu/` 下 cache 文件

### 3. 磁盘空间占用（~/.hermes 总计 50GB+）

| 路径 | 占用 | 说明 |
|------|------|------|
| model_tuning/ | 131GB | models/ 95G + workspace/ 21G + adapters/ 12G + venvs/ 1.9G |
| external_archive/old-models/ | 78GB | gemma-4-31B 旧模型归档 |
| models/gguf/ | 17GB | Qwen3.6-27B-Q4_K_M 16G + mmproj 944M |
| profiles/ | 12GB | 4 个 profile 各 ~2.7-3.6G |
| skills/SupremeFormless/ | 3.7GB | data/crawlers/ 966M + venv/ 2.7G |
| state/compile_plans/ | 1.8GB | 2213 JSON 文件 |
| state.db | 1.1GB | 1347 sessions, 72068 messages |
| logs/ | 122MB | gateway 日志 ~5.6M 单文件 |

**可回收合计：~100GB+**

### 4. state.db 健康

- Tables: 18（含 sessions, messages, FTS 索引）
- Total sessions: 1347
- Latest session: 2026-07-04 09:19（正常）
- 表结构完整，SQLite 正常

### 5. 近期 git 活动（124 commits in 7 days）

高频活动主题：
- T+0 回转成本核算修复（2 commits）
- baihu 主模型切换（2 commits）
- wiki 批量 frontmatter 规范化（2548 篇，7/3）
- rainevo-provider full-check 脚本修复（7/3）
- cron 全量静默改造（~58 个脚本，7/2）
- macwiki 巡检 cron 配置新建（7/4）

## 关键教训

### jobs.json 结构认知

```json
{
  "jobs": [  // ← list, not dict!
    {
      "id": "...",
      "state": "scheduled",  // ← can be string
      "last_status": "ok|error|null",
      "last_error": "..."  // ← can be long string with multiline stdout
    }
  ],
  "updated_at": "..."
}
```

### 磁盘排查要"从上到下"逐层钻

不要只看 `du -sh ~/.hermes/`。正确路径：
```
du -sh ~/.hermes/*/ | sort -rh  →  识别 model_tuning/ 131G
  → du -sh ~/.hermes/model_tuning/*/ | sort -rh  →  models/ 95G
    → ls -lh ~/.hermes/models/gguf/*/  →  单个文件 16G
```

### "100GB 可回收"的误判风险

`df -h` vs `du -sh` 差异：df 显示 `/` 只用了 12GB，du 统计 ~/.hermes/ 为 50GB（含稀疏文件、APFS 压缩）。实际可回收空间 ~100GB（model_tuning/ 131G + old-models/ 78G = 209G 总量中有大量实际复用块）。报告说"可回收 100GB+"是**逻辑分配空间**的回收上限，实际释放量取决于稀疏文件和 APFS 克隆的去重效果。

### output 目录新旧 cron 并存

cron output 目录有 UUID 命名（旧）和描述性命名（新）两种，共存于 `~/.hermes/cron/output/`。分析时应优先关注 `last_error` 字段而非目录名。
