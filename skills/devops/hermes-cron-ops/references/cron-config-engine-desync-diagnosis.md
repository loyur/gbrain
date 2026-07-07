# Cron 注册同步诊断：jobs.config.json vs jobs.json 双源校验

## 问题背景

Hermes cron 有两套注册源：
- **`jobs.config.json`**（V2 配置源，git 跟踪）—— 定义 cron 的完整配置（id/name/schedule/agentId/payload/delivery 等）
- **`jobs.json`**（引擎运行时调度源，`.gitignore` 中，不 commit）—— scheduler 实际读取的完整 job 列表

两套源**应该同步**。当它们不一致时，job 定义在 config 中但引擎不调度——表现为 job 定义存在、脚本存在、wrapper 存在，但 watchdog 从未跑过（无 output 目录、无日志、无报告产出）。

## 用户记忆模式

用户通常**记得**他们注册了某些 cron，而且事实上也确实在 `jobs.config.json` 里找到定义。但第一次巡查可能只查 `cronjob action=list`（引擎 runtime），会发现 job 不存在。如果用户说"我明明注册了"——**不要直接接受"未注册"结论**，必须检查 config 源。

## 诊断流程

### 第1步：全量对比（找出差异）

```bash
python3 -c "
import json

# 加载 config 源
with open('/Users/loyuruan/.hermes/cron/jobs.config.json') as f:
    data = json.load(f)
config_jobs = data if isinstance(data, list) else data.get('jobs', [])
config_ids = {j.get('id') for j in config_jobs}

# 加载 engine 源
with open('/Users/loyuruan/.hermes/cron/jobs.json') as f:
    data = json.load(f)
engine_jobs = data if isinstance(data, list) else data.get('jobs', [])
engine_ids = {j.get('id') for j in engine_jobs}

in_config_not_engine = config_ids - engine_ids
in_engine_not_config = engine_ids - config_ids

print(f'config 有 {len(config_ids)} 个 job, engine 有 {len(engine_ids)} 个 job')
print(f'差异: config→engine 缺失 {len(in_config_not_engine)} 个')

if in_config_not_engine:
    print('\n在 config 但不在 engine（需注册到 engine 的 job）:')
    for j in config_jobs:
        if j.get('id') in in_config_not_engine:
            print(f'  {j.get(\"id\"):45s} | {j.get(\"name\",\"?\"):40s} | agent={j.get(\"agentId\",\"?\")} | enabled={j.get(\"enabled\",\"?\")}')
"
```

### 第2步：确认实际运行状态（不要只依赖 `cronjob list`）

```bash
# 1. 看 output 目录是否有历史运行记录
ls -lt ~/.hermes/cron/output/<job_id>/ 2>/dev/null

# 2. 看 no_agent 日志
find ~/.hermes/logs/cron/no_agent -name "*<job_id>*" 2>/dev/null | head -5

# 3. 看业务日志/报告
ls -lt <业务日志目录> 2>/dev/null | head -5
```

### 第3步：分诊

| 情况 | 诊断 | 处理 |
|------|------|------|
| config 有 + engine 无 + output 空 + 日志空 | **引擎从未调度** — 注册同步断裂 | 同步到 jobs.json |
| config 有 + engine 无 + output 有 + 日志有 | **引擎通过其他机制调度了**（如之前同步过，后来同步断裂但运行记录保留） | 先确认当前是否仍在运行，再决定是否重新同步 |
| config 无 + engine 有 | **runtime 残留** — engine 有但 config 没有 | 可以不动（保持运行），或同步回 config |
| 两者一致 | 正常 | — |

## 常见拆解案例

### 案例1：多个重叠系统

```
jobs.config.json 中 wiki-health-patrol (06:30, no_agent, wiki_health_patrol.py)
                   + macwiki_patrol_dispatch.sh (09:00/21:00, hermes --profile xuanwu)
jobs.json 中       无任何 patrol job
```

用户印象"玄武早晚巡查 macwiki/macraw"对应的是 **macwiki_patrol_dispatch.sh**（09:00/21:00，派玄武 agent 做完整巡检），而 **wiki-health-patrol**（06:30，Python 脚本 7 条规则）是另一套自动规则检查。两个脚本都已编写、报告模板都存在、产出了历史报告，但 **jobs.json 中没有注册任何一方** → 7月全部停跑一周。

### 案例2：部分同步断裂

18 个 job 在 config 但不在 engine，包括 wiki-health-patrol、5 个 wiki 编译窗口（01/05/13/21/22:20）、rainevo-maintain、wiki-backup、回望健康检查等。

部分玄武 job（如 rainevo-maintain）虽然不在 engine 中也**通过 no_agent shell wrapper 实际跑了**（有 cron_guard 日志），说明 scheduler 可能通过 jobs.config.json 热加载了部分字段，但 `cronjob list` 不展示。

## 修复路径

### 将 config 中缺失的 job 注册到 engine（同步到 jobs.json）

前提：必须先拿到正确的 job 定义格式（不要自己猜字段）。`jobs.json` 中每条 job 使用 V2 payload 格式：

```json
{
  "id": "<job-id>",
  "name": "<中文名称>",
  "description": "<职责说明>",
  "enabled": true,
  "createdAtMs": <unix_ms>,
  "agentId": "xuanwu",
  "schedule": {
    "kind": "cron",
    "expr": "30 6 * * *",
    "tz": "Asia/Shanghai"
  },
  "sessionTarget": "isolated",
  "wakeMode": "now",
  "no_agent": true,
  "script": "cron/no_agent/<wrapper>.sh",
  "payload": {
    "kind": "noAgentScript",
    "message": "描述消息",
    "command_sha256": "<SHA256>",
    "timeoutSeconds": 300
  },
  "delivery": {
    "mode": "errors",
    "channel": "feishu",
    "bestEffort": true
  },
  "deliver": "feishu",
  "fire_claim": null
}
```

### 2026-07-07 实战修复模式

修复前先确认：
1. wrapper 脚本是否存在（`ls ~/.hermes/scripts/cron/no_agent/<wrapper>.sh`）
2. SHA256 是否需要更新（`shasum -a 256 <wrapper>`）
3. engine 已有 job 的最后一条的 `fire_claim: null` 位置（用于新增）

修复步骤：
1. 使用 `cronjob(action='create', ...)` API 逐个注册（不直接编辑 jobs.json）
2. 或使用 `delegate_task` 派青龙批量注册（参考 `hermes-cron-ops` 新建 cron 铁律 §三文件模式）
3. 注册后 `cronjob action=list` 确认 `script` 和 `no_agent` 字段正确

### 注册后应验证

```bash
# 1. 确认已在 engine 列表中
cronjob action=list | grep <job_id>

# 2. 确认 no_agent=true（新建 job 默认不是 no_agent）
# 如果缺少，用 cronjob update 补

# 3. 等自然触发或手动 cronjob run 验证
cronjob(action='run', job_id='<job_id>')

# 4. 查产出
find ~/.hermes/cron/output/<job_id>/ -mmin -5 2>/dev/null | head -3
find ~/.hermes/logs/cron/no_agent -name "*<job_id>*" -mmin -5 2>/dev/null | head -3
```

## 相关参考

- `hermes-cron-ops/SKILL.md` §新建 cron job 从系统派工 Brief（三文件模式）
- `hermes-cron-ops/SKILL.md` §Profile-Specific Cron Dispatch
- `hermes-cron-ops/SKILL.md` §Pitfall 34: 创建 cron job 时缺少 payload 字段（V2 不完整）
