# 2026-07-06 Cron Cleanup Audit

## Scope
68 active cron jobs reviewed (73 total, minus 5 one-shot/completed). Examined:
- `~/.hermes/cron/jobs.json` — full definitions (schedule, enabled, state, deliver, no_agent)
- 20+ no_agent wrapper scripts in `~/.hermes/scripts/cron/no_agent/`
- Cron output files in `~/.hermes/cron/output/<job_id>/`
- Key business scripts: `postcrawl_refine.py`, `run_score_cron_wrapper.sh`, `gbrain dream`

## Key Findings at a Glance

| Category | Count | Details |
|---|---|---|
| Directly deletable | 11 | 5 paused Wiki windows + 4 disabled/completed + 2 superseded |
| Merge candidates | 3 pairs | maintain→dream-fallback, verified_score→feedback-loop, health-check→weekly-report |
| Frequency reduction | 4 | huben(9→7/d), fusion(48→12/d), change-push(12→6/d) |
| Needs confirmation | 6 | sentiment overlap, scoring pipeline, refine downstream, huben evening, patrol permanence |

## Deletion Candidates

1. `zsxq-notebooklm-md-ingest-2200` — disabled, superseded by 16:30 local pipeline
2. `aa0a51e3` (金斧头) — archived by user 2026-06-27
3. `4f870ad3` (Wiki 02:00) — paused, replaced by 07:45/13:35/20:28 windows
4. `821e3498` (Wiki 06:00) — same
5. `bed995a5` (Wiki 13:20) — same
6. `9a016110` (Wiki 21:20) — same
7. `f0533c96` (Wiki 22:15) — same
8. `wiki-route-22-20-final` — paused, superseded
9. `wiki-compile-progress-check` (f3731450d7f2) — completed, one-shot
10. `rainnevo-sunday` (0f155239) — superseded by maintain/4h
11. `c34deb28e5d2` (auto-evolution-self-audit) — script not found, broken since creation

## Merge Candidates

1. **`rainevo-maintain`(每4h) → `rainnevo-gbrain-dream-fallback`(每4h)**: dream-fallback does sync+embed+extract+backlinks, fully contains maintain.sh
2. **`hindsight-verified-score-calc-1700`(17:35) → `scoring-feedback-loop`(17:05)**: verified_score can run as part of feedback loop
3. **`回望闭环健康检查`(18:00) → `评分质量周报-闭环`(周日)**: health check relevance to weekly report

## Frequency Reduction Candidates

1. **huben-forward-regular**: 9次/天 → 7次/天 (drop 21:15/23:15, let 23:30 final drain handle)
2. **fusion-pending-drain**: 48次/天(每30min) → 12次/天(每2h) — mostly empty checks
3. **c6ae4bc14bc2** (finance-change-push): 12次/天(每2h) → 6次/天(每4h)
4. **rainevo-maintain** (if kept): 6次/天(每4h) → 3次/天(每8h)

## Paused Job Analysis

5 Wiki incremental route jobs + wiki-route-final + 2 macwiki-patrol were all paused on 2026-07-05 by `zhuque_system_shutdown`. All 8 are fully superseded by active replacement jobs. Recommend permanent deletion of the Wiki routing ones; macwiki-patrol needs user confirmation.

## Script Examination Notes

| Script Pattern | Same across | Key Insight |
|---|---|---|
| postcrawl-refine-*.sh | 01~05 | All call `postcrawl_refine.py --window crawl-0X` with identical error handling. deliver=local, successful silence |
| huben-forward-regular.sh | With final variant | Actual forwarding is `run_forward_zsjx.sh` with LIMIT=40. Daily total ~30 posts fits in 1.5 rounds |
| rainevo-maintain.sh | N/A | Runs `maintain.sh` — sync+embed+backlinks. Same work as dream cycle |
| scoring-feedback-loop.sh | N/A | Runs `hindsight_scoring_feedback_cron` module — PnL calibration + IC check |
| 5f5f3fcd (评分再平衡) | N/A | Runs `run_score_cron_wrapper.sh` — actual score recalculation, takes up to 2400s |
| refine output files | All 5 | All show `silent (empty output)` — no stdout, writes go to macraw/ via postcrawl_refine.py |
