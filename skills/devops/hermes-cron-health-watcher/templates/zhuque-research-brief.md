# Brief: <job-name> 青龙失败后根因复盘与修复方案

> 模板：青龙首次修复失败、超时、gate fail 或结论不清时，派朱雀研究方案。朱雀只研究和出方案，不执行落地。

## 背景

- **Job name**: <name>
- **Job ID**: `<id>`
- **Schedule**: `<cron-expr>`
- **最近 output**: `/Users/loyuruan/.hermes/cron/output/<id>/<latest>.md`
- **原始错误摘要**: <one-line error>
- **青龙结果**: <DONE_WITH_CONCERNS / BLOCKED / timeout / gate fail / same failure repeated>
- **青龙证据**: <commit hash, diff summary, gate output, or failure transcript>

## 朱雀任务

1. 复盘青龙失败原因。
2. 重新定位根因，区分代码 bug、配置问题、调度窗口、外部服务、投递层 best-effort。
3. 输出最小修复方案，不执行、不提交、不做外部副作用。
4. 标出风险边界和需要用户确认的高后果项。
5. 给出可直接交给青龙落地的执行 Brief。

## 输出要求

```text
ROOT_CAUSE:

WHY_QINGLONG_FAILED:

REPAIR_PLAN:
- 文件/函数：
- 改动要点：

VERIFICATION:
- 命令：
- 期望：

RISKS_OR_CONFIRMATIONS:

QINGLONG_EXECUTION_BRIEF:
```
