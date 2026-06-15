# Brief: <job-name> 自愈修复

> 模板：玄武巡检发现需修复问题时，首次派工青龙的标准化 Brief。

## 问题对象

- **Job name**: <name>
- **Job ID**: `<id>`
- **Schedule**: `<cron-expr>`
- **最近 output**: `/Users/loyuruan/.hermes/cron/output/<id>/<latest>.md`
- **错误摘要**: <one-line error>
- **最近一次成功**: <last-success-time or "未知">
- **最近一次失败**: <last-failure-time>

## 证据

```text
<粘贴 jobs.json 摘要、最近 output 摘要、heal_state 摘要、相关 git log>
```

## 修复要求

1. 定位根因，只修复该 job 相关问题。
2. 保护无关未提交改动；不要覆盖用户改动。
3. 使用最小修复，不做无关重构。
4. 完成 fresh verification。
5. 执行 `scripts/review_gate.sh`；必要时用 `CODEX_REVIEW_PATHS` 限定本次改动文件。
6. gate 通过后 commit，message 使用 `fix(self-heal): <job-id> ...`。

## 高后果边界

如果修复涉及权限、凭证、provider、SQL/迁移、删除/清理、重启、实盘交易或对外发送消息，先 BLOCKED，说明所需确认，不得直接执行。

## 回传格式

```text
DONE / DONE_WITH_CONCERNS / BLOCKED
- 根因：
- 改动文件：
- 验证：
- review gate：
- commit：
- 残余风险：
```
