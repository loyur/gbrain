# macwiki finance 归档目录方案

## 目标
在 `macwiki/finance/` 下新增 `archive/` 目录；把现有"每日信息汇总 30 天硬删除"改为"每日信息汇总 + 散户情绪 15 天移动归档"；archive 内按 `年月/来源board/原文件名` 组织，永久保留，不再删除。

## 归档路径格式（遵循你的例子）
```
macwiki/finance/archive/2026年6月/每日信息汇总/2026-06-23.md
macwiki/finance/archive/2026年6月/散户情绪/2026-06-30.md
```
- 年月取**文件自身日期**的年月（非当天），格式 `YYYY年M月`（不补零，如"2026年6月"）
- 目标已存在则跳过并告警（幂等，不覆盖）

## 改动清单

### A. 让 finance/archive/ 通过 self-heal 校验（三处同步，仿 reading/archive/）
1. **新建** `skills/rainevo/memory/macwiki/finance/archive/index.md`
   - 仿 `reading/archive/index.md`，frontmatter `domain: finance` / `category: archive`，正文占位说明"本目录为 每日信息汇总 / 散户情绪 超过 15 天的归档区，按 年月/来源board 组织"
2. **改** `config/wiki_classification.yaml` — `domain_categories.finance`（现 168-182 行，14 项）末尾加 `- archive`
3. **改** `skills/rainevo/memory/macwiki/finance/index.md` — `## 编译板块（compiled）` 下加 `- [[archive/|archive]]（0篇）`

> 不同步这三处会触发：wiki_self_heal.py `[finance] 多余目录(仅告警)`（仅 warning 不删，但不干净）+ wiki_health_patrol.py R2 分类对齐告警。

### B. 归档脚本（新建，替代旧删除脚本）
4. **新建主脚本** `skills/rainevo/cron/wiki_finance_daily_archive_saturday.sh`
   - 内嵌 Python（沿用现脚本 heredoc 风格）
   - `RETENTION_DAYS=15`，`ARCHIVE_ROOT=.../finance/archive`
   - 处理两个 board：`每日信息汇总`、`散户情绪`
   - 日期解析：`YYYY-MM-DD.md` + `YYYY-W##.md`（复用现脚本正则）
   - 跳过非日期文件（index.md / wechat-inbound-*.md / log.md）
   - cutoff = today - (15-1) 天；parsed < cutoff → 移到 `archive/{文件年月}/{board}/{原名}`
   - 幂等：目标存在则跳过+告警，不覆盖；移动用 `shutil.move`
   - 参数：`--apply`（默认）/ `--dry-run` / `--days N` / `--categories a b`
   - 汇总打印每 board 的 matched/kept/archived/skipped

### C. cron 接线
5. **新建 wrapper** `scripts/cron/no_agent/wiki-finance-daily-archive-saturday.sh`
   - 沿用现 wrapper 结构（JOB_NAME / WORKSPACE / 调主脚本 / 退出码语义）
6. **改** `cron/jobs.json` — 现有 job `wiki-daily-info-essay-retention-cleanup-saturday`：
   - `id` 保留不变（历史关联连续）
   - `name` → `每日信息汇总/散户情绪 compiled 15天归档（周六）`
   - `script` → 指向新 wrapper `cron/no_agent/wiki-finance-daily-archive-saturday.sh`
   - `schedule` `0 9 * * 6`、`enabled: true` 不变

### D. 清理旧删除脚本（避免双套并存致误跑）
7. **删除** `skills/rainevo/cron/wiki_daily_info_essay_retention_cleanup_saturday.sh`（旧硬删除主脚本）
8. **删除** `scripts/cron/no_agent/wiki-daily-info-essay-retention-cleanup-saturday.sh`（旧 wrapper）
   - 两者 git 有历史；jobs.json 已不再引用

### E. 防御性跳过（避免 cleanup_expired.py 对归档文件重复 staging）
9. **改** `skills/rainevo/wiki_manager/cleanup_expired.py` — `NON_TARGET_CATEGORIES`（line 32）加入 `"archive"`，让该 60 天 staging utility 跳过 archive 目录，不重复处理已归档文件

### F. 文档同步
10. **改** `skills/rainevo/wiki-content-management/SKILL.md` §法定板块枚举 — finance 板块数 14→15，注明 `archive`（归档区，每日信息汇总/散户情绪 15 天归档目标）

## 不改 / 不做
- 不立即回填现有超期文件（每日信息汇总 06-23、散户情绪 06-30）——等本周六 09:00 cron 自然触发首次归档
- 不动 `reading/archive/`（已就绪）
- 不改归档文件内容/frontmatter（只移动，原样保留）

## 验证
1. `bash -n` 两个新脚本
2. 新主脚本 `--dry-run` 跑一次（只读，不移动）确认输出：列出将归档的文件、目标路径、计数
3. 读改后 `wiki_classification.yaml` / `finance/index.md` 确认 archive 声明齐全
4. `python3 -c "import json; json.load(open('cron/jobs.json'))"` 确认 JSON 合法
5. `python3 -m py_compile skills/rainevo/wiki_manager/cleanup_expired.py`
6. 读 diff 确认范围干净（只含目标文件）

## 已知次要风险（不阻塞，首次 cron 后观察）
归档进 archive 的文件 frontmatter `category` 仍是"每日信息汇总"，但物理位于 `archive/` board 下。wiki_health_patrol.py 的 R3/R6 内容分类规则理论上可能对此告警。self-heal/patrol 均为 warning-only 不删数据。若首次 cron 后出现该告警，再在 patrol 加 archive 目录豁免——属独立小改，不纳入本次。