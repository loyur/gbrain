# Feishu Delivery `deliver: "origin"` + `thread_id` → [99992402]

> 2026-07-04 实战：skill-index-weekly cron 持续报 `[99992402] field validation failed`

## 症状

- Cron job 执行成功（`last_status=ok`）
- 但投递失败：`delivery_error: Feishu send failed: [99992402] field validation failed`
- cron 配置：`deliver: "origin"`，且 `origin` 段包含 `thread_id` 指向一个飞书话题群

## 根因

`deliver: "origin"` 让 Hermes cron 引擎将消息投递回创建该 cron 的原始会话/话题。

当 `origin` 包含 `thread_id` 时（飞书话题群），Hermes 的投递链路使用飞书 `create` API 发送消息。但飞书话题群的回复必须用 `reply` API，`create` API 不识别 `thread_id`。

结果：飞书 API 返回 `[99992402] field validation failed`——消息体字段格式不符飞书规范（因为传了不兼容的 thread 参数）。

## 修复

### 方案 A（推荐）：改为 `deliver: "feishu"`

把 `deliver` 从 `"origin"` 改为 `"feishu"`，并删除 `origin` 段：

```python
import json
path = '~/.hermes/cron/jobs.json'
with open(path) as f:
    data = json.load(f)

for entry in data.get('jobs', []):
    if entry.get('name') == 'skill-index-weekly':
        entry['deliver'] = 'feishu'
        entry.pop('origin', None)

with open(path, 'w') as f:
    json.dump(data, f, indent=2, ensure_ascii=False)
```

效果：消息投递到飞书 Home 频道（而非特定话题），不再依赖 `thread_id`。

### 方案 B：如果必须投回原话题

需要修改 Hermes cron 投递引擎代码，对携带 `thread_id` 的 `origin` 走飞书 `reply` API 而非 `create`。这涉及平台层改动（`hermes-agent/gateway/platforms/feishu/`），非配置文件可解。

## 验证

改完后立即用 `cronjob(action='list', job_id='...')` 查看 delivery 配置：

```python
for entry in data.get('jobs', []):
    if 'skill-index' in entry.get('name',''):
        print(f'deliver: {entry.get("deliver")}')
        print(f'origin: {entry.get("origin", "not set")}')
```

下次 cron tick（或手动 `cronjob(action='run')`）会用新配置投递。

## 涉及路径

- `~/.hermes/cron/jobs.json` — cron 配置文件（`deliver` + `origin` 字段）
- 修改后无需重启 gateway（scheduler 每 ~60s 重读磁盘配置）

## 查看当前状态

```bash
python3 -c "
import json
with open('$HOME/.hermes/cron/jobs.json') as f:
    data = json.load(f)
for entry in data.get('jobs', []):
    name = entry.get('name','')
    if 'skill-index' in name or ('weekl' in name.lower() and 'backup' not in name.lower()):
        print(f'{name}:')
        print(f'  deliver: {entry.get(\"deliver\",\"?\")}')
        print(f'  origin: {entry.get(\"origin\",\"not set\")}')
        print(f'  last_delivery_error: {entry.get(\"last_delivery_error\",\"none\")}')
"
```
