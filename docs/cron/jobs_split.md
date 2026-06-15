# Cron Jobs Split File Model

## 拆分原则

`cron/jobs.json` 拆分为两个文件：

| 文件 | 内容 | Git 跟踪 | 说明 |
|---|---|---|---|
| `cron/jobs.config.json` | 身份、调度、payload、delivery、skills | ✅ 跟踪 | 构成 job 定义，人工/系统创建时确定 |
| `cron/jobs.runtime.json` | state、next_run_at、last_*、paused_*、repeat_completed | ❌ 忽略 | scheduler 运行态推进，不应进 git |
| `cron/jobs.json` | 合并视图（config + runtime） | ✅ 跟踪 | 仅迁移/export 时刷新，runtime 写不触发 |

## 字段归属

**Config（git-tracked）**：
`id`、`name`、`enabled`、`agentId`、`createdAtMs`、`sessionTarget`、`sessionKey`、`wakeMode`、`schedule`（含子字段）、`schedule_display`、`payload`（含子字段）、`delivery`（含子字段）、`deliver`、`origin`、`no_agent`、`script`、`prompt`、`skills`、`skill`、`model`、`provider`、`base_url`、`enabled_toolsets`、`context_from`、`workdir`、`timeoutSeconds`（legacy top-level）、`command_sha256`（legacy top-level）、`repeat.times`

**Runtime（gitignored）**：
`state`、`next_run_at`、`last_run_at`、`last_status`、`last_error`、`last_delivery_error`、`paused_at`、`paused_reason`、`updatedAtMs`（legacy）、`repeat.completed` → `repeat_completed`

**Merged-only**：
`jobs`（容器）、`updated_at`（顶层时间戳）

## 兼容策略

方案：保留 `jobs.json` 为 generated merged view，但不作为主写入源。

- `load_jobs()` 优先读 split（config + runtime 合并），fallback legacy
- `save_jobs()` 写 split（config + runtime），同时刷新 merged view
- runtime-only 写入（`mark_job_run`、`advance_next_run`、`get_due_jobs` recovery）只写 runtime，不碰 config/merged view
- config 写入（`create_job`、`update_job`、`remove_job`、`pause`、`resume`、`trigger`、`rewrite_skill_refs`）同时写 config + runtime + merged view

## 迁移步骤

```bash
# 1. 备份
cp ~/.hermes/cron/jobs.json ~/.hermes/reports/incident-jobs-split-$(date +%Y%m%d_%H%M%S)/jobs.json.backup
sha256sum ~/.hermes/cron/jobs.json > ~/.hermes/reports/incident-jobs-split-*/jobs.json.backup.sha256

# 2. Dry-run 审核
python3 ~/.hermes/scripts/cron/migrate_jobs_split.py --home ~/.hermes --dry-run

# 3. 正式迁移
python3 ~/.hermes/scripts/cron/migrate_jobs_split.py --home ~/.hermes --write --write-merged-view

# 4. 验证
python3 -c "import json; d=json.load(open('~/.hermes/cron/jobs.config.json')); print('config jobs:', len(d.get('jobs',[])))"
```

## 回滚

```bash
git revert <commit-sha>
cp ~/.hermes/reports/incident-jobs-split-<timestamp>/jobs.json.backup ~/.hermes/cron/jobs.json
rm -f ~/.hermes/cron/jobs.config.json ~/.hermes/cron/jobs.runtime.json
```

## 测试

```bash
cd ~/hermes-agent
python3.11 -m pytest tests/cron/test_jobs_split.py -v
```
