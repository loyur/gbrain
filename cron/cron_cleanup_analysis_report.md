# Hermes Cron 精简分析报告

**生成时间**: 2026-07-06 凌晨  
**数据源**: `~/.hermes/cron/jobs.json`（共 73 个有效 jobs，不含一次性已完成任务）  
**分析方法**: 逐 job 审查 enabled/state/schedule/script/输出

---

## 1. 建议直接删除（确认为不再需要）

### 1.1 `zsxq-notebooklm-md-ingest-2200`
- **状态**: `enabled: false`，description 明确标注"已禁用，16:30已全流程完成"
- **理由**: 该任务原为 NotebookLM 异步结果回读，本地化后 16:30 `zsxq-jych-attachment-ingest-1630` 已一次性完成提取+摘要+入库，无二次回读需要。已在 cron slot 占位约2周未执行。
- **操作**: 删除 job 定义及其脚本 `zsxq-notebooklm-md-ingest-2200.sh`

### 1.2 `aa0a51e3-39e9-4772-9cdc-a6d77441a163`（金斧头离峰补预处理）
- **状态**: `enabled: false`, `state: archived`, `paused_at: 2026-06-25`
- **理由**: 主公2026-06-27确认归档，任务已 disabled+paused。last_status=error（timeout），脚本保留仅供历史 error 参考。无需继续占用 cron 列表。
- **操作**: 删除 job 定义

### 1.3 Wiki 增量路由 5 个窗口（已 paused）
4f870ad3 (02:00), 821e3498 (06:00), bed995a5 (13:20), 9a016110 (21:20), f0533c96 (22:15)
- **状态**: 全部 `enabled: false`, `state: paused`，2026-07-05 被 zhuque_system_shutdown 批量暂停
- **理由**: 这些是旧 wiki-compile-router 的增量窗口。已被 `68f17d30`(07:45)、`d2a1df47`(13:35)、`97ed15dc`(20:28) 三个新编译窗口替代（enabled=true, 运行正常）。5 个旧 paused 窗口完全不执行，持续占用 cron slot。
- **操作**: 删除这 5 个 job 定义

### 1.4 `wiki-route-22-20-final`（全等级路由窗口22:25）
- **状态**: `enabled: false`, `state: paused`，2026-07-05 暂停
- **理由**: 全等级路由已被三个增量窗口（07:45/13:35/20:28）覆盖，后者已覆盖所有 territory。22:20 的末轮全等级路由冗余。
- **操作**: 删除 job 定义

### 1.5 `macwiki-patrol-morning` 和 `macwiki-patrol-evening`
- **状态**: 均 `enabled: false`, `state: paused`，2026-07-05 暂停
- **理由**: 两个任务都是 `macwiki_patrol_dispatch.sh` 的调度包装，但 `wiki-health-patrol`（macraw/macwiki 规则合规巡检）仍在正常运行且功能覆盖完整。这两个 patrol 不确定是否已完全弃用（需要确认主公的 zhuque_system_shutdown 是临时还是永久暂停）。
- **⚠ 待主公确认**：如果是永久暂停建议删除，暂归争议项也可直接删除。

### 1.6 `wiki-compile-progress-check`（`f3731450d7f2`）
- **状态**: `state: completed`, `enabled: false`，schedule 为一次性（`kind: once`）
- **理由**: 已是 completed 状态，next_run_at=null，永远不会再触发。是 macwiki 全量编译的进度检查，编译已完成。
- **操作**: 删除 job 定义（纯残留记录）

### 1.7 `c34deb28e5d2`（auto-evolution-self-audit）
- **状态**: `enabled: true`, `state: scheduled`，但 last_status=error, last_error="Script not found"
- **理由**: 脚本路径错误（`scripts/scripts/auto_evolution_audit.py` 不存在），重复 208 次，自创建后从未执行成功。修复前不应继续占用 cron slot 产生错误。
- **操作**: 先 disable，脚本修复后再考虑启用。或直接删除（auto-evolution 已有独立 dispatcher 在 05:00 运行）。

### 1.8 `rainnevo-sunday`（0f155239）
- **状态**: `enabled: true`, 每周日 22:05 运行
- **理由**: 与 `rainevo-maintain`（每4小时执行 maintain.sh）功能重叠。每周一次的全量周日维护在「每4小时维护 + 每4小时 dream fallback」的组合下显得冗余。`rainevo-maintain` 已覆盖正常的日常维护。
- **操作**: 建议删除，日常维护由 `rainevo-maintain` 覆盖

---

## 2. 建议合并/替代

### 2.1 `rainnevo-maintain`(每4h) vs `rainnevo-gbrain-dream-fallback`(每4h)
- **当前**: 两个不同 Cron job, 均每4小时运行
  - `rainevo-maintain` (e42b313e): 每4小时跑 `maintain.sh`（sync/embed/backlinks）
  - `rainevo-gbrain-dream-fallback` (68938899): 每4小时跑 `gbrain dream + extract --stale`
- **分析**: 两者实际是同一维护管道的两个互补环节。maintain 做基本的 sync/embed，dream-fallback 做全套 dream 循环（sync+embed+extract+backlinks）。
- **建议**: 仅保留 `rainevo-gbrain-dream-fallback`（更完整），删除 `rainevo-maintain`（被 dream fallback 完全包含）

### 2.2 `rainnevo-provider-full-check` vs `rainnevo-provider-quick-check`
- **当前**: 
  - full-check (d9ff8cf23b33): 工作日 06:00，7项检查
  - quick-check (3676c1c8c9c3): 每6小时（02:15/08:15/14:15/20:15），3项检查
- **分析**: full-check 每天一次（06:00），quick-check 每天4次。06:00 的 full-check 被 quick-check 的 02:15 和 08:15 夹在中间。full-check 包含 gbrain doctor 等额外项目，但 quick-check 的被动发现问题能力已足够。
- **建议**: 
  - 方案A：删除 full-check，仅保留 quick-check（每6小时足够了）
  - 方案B（保守）：维持现状，两者频率交错合理，无实质浪费

### 2.3 评分闭环流水线（共 7 个相关 job）
当前评分/回望/闭环领域有 7 个 cron job，构成一条复杂链：
1. `hindsight-s73-auto-close-loop-1630` (16:35) → 闭 S7-S3 任务
2. `scoring-feedback-loop` (17:05) → PnL校准+评分验证
3. `hindsight-verified-score-calc-1700` (17:35) → verified_score 批量计算
4. `评分再平衡` (20:35) → 三维评分重算
5. `评分效果验证-闭环` (a8fc70e87d0d, 21:25) → 新老评分相关性分析
6. `回望闭环健康检查` (0b1d13eceee1, 18:00) → 健康检查
7. `评分质量周报-闭环` (d24893ab9e12, 周日) → 周质量报告
8. `pnl-calibration-feedback` → PnL校准反馈
9. `pnl-score-v2-evening` → PnL v2 评分

**分析**: 
- 16:35 闭环 → 17:05 反馈 → 17:35 verified_score 是合理的日内流水线
- 20:35 评分再平衡 + 21:25 效果验证是晚间批处理
- **建议**: 
  - 合并 `scoring-feedback-loop`(17:05) 和 `hindsight-verified-score-calc-1700`(17:35)：后者可以合入前者在一次运行中完成
  - `hindsight-s73-auto-close-loop-1630` 和 `scoring-feedback-loop` 可以改为每工作日一次（目前已是），频率合理，维持现状
  - `回望闭环健康检查`(18:00) 与 `评分效果验证-闭环`(21:25) 重复——后者已含验证，健康检查可以合入评分质量周报

### 2.4 `dd274ee2`（雪球独立窗口20:00）与 crawl-05(20:06)
- **当前**: dd274ee2 在 crawl-05 之前 6 分钟（20:00 vs 20:06）运行，仅跑雪球 CDP/browser 阶段
- **分析**: crawl-05 已包含雪球。雪球独立窗口存在的理由是"避免晚间常规爬虫重复跑雪球"，但 crawl-05 的 SOURCES=none（即仅跑独立雪球窗口时），说明这实际上是**协调问题而非真正的功能差异**。
- **建议**: 将雪球独立窗口的 Cron expr 调整为 crawl-05 的 SOURCES 配置合并——或者删除 dd274ee2，让 crawl-05 承担所有雪球采集。**待主公确认爬虫的 SOURCES 配置细节。**

---

## 3. 建议降低频率

### 3.1 `huben-forward-regular`（每2小时，一天9次）
- **当前**: `15 7,9,11,13,15,17,19,21,23`（每天 07:15 / 09:15 / 11:15 / 13:15 / 15:15 / 17:15 / 19:15 / 21:15 / 23:15）
- **分析**: 该任务每天转发知识星球内容9次 + final 兜底1次。每天运行在 7:15 已经开始（早于 crawl-02 的 08:00），但夜间 21:15/23:15 两轮转发量极小（今日爬取内容在晚间已基本转发完）。
- **建议**: 
  - 取消 21:15 和 23:15 的常规轮（让 final 23:30 兜底即可）
  - 改为 `15 7,9,11,13,15,17,19 * * *`（每天7次，降为每2小时 07-19 点）
  - 或改为 `15 9,11,13,15,17,19 * * *`（中午开始，早上7点爬虫才跑，7:15转发可能为空）
- **节节省**: 每日减少 2~3 次运行

### 3.2 `rainnevo-maintain`（每4小时）
- **当前**: `20 */4 * * *`（每天 00:20 / 04:20 / 08:20 / 12:20 / 16:20 / 20:20，共6次）
- **分析**: 此任务跑 `maintain.sh`（sync + embed + backlinks），与 `rainnevo-gbrain-dream-fallback`（每4小时）几乎同时运行。高频维护对增量场景价值有限——如果每日新增页面少于 20-50 页，每8小时维护一次完全足够。
- **建议**: 
  - 若按 2.1 建议保留 dream-fallback 删除 maintain：改用 dream-fallback 的每4小时
  - 若保留 maintain：降低至每8小时（`20 */8 * * *`，每天3次）
  - 保守初始建议：维持每4小时但删除 maintain（见2.1合并方案），dream-fallback 每4小时已包含维护

### 3.3 `c6ae4bc14bc2`（rainevo-finance-change-push，每2小时）
- **当前**: `20 */2 * * *`（每天12次）
- **分析**: 目前已运行205次，全部ok。该任务推送金融数据变更通知。如果金融数据日更新主要在 18:00 后（Tushare 核心更新 18:10 + 评分再平衡 20:35），每2小时推送在工作时间（08:00-18:00）可能大部分轮次为空。
- **建议**: 降低至每4小时（`20 */4 * * *`，每天6次），或改为工作日 09-21 点的每3小时

### 3.4 `fusion-pending-drain`（每30分钟）
- **当前**: `*/30 * * * *`（每天48次）
- **分析**: 该任务检查 `pending_fusion_write.jsonl` 是否为空，空则静默退出。实际运行时 pending 极少（大部分时间为空）。每30分钟检查一次是过度轮询。
- **建议**: 降低至每2小时（`0 */2 * * *`，每天12次），或每1小时（`0 * * * *`，每天24次）。初始建议每1小时已足够捕捉 pending 堆积。

---

## 4. 建议保持不变（持续运行且合理的任务）

### 数据采集层
| Job ID | 理由 |
|---|---|
| `crawl-01-midnight` ~ `crawl-05-evening` (5个) | 5个时段全覆盖，频率合理，产出直接驱动 refine 和 Wiki |
| `crawl-fxbaogao-evening` | 独立的研报爬取，仅晚间一次，合理 |
| `refine-crawl-01`~`05` (5个) | 爬虫后自动提炼，虽然 deliver=local 但写入 macraw 供下游编译用 |
| `dd274ee2`（雪球独立窗口） | 暂维持，待爬虫配置确认再决定 |

### 数据分析层
| Job ID | 理由 |
|---|---|
| `星选资讯分析` (9cc9f901) | 工作日 08:00，产出荐股建议，直接推送飞书 |
| `trading-day-summary` (ed38ffb5) | 交易日 16:03 推送盘后摘要，直接交付主公 |
| `SupremeFormless 晚间报告` (3387f249) | 周日-周五 21:00，产出完整报告 |
| `形态选股` (9552b781) | 周日-周四 18:45，合理频率 |

### 评分/回望层
| Job ID | 理由 |
|---|---|
| `hindsight-s73-auto-close-loop-1630` | 闭循环链的关键环节，维持 |
| `scoring-feedback-loop` | 评分反馈闭环 |
| `评分再平衡` (5f5f3fcd) | 每日评分更新，产出下游验证闭环使用 |
| `评分效果验证-闭环` (a8fc70e87d0d) | 验证评分质量 |

### 系统维护层
| Job ID | 理由 |
|---|---|
| `cron-heal-watcher` | 每6小时自愈，关键系统任务 |
| `fusion-memory-l1-reindex` | 每日 23:55 重建记忆索引 |
| `pg-db-backup-weekly` | 每周六 01:30 数据库备份 |
| `wiki-backup-weekly` | 每周六 01:00 Wiki 备份 |
| `news-data-retention-weekly` | 每周六 01:50 数据保留清理 |
| `wiki-daily-info-essay-retention-cleanup` | 每周六 09:00 清理 compiled |
| `session-archive-weekly` | 每周三/六 06:30 归档会话 |
| `日志清理` (459a5d6c) | 每日 03:15 清理日志 |
| `housekeep-daily` | 每日 03:25 系统保洁 |
| `skill-index-weekly` | 每周一 09:00 技能索引 |
| `unified-upgrader-weekly` | 每周六 07:00 统一升级 |

### Provider 健康层
| Job ID | 理由 |
|---|---|
| `rainevo-provider-full-check` | 工作日 06:00，1次/天，合理 |
| `rainevo-provider-quick-check` | 每6小时，高频但轻量（3项检查），保留 |
| `codex-health-check-daily` | 每日 02:03，早于日常使用，保留 |
| `rainnevo-forget-prune` | 每周六 00:20，合理频率 |

### 其他业务
| Job ID | 理由 |
|---|---|
| `finalize-pending-close-1505` | 交易日 15:05 T+0 确认 |
| `Tushare 核心更新` (f3287833) | 工作日 18:10 数据同步 |
| `Tushare 全量周更新` (3c467cd5) | 周六 10:00 |
| `Tushare 同花顺会员` (tushare-ths-member-weekly) | 周六 14:00 |
| `rainnevo-sync-stock-themes` | 周一 02:45 |
| `rainnevo-refresh-stock-themes-cache` | 周一 01:30 |
| `微信情绪爬虫 1210/1700` | 每日午间+晚间情绪采集，产出散户情绪报告 |
| `auto-evolution-daily` (8ab3eccd) | 每日 05:00 自动进化，独立 dispatcher |
| `skill-regression-gate-daily` | 每日 03:18 规则回归门禁 |
| `每日读书笔记` (14431a9b076d) | 每日 07:30 静默产出 |
| `回望三策略自动监控` (7200fc66) | 每周日 22:00 |
| `github-ai-hotspots-1520` | 每日 20:15 AI热点爬取 |

---

## 5. 需要主公确认的争议项

### 5.1 ``retail-sentiment-a-share-1210`` vs `retail-sentiment-a-share-1700` vs 雪球数据
- **问题**: 1210（午间13:40实际运行）和 1700（晚间19:00实际运行）都抓取小红书和雪球 A股讨论。而 crawl-02~05 的雪球组件也在抓相同数据。问：三个情绪/雪球数据源是否有重复？
- **背景**: 情绪爬虫产出写入 `finance/compiled/散户情绪/YYYY-MM-DD.md` 的 midday/evening 段。crawl 雪球产出走 refine → macraw → macwiki 编译路径。两套管道数据终端不同（一个在 compiled 情绪报告，一个在 macraw/Wiki），不算完全重复但数据源重叠。
- **主公需要确认**: 是否需要保持两套独立情绪管道？还是合二为一？

### 5.2 7个评分闭环任务是否可以精简？
- **问题**: 见第 2.3 节。评分领域目前 7 个 cron jobs + 2 个 PnL 评分，是否全部活跃需要？
- **确认点**: 
  - `pnl-calibration-feedback` 与 `scoring-feedback-loop` 功能是否重叠？
  - `回望闭环健康检查`(18:00) 是否有独立的监控价值，还是可以被 `评分效果验证-闭环`(21:25) 替代？
  - `hindsight-verified-score-calc-1700`(17:35) 与 `scoring-feedback-loop`(17:05) 能否合并？

### 5.3 refine-crawl 系列（deliver=local, no_agent=true）的产出是否实际被下游消耗？
- **现状**: 5个 refine-crawl 都是静默运行（成功无输出），产出写入 macraw/。它们确实在写文件（有 cron output 记录），但主公看不到直接交付。
- **建议**: 如果 refine 产物被 macwiki 编译消耗（通过 wiki-compile-router 增量编译），则合理。如果 refine 产物无人再编译，则是无用数据写入。**请主公确认 refine 管道下游是否仍有活性编译。**

### 5.4 `huben-forward-regular` 每轮产出是否实际被使用？
- **现状**: 每2小时转发知识星球内容到虎贲。该任务有 final 兜底在 23:30。regular 轮次在时间窗口靠后端（如 21:15）可能转发量极小。
- **确认点**: 主公是否每个 regular 轮次的推送都在阅读？还是只在特定时间段查看？如果是全天关注，保留现有频率。如果主要关注早盘/午盘/收盘后，可以减少晚间的轮次。

### 5.5 `macwiki-patrol-morning/evening` 是永久暂停还是临时？
- **状态**: 2026-07-05 由 zhuque_system_shutdown 暂停。判断是 zhuque 系统裁减的一部分。
- **确认点**: 如果是永久 → 删除；如果是临时（未来恢复）→ 保留 paused 状态。

### 5.6 `wiki-health-patrol` 的产出是否有被使用？
- **现状**: 每天 3:05 运行，输出 JSON 报告到 `logs/wiki_health/`。虽然巡检报告有价值，但主公是否有查看这些报告？如果是无人查看的静默落盘，可考虑降低频率（每3天一次）或静默化。

---

## 汇总建议

### 直接删除（10 项）
1. `zsxq-notebooklm-md-ingest-2200` ← 已禁用，无需
2. `aa0a51e3`（金斧头）← 已归档
3. `4f870ad3`（Wiki增量窗口02:00）← 已暂停
4. `821e3498`（Wiki增量窗口06:00）← 已暂停
5. `bed995a5`（Wiki增量窗口13:20）← 已暂停
6. `9a016110`（Wiki增量窗口21:20）← 已暂停
7. `f0533c96`（Wiki增量窗口22:15）← 已暂停
8. `wiki-route-22-20-final` ← 已暂停
9. `wiki-compile-progress-check` ← 已完成
10. `rainnevo-sunday` ← 被 maintain 覆盖
11. `c34deb28e5d2` (auto-evolution-self-audit) ← 脚本不存在，需 disable

### 合并（3组）
1. `rainnevo-maintain` → 合入 `rainnevo-gbrain-dream-fallback`
2. `hindsight-verified-score-calc-1700` → 合入 `scoring-feedback-loop`
3. `回望闭环健康检查` → 合入 `评分质量周报-闭环`

### 降低频率（4项）
1. `huben-forward-regular`：9次/天 → 7次/天（取消 21:15/23:15）
2. `fusion-pending-drain`：48次/天 → 12~24次/天（每1~2小时）
3. `c6ae4bc14bc2`（finance-change-push）：12次/天 → 6次/天（每4小时）
4. `rainnevo-provider-full-check`：若能合并则删除，否则维持

### 待主公确认（6项）
1. 情绪爬虫 vs 雪球数据是否重复
2. 7个评分闭环任务能否进一步精简
3. refine-crawl 下游是否仍在编译
4. huben-forward 晚间轮次是否有必要
5. macwiki-patrol 永久/临时暂停
6. wiki-health-patrol 产出是否被使用

---

## 精简预估效果

| 指标 | 当前 | 精简后 | 降低 |
|---|---|---|---|
| **总job数** | ~68* | ~51 | **~25%** |
| **每日触发次数** | ~140+ | ~95 | **~32%** |
| **系统负载** | 高（频繁health check + drain + push） | 中低 | 显著降低 |

*注：不计已 disabled/completed 的 9 个 job，活跃 job 约 59 个。精简后活跃约 44 个。

---

**下一步**: 请主公审阅并指示每个建议的操作。确认后我直接执行 cron jobs 的删除/合并/频率调整。
