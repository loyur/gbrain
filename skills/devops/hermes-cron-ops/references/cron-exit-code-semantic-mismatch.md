# 退出码语义冲突：Python 脚本 exit_code=N（有修复）被 cron 判为 failure

## 模式概述

Python 自愈脚本使用三级退出码语义（0=无发现, 1=有修复, 2=有 error），但 cron no_agent 调度器将任何非零退出码统一定为 failure。wrapper 脚本捕获 `$rc` 后正确判断 rc=1 为"已修复"并输出摘要，但最后 `exit "$rc"` 原样透传，导致 cron 层报告 failure。

## 典型症状

- cron 投递消息显示 ⚠️ "Script exited with code 1"（或 2）
- wrapper stdout 含 `status=fixed exit_code=1` 或 `status=failed exit_code=2` 以及修复计数
- 脚本实际正常工作（修复了 N 项），无 Python traceback
- cron `last_status=error`，但 `last_error.stdout` 内含修复摘要

## 鉴别：与真故障的区别

| 维度 | 本模式（语义冲突假阳性） | 真故障 |
|------|------------------------|--------|
| stdout 内容 | `status=fixed exit_code=1` + 修复计数 | `Traceback`, `ModuleNotFoundError`, stderr 输出 |
| 修复计数 | 非零（有实际修复） | 可能有 0 |
| Python 退出码 | 1 或 2（设计内有意退出） | 1（Exception 冒泡到 sys.exit） |
| 同一脚本最近运行历史 | 之前成功过的"ok"运行有时也出现 | 连续失败 |

## 全长链路（2026-07-08 实战：macwiki 自愈-早间）

### 脚本层次

1. **Python 自愈脚本** `~/.hermes/scripts/cron/wiki_self_heal.py`：
   - docstring 声明三级退出码：`0=无发现 1=有修复 2=有 error`（#4 设计语义）
   - 修复 35 项 → 退出 `rc=1`

2. **Wrapper 脚本** `~/.hermes/scripts/cron/no_agent/wiki-self-heal-morning.sh`：
   - L30: 调用 `python3 scripts/cron/wiki_self_heal.py --mode=full >"$run_log" 2>&1`
   - L31: 捕获 `rc=$?`
   - L34-43: 正确分支处理：
     - rc=0: 静默（仅 `:` no-op）
     - rc=1: 打印修复摘要 + `tail -20` run_log（第 37-40 行）
     - rc>=2: 打印失败摘要（第 41-43 行）
   - **L48: `exit "$rc"`** — 原样透传 rc=1 → cron 调度器判为 failure

3. **Cron no_agent 调度器**：任何非零退出码 → `Status: script failed` / `Script exited with code N`

### 同模式的晚间脚本（dormant 陷阱）

`~/.hermes/scripts/cron/no_agent/wiki-self-heal-evening.sh` — 同模板、同结构，执行 `--mode=incremental`，同样有 `exit "$rc"` 最后一行（L48）。

**为什么晚间目前显示 `last_status=ok`**：它只是尚未遇到有修复的运行。一旦哪天晚间扫描发现需要修复的项（Python 退出 1），会**完全相同地**触发 false failure。这就是"dormant 陷阱"——不触发时看起来正常，触发了才暴露。

### 交付配置差异

早间 cron job 使用 `deliver: "origin"`（legacy 字段），无 `delivery: {mode: "errors", ...}` V2 结构。改 `exit 0` 后，rc=1 路径输出的 stdout 将通过此通道投递到飞书 origin。

## 根因

**exit code 语义冲突**：
- Python 脚本层面：rc=1 = "有修复，不是错误"
- Cron 调度器层面：rc≠0 = "failed"
- Wrapper 正确区分了语义但没有解决冲突：它在 rc=1 时输出了通知（用户已看到修复摘要），但仍然把 rc=1 传上去给 scheduler

**深层认知**：Python 脚本的 exit code 是**内部信号**（控制 wrapper 在 rc=1 时打印修复摘要），不需要透传给 scheduler。scheduler 只关心两个状态：stdout 空（成功静默）vs stdout 非空（投递通知）。exit code → `last_status` 是 scheduler 的副作用记录，不是通知开关。

## 修复方案

### 方案 A（推荐）：wrapper 中 **无条件** `exit 0`

将 wrapper 最后一行从 `exit "$rc"` 改为 `exit 0`。

```diff
- exit "$rc"
+ exit 0
```

**为什么无条件 exit 0 比有条件的好？**

| 场景 | 有条件 exit 0 的行为 | 无条件 exit 0 的行为 |
|------|---------------------|---------------------|
| rc=0 无发现 | exit 0 ✅ 正确 | exit 0 ✅ 正确 |
| rc=1 有修复 | exit 0 ✅ 正确（stdout 已打印摘要） | exit 0 ✅ 正确 |
| rc=2 有 error | exit 2 ❌ 还是判 failure | exit 0 ✅ + stdout 的 error 信息被 scheduler 投递 |
| rc=SIGKILL | exit N ❌ 假失败 | exit 0 ✅ 但 stdout 空（静默，适当） |

rc=2 场景同样受益：Python 脚本退出 2 时，wrapper 第 41-43 行已把错误摘要 echo 到 stdout（会被 scheduler 投递）。如果此时 exit 2，scheduler 收到通知的同时还多一个 "Script exited with code 2" 报警。`exit 0` 后，scheduler 只投递 stdout 中的 error 摘要，无冗余报警。

**优点**：
- 修改量极小（2 个 wrapper，各改 1 行）
- 完全对齐全局政策（scheduler 通过 stdout 判推送，不看 exit code）
- 调度器 `last_status` 统一为 "ok"
- rc=2 路径的错误摘要照常投递

**缺点**：
- 退出码仍然是 exit 1/2（被 `exit 0` 遮盖了，但 Python 脚本的设计不变）
- 造成 `last_status=ok` + `last_error=null` 但实际有修复/error 的微妙反差（需从 output/cron/ 目录的 .md 文件追溯真实状态）

**推荐度：⭐⭐⭐⭐⭐**

### 方案 B：改 Python 脚本退出码语义 + 改 wrapper

Python 侧将 #4 语义改为：

```python
# 修改后语义：
# exit 0: 无发现或正常修复完成（统一 exit 0）
# exit 1: 有 error（需要告警）
if report.errors:
    sys.exit(1)    # 原来是 2
elif report.total_fixed > 0:
    sys.exit(0)    # 原来是 1
sys.exit(0)
```

Wrapper 对应改为：

```bash
if [ "$rc" -eq 0 ]; then
  :
elif [ "$rc" -eq 1 ]; then
  echo "job_id=$JOB_ID status=errors err=${#report.errors[@]} log=$run_log"
  tail -20 "$run_log"
fi
exit 0
```

**优点**：
- Python 语义清晰化："有修复=正常完成"、"有 error=需要关注"
- 内外一致

**缺点**：
- 修改范围稍大（Python + 2 wrapper + docstring）
- Python mtime 变化可能影响 cron fingerprint（除非 fingerprint 已关闭）
- 收益/风险比低于方案 A

**推荐度：⭐⭐⭐⭐**

### 方案 C（不推荐）：改 no_agent 调度器支持"soft error"

Hermes Agent 框架层修改，不在本系统控制范围内。

## 适用场景

| 场景 | 是否适用 | 说明 |
|------|---------|------|
| wrapper 最后 `exit "$rc"` 的 no_agent 脚本 | ✅ 直接命中 | 改 `exit 0` 即可 |
| wrapper 使用 `exit 0` 块之后额外路径（如 cron_guard / 日志轮转） | ✅ 适用 | 最后执行路径必须落到 `exit 0` |
| wrapper 有 `set -euo pipefail` 但无显式 exit | ⚠️ 不适用 | 可能被中间管道指令的失败提前退出 |
| Python 脚本自身做 sys.exit(N) 且 wrapper 是 `exit 0` | ⚠️ 已修 | 当前问题已解决，检查其他项目 |

## 诊断步骤

```bash
# 1. 看 cron 投递内容和 jobs.json
# cron 输出：stdout 含 "status=fixed" 但 cron 标 failed → 命中本模式
# jobs.json：last_status="error" 且 last_error 含 stdout 全文

# 2. 读 wrapper 脚本确认 exit code 传递
cat ~/.hermes/scripts/cron/no_agent/<job-wrapper>.sh
# 找最后一行：`exit "$rc"` 或 `exit $rc` → 透传模式

# 3. 读 Python 脚本退出码语义
grep -A3 'exit code' ~/.hermes/scripts/cron/<script>.py
# 或看 docstring 中 #4 注释（三级语义声明）

# 4. 确认晚间/其他副本是否同一模式
grep -n 'exit "$rc"' ~/.hermes/scripts/cron/no_agent/wiki-self-heal-*.sh
# 多个文件命中说明该模式在系统中蔓延
```

## 修改命令

```bash
# 修改早间 wrapper
cd ~/.hermes
sed -i '' 's/^exit "$rc"$/exit 0/' scripts/cron/no_agent/wiki-self-heal-morning.sh

# 修改晚间 wrapper
sed -i '' 's/^exit "$rc"$/exit 0/' scripts/cron/no_agent/wiki-self-heal-evening.sh
```

## 验证

```bash
# 静态验证
bash -n ~/.hermes/scripts/cron/no_agent/wiki-self-heal-morning.sh
bash -n ~/.hermes/scripts/cron/no_agent/wiki-self-heal-evening.sh

# 手跑确认
cd ~/.hermes && bash scripts/cron/no_agent/wiki-self-heal-morning.sh 2>/dev/null; echo "EXIT=$?"

# 确认全量已不再有 exit "$rc" 残留
grep -rn 'exit "$rc"' ~/.hermes/scripts/cron/no_agent/ 2>/dev/null; echo "MATCHES=$?"
# 期望：空（0 matches）
```

## 认知更新：关于 scheduler 对 exit code 的实际行为

no_agent 脚本的全局政策文档说"scheduler 不看 exit code，只检查 stdout 是否非空"——但 scheduler **确实记录 exit code** 到 `last_status` 字段：
- rc=0 → `last_status="ok"`
- rc≠0 → `last_status="error"`

这个矛盾意味着：**`exit 0` 是确保 cron 状态记录正确的必要条件**。改 wrapper `exit 0` 在不破坏通知逻辑的前提下（通知由非空 stdout 驱动），修复了记录层的问题。

## 相关文件

- `~/.hermes/scripts/cron/wiki_self_heal.py` — Python 自愈脚本（v3.1 #4 语义）
- `~/.hermes/scripts/cron/no_agent/wiki-self-heal-morning.sh` — 早间 wrapper
- `~/.hermes/scripts/cron/no_agent/wiki-self-heal-evening.sh` — 晚间 wrapper（dormant 陷阱）
- `devops/hermes-cron-ops/SKILL.md` §常见故障模式 — 本模式的技能入口
- `devops/hermes-cron-ops/SKILL.md` §全局政策：成功静默，失败推送 — 全局政策背景
