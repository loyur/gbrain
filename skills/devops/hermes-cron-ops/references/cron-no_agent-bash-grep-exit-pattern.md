# bash 3.2 `set -euo pipefail` × `grep` 命令替换 exit 1 模式

> 2026-06-24 实战于 `run_all_cron_launcher.sh` auto-repair 块。
> 修复 commit: `09d941c376`

## 症状

cron no_agent job 报 `exit_code=1, duration_seconds=0`，日志尾部只有 WARN 行（如 `HERMES_CRON_WARN`），没有 HEALED 行，脚本在 auto-repair 块或健康检查块中途退出。

## 触发链

```
脚本有 `set -euo pipefail`
  → 进入 auto-repair / 健康检查块
  → `grep "^KEY=" .env | head -1 | cut -d= -f2-`
  → .env 中 **没有** 该 KEY
  → `grep` 返回 1（无匹配）
  → `set -o pipefail` 传播退出码
  → macOS bash 3.2.57 中 `set -e` 在命令替换内触发隐式 exit
  → 脚本在 `echo HERMES_CRON_HEALED` 之前 exit 1
  → `duration=0, exit_code=1`
```

## 诊断

- `exit_code=1, duration_seconds=0` → 脚本在第一条业务命令前后就退出
- 日志只到 WARN，不到 HEALED / DONE
- `.env` 或配置文件中搜不到目标 KEY
- bash 版本为 `3.2.57(1)-release`（macOS 内置）

## 修复模式

在失败时会返回非零的 grep/curl/command-substitution 行末尾加 `|| true`：

```bash
# 修复前
FEISHU_URL=$(grep "^FEISHU_WEBHOOK=" .../.env | head -1 | cut -d= -f2-)

# 修复后
FEISHU_URL=$(grep "^FEISHU_WEBHOOK=" .../.env | head -1 | cut -d= -f2- || true)
```

## 预防规则

1. `set -euo pipefail` 下，所有命令替换必须兜底 `|| true`，除非业务上该命令失败必须 abort
2. 检查 `.env` 中是否真有该 KEY；没有就清理对应代码路径，不要留一个注定失败的 grep
3. 尽量用 `[[ -n "$VAR" ]]` 替代 `grep "^VAR=" .env`，从环境变量读取而不是运行时 grep

## 批量扫描

```bash
cd /Users/loyuruan/.hermes
# 找所有 set -euo pipefail + grep 命令替换组合的 no_agent wrapper
rg -l 'set -[a-z]*e' scripts/cron/no_agent/ | xargs rg -l 'grep.*\$('
```
