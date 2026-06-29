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
4. **首选移除 `set -e`**：对诊断/报告类脚本（健康检查、快速状态报告），直接去掉 `set -e` 保留 `set -uo pipefail` 即可。grep 无匹配时平稳继续运行，无需每行加 `|| true`。
5. **`tail` 管道也需要垫片**：`grep ... | tail -5` 在 `pipefail` 下，grep 无匹配/文件不存在时 exit 非零也会传播 → 加 `|| true`：
   ```bash
   grep "pattern" /path/file 2>/dev/null | tail -5 || true
   ```

## 变种：Broken pipe 在 cron runner 侧的呈现

### 症状

cron no_agent job 报 `⚠️ Cron 'xxx' failed: [Errno 32] Broken pipe`，但手动跑同脚本 exit 0。

### 触发链

```
脚本有 `set -euo pipefail`
  → `grep -c "pattern" /path/to/log 2>/dev/null`
  → 文件不存在 → grep exit 2
  → `set -eo pipefail` 传播 → 脚本异常终止
  → cron runner (Python) 正在从子进程 stdout 管道读输出
  → 子进程突然关闭写端 → Python 侧 `[Errno 32] Broken pipe`
  → 报错信息显示 Broken pipe 而非 exit_code=1
```

### 诊断要点

- 手动跑脚本 exit 0 正常 → **触发条件取决于运行时状态**（gateway.log 存在/不存在、grep 匹配数等）
- `[Errno 32]` 是 Python 级错误，不反映脚本真实 exit code
- 关键：`set -e` 让脚本在可恢复的 grep 失败时直接退出，cron runner 被管道断开猝不及防

### 修复

```bash
# 1. 去掉 -e（对只读诊断脚本首选）
set -uo pipefail

# 2. 或逐行垫片
grep "pattern" /path/log 2>/dev/null || true
```

## 变种：`set -e` 全脚本保护 vs 逐行垫片

当脚本有大量 grep/curl 等可能失败的命令（如健康检查脚本），逐行垫片繁琐易漏。两档策略：

| 做法 | 适用场景 | 风险 |
|------|---------|------|
| 去掉 `set -e`，保留 `set -uo pipefail` | 诊断/报告/健康检查脚本（无破坏性写操作） | grep 失败不会终止脚本，但后续命令要处理空变量 |
| 保留 `set -euo pipefail` + 逐行 `|| true` | 关键业务脚本（顺序执行不可跳步） | 漏掉一条垫片就可能导致静默跳过下游 |

**建议**：如果脚本只读不写（health check、status report、log summary），直接去掉 `set -e` 是最简洁的方案。

## 变种：`grep -c || echo "0"` 双输出陷阱

当用 `grep -c` 在命令替换中计数且希望无匹配时兜底为 "0"：

```bash
# ❌ 错误写法 — 会输出两行 "0"
error_count=$(grep -c "pattern" /path/to/log 2>/dev/null || echo "0")
# 实际输出：error_count="0\n0"
# └─ grep -c 打印 "0" 到 stdout（即使 exit 1）
# └─ || echo "0" 再多加一行 "0"
```

**根因**：`grep -c` 在无匹配时 exit code = 1（触发 `||`），但**依然打印 "0" 到 stdout**。`|| echo "0"` 再加一行 "0" → 命令替换捕获双行。

**修复**：去掉 `|| echo "0"`，直接取 grep 结果：

```bash
# ✅ 正确 — grep -c 永远打印计数（0+），不需要 || 兜底
error_count=$(grep -c "pattern" /path/to/log 2>/dev/null || true)
error_count="${error_count:-0}"
```

或用 if 分支：
```bash
if error_count=$(grep -c "pattern" /path/to/log 2>/dev/null); then
  :  # grep 找到匹配
else
  error_count=0  # 无匹配
fi
```

**注意**：`set -euo pipefail` 下 `|| true` 仍然是必需的（防 exit 1 传播），但不要用 `|| echo "0"` 画蛇添足。

## 批量扫描

```bash
cd /Users/loyuruan/.hermes
# 找所有 set -euo pipefail + grep 命令替换组合的 no_agent wrapper
rg -l 'set -[a-z]*e' scripts/cron/no_agent/ | xargs rg -l 'grep.*\$('
```
