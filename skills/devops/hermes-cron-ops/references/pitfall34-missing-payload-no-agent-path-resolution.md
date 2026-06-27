# Pitfall 34: no_agent cron 缺少 `payload` 字段导致双重 `scripts/` 路径解析

## 现象

- `last_error="Script not found: /Users/loyuruan/.hermes/scripts/scripts/cron/no_agent/<job>.sh"`（双重 `scripts/`）
- `script` 字段本身**没有** `scripts/` 前缀（正确格式如 `cron/no_agent/foo.sh`）
- 脚本文件**实际存在**于 `~/.hermes/scripts/cron/no_agent/foo.sh`
- 同 family 兄弟 job 的 `script` 字段相同格式但正常执行

## 根因

Hermes cron scheduler 有两种 job 格式：
- **V2（完整）**：包含 `payload` 字段（`kind: "noAgentScript"`）+ `delivery` + `sessionTarget` + `wakeMode` + `agentId`
- **V1（legacy）**：只含 `script` + `no_agent` + `schedule`，**缺少 `payload`**

当 job 是 V1 格式时，scheduler 走 legacy 路径解析代码，会**多拼一级 `scripts/`**——把 `script` 字段的相对路径解析成 `~/.hermes/scripts/scripts/...`（双重），而不是正确的 `~/.hermes/scripts/...`。

这与 Pitfall 30/31 **不同**——那里是 `script` 字段本身写了 `scripts/` 前缀。这里 `script` 字段正确，但缺少 `payload` 导致解析代码走错分支。

## V1 vs V2 格式对比

| 字段 | V1（legacy，会炸） | V2（正确） |
|---|---|---|
| `payload` | ❌ 缺失 | `{kind: "noAgentScript", message: "...", command_sha256: "...", timeoutSeconds: 300}` |
| `delivery` | ❌ 缺失 | `{mode: "errors", channel: "feishu", bestEffort: true}` |
| `sessionTarget` | ❌ 缺失 | `"isolated"` |
| `wakeMode` | ❌ 缺失 | `"now"` |
| `agentId` | ❌ 缺失 | `"qinglong"` 或对应角色 |
| `script` | `"cron/no_agent/foo.sh"` ✓ | `"cron/no_agent/foo.sh"` ✓ |
| `no_agent` | `true` ✓ | `true` ✓ |

## 诊断

```bash
# 1. 确认双重 scripts/ 路径
hermes cron list 2>/dev/null | grep -B2 -A5 "error: Script not found.*scripts/scripts/"

# 2. 检查 job 是否缺少 payload 字段
python3 -c "
import json
with open('/Users/loyuruan/.hermes/cron/jobs.json') as f:
    jobs = json.load(f)['jobs']
for j in jobs:
    if 'scoring-feedback' in j.get('name','').lower() or 'scripts/scripts' in (j.get('last_error','') or ''):
        print(f'ID: {j[\"id\"]}')
        print(f'Has payload: {\"payload\" in j}')
        print(f'Has delivery: {\"delivery\" in j}')
        print(f'Has sessionTarget: {\"sessionTarget\" in j}')
        print(f'Script: {j.get(\"script\")}')
        print(f'Last error: {j.get(\"last_error\")}')
"

# 3. 确认脚本实际存在
ls -la ~/.hermes/scripts/cron/no_agent/<job>.sh
```

## 修复步骤

### 核心认知：`cronjob create` 并不自动生成 V2 字段

**2026-06-26 实战纠正**：`cronjob(action='create', no_agent=True)` 创建的是 **V1 格式**（缺少 `payload`/`delivery`/`sessionTarget`/`wakeMode`/`agentId`），不会自动生成完整 V2 结构。必须手动补全。

完整修复分五个步骤：

### 1. 移除旧 job

```bash
cronjob(action='remove', job_id='<id>')
```

### 2. 重新创建（先拿到一个 basic job 占位）

```bash
cronjob(
  action='create',
  name='<中文名称>',
  schedule='<cron 表达式>',
  deliver='feishu',
  script='cron/no_agent/<job>.sh',
  no_agent=True,
  prompt='no-agent script: <描述>'
)
```

### 3. 手动补全 V2 字段到 jobs.json

`cronjob create` 不会自动生成 `payload`/`delivery`/`sessionTarget`/`wakeMode`/`agentId`。必须手动编辑 `cron/jobs.json` 补全。推荐用 python 脚本操作：

```python
# 参考同类正常 job（如 finalize-pending-close-1505）的字段结构
target_id = '<job-id>'
new_fields = {
  "agentId": "baihu",           # 或对应角色
  "sessionTarget": "isolated",
  "wakeMode": "now",
  "payload": {
    "kind": "noAgentScript",
    "message": "Runs scripts/cron/no_agent/<job>.sh without LLM.",
    "command_sha256": "",
    "timeoutSeconds": 300
  },
  "delivery": {
    "mode": "errors",
    "channel": "feishu",
    "bestEffort": True
  }
}
import json
with open('/path/to/.hermes/cron/jobs.json') as f:
    data = json.load(f)
for j in data['jobs']:
    if j['id'] == target_id:
        j.update(new_fields)
        break
with open('/path/to/.hermes/cron/jobs.json', 'w') as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
```

### 4. 同步到 jobs.config.json（关键！）

`cron/jobs.json` 被 `.gitignore` 忽略，改动不进入 git。必须把 job 定义**同步追加到 `cron/jobs.config.json`**（配置源文件，被 git tracked），否则配置不可追溯且 review gate 无法覆盖。

```python
with open('/path/to/.hermes/cron/jobs.config.json') as f:
    config = json.load(f)
# 构建与新 job 相同的完整定义（含 V2 字段）
config['jobs'].append(new_job_definition)
config['updated_at'] = '...'
with open('/path/to/.hermes/cron/jobs.config.json', 'w') as f:
    json.dump(config, f, indent=2, ensure_ascii=False)
```

### 5. 验证

```bash
# 检查 jobs.json 中字段完整性
cd ~/.hermes && python3 -c "
import json
with open('cron/jobs.json') as f:
    jobs = json.load(f)['jobs']
for j in jobs:
    if j['id'] == '<job-id>':
        print(f'payload: {\"payload\" in j}')
        print(f'delivery: {\"delivery\" in j}')
        print(f'sessionTarget: {\"sessionTarget\" in j}')
        print(f'wakeMode: {\"wakeMode\" in j}')
        print(f'agentId: {\"agentId\" in j}')
"

# 确认 jobs.config.json 也包含该 job
python3 -c "
import json
with open('cron/jobs.config.json') as f:
    config = json.load(f)
for j in config['jobs']:
    if j['id'] == '<job-id>':
        print('Found in config:', j['name'])
        break
"
```

### 6. 走 review gate

```bash
cd ~/.hermes && bash scripts/review_gate.sh
```

注意：`cron/jobs.json` 被 `.gitignore` 忽略，review gate 只检查 `cron/jobs.config.json` 的改动。通过后 commit config 源文件。

## 案例（2026-06-26，两轮修复记录）

### 第一轮（pitfall 初始方案，仅 remove + recreate）

**Job**: `评分反馈闭环(统一评分验证)`（初始 ID: `157fb69cb39c`）
- 失败：`Script not found: .../scripts/scripts/cron/no_agent/scoring-feedback-loop.sh`（双重路径）
- 修复法：remove + recreate → job ID `a1ddd7141a50`
- 结果：**故障依旧** — cronjob create 没有生成 V2 字段，V1 legacy 路径解析仍在触发

### 第二轮（手动补全 V2 字段 + 同步 config）

**Job ID**: `e7e1e18353e5`
- 修复：remove(a1ddd7141a50) → cronjob create → 手动编辑 jobs.json 补 V2 字段 → 同步到 jobs.config.json → review gate PASS → commit `bb8e9c31`
- 关键教训：`cronjob create` 不生成 V2 字段，必须手动补全 + 同步 config 源文件

## 全仓排查

扫描所有 runtime job，找出可能缺少 `payload` 的：

```bash
python3 -c "
import json
with open('/Users/loyuruan/.hermes/cron/jobs.json') as f:
    jobs = json.load(f)['jobs']
missing = [j for j in jobs if j.get('no_agent') and 'payload' not in j]
for j in missing:
    print(f'{j[\"id\"]:40s} {j.get(\"name\",\"\"):30s} script={j.get(\"script\")}')
print(f'--- {len(missing)} jobs missing payload field ---')
"
```

所有不完整的 job 应逐个 remove + recreate。
