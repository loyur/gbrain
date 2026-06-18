# I-002 wiki-compile-router SIGKILL — 青龙一站式执行报告

## §0 元信息

- **Incident**: I-002 wiki-compile-router SIGKILL 6 wrapper 批量修
- **日期**: 2026-06-18
- **角色**: 青龙 (qinglong)
- **通道**: 方案+执行合一（一站式，跳朱雀）
- **主公指令**: 2026-06-18 09:0X \"青龙出方案青龙修\"

## §1 背景摘要

### 时间线
- 05:24:09 5:20 cron SIGKILL, rc=1 / duration=213s / run_log 0 字节
- 07:58:06 补跑 SIGKILL, rc=-9 / run_log 214 字节（家族 B 经典指纹）
- 07:57 wiki_compile_router_cron.log returncode=-9, "scored 2259 groups" 评分中段被截断
- 09:0X 主公明示立项修 → 青龙出方案+执行

### 已排除假设
- ✗ mktemp 字面路径坑（pitfall 8a）：wrapper 模板 `XXXXXX` 合法 + 残留空
- ✗ launchd jettison 风暴（pitfall 18）：log show 5:15-8:05 空
- ✗ silent 误报（pitfall 12）：output 明确 exit code

### 待评估假设（根因排序）
- **H1** (P=~50%): 家族 B SIGKILL 来自 macOS 进程管理（runningboard / 子进程配额），launchd log show 范围未覆盖
- **H2** (P=~30%): Python 子进程在 2259 groups 评分 + LLM 并行调用阶段 memory 峰值超阈值
- **H3** (P=~10%): launchd 机会性 SIGKILL
- **H4** (P=~5%): wiki_compile_router.py 697 行潜在 bug
- **H5** (P=~0%): mktemp 陷阱（已排除）

## §2 修法方案（A1 — 主路径）

**修法**: wrapper 外层一次性 SIGKILL 重试 1 次（pitfall 14 A1 模板）

### 修法细节
在 wrapper `rc=$?` 后、`if [ "$rc" -eq 0 ]` 前插入：

```bash
# === A1 SIGKILL retry (pitfall 14, 2026-06-18 I-002) ===
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  echo "[A1-retry] $(date -Iseconds) exit -9 (SIGKILL) detected, retrying once in 30s" >>"$run_log"
  sleep 30
  start=$SECONDS
  /bin/bash "$cmd_file" >>"$run_log" 2>&1
  rc=$?
  elapsed=$((SECONDS - start))
  echo "[A1-retry] $(date -Iseconds) retry rc=$rc duration=${elapsed}s" >>"$run_log"
fi
```

**关键不变量**确认:
- ✅ 重试只 1 次（不写 while 循环）
- ✅ 重试用 `>>` 追加到原 run_log
- ✅ 重试 sleep 30s
- ✅ 不依赖产物判定

## §3 执行清单

### 6 wrapper 修改完成

| # | 文件 | 大小 | 修改 |
|---|---|---|---|
| 1 | `scripts/cron/no_agent/4f870ad3...sh` (01:20) | 1584 | +13 行 A1 块 |
| 2 | `scripts/cron/no_agent/821e3498...sh` (05:20) | 1587 | +13 行 A1 块 |
| 3 | `scripts/cron/no_agent/715139d4...sh` (09:20) | 1584 | +13 行 A1 块 |
| 4 | `scripts/cron/no_agent/bed995a5...sh` (13:20) | 1587 | +13 行 A1 块 |
| 5 | `scripts/cron/no_agent/f0533c96...sh` (17:20) | 1585 | +13 行 A1 块 |
| 6 | `scripts/cron/no_agent/9a016110...sh` (21:20) | 1585 | +13 行 A1 块 |

**不动**: `wiki-route-22-20-final.sh` — 单独 wrapper 用途，形态不同，brief 明确只修 6 个
**不动**: `scripts/wiki_compile_router.py` — 本次 SIGKILL 修复正交

### 验证结果

#### 1. `bash -n` 语法检查（6 文件全过 ✅）
```
OK 4f870ad3...sh
OK 821e3498...sh
OK 715139d4...sh
OK bed995a5...sh
OK f0533c96...sh
OK 9a016110...sh
```

#### 2. dry-run 验证（silent exit 0 + fail path + A1 retry path ✅）
- **成功路径** (rc==0): stdout=0 字节, exit=0 ✅
- **失败路径** (rc==1): stdout=360 字节, status=failed, exit=1 ✅
- **A1 重试路径** (rc=137 → sleep 1 → retry): [A1-retry] 证据写入 run_log ✅
- 验证方法: 注入 `true`/`false`/`exit 137` 到 cmd_file，确保不触真实业务

#### 3. review_gate ✅
```
REVIEW_TIER=medium CODEX_REVIEW_AUTO_COMMIT=0 RAINEVO_CRYSTALLIZE=skip
Review: PASSED (opencode 审查, 无 blocking 问题)
REVIEW_GATE_EXIT=0
```

#### 4. commit
```
commit: dc4604c6
6 files changed, 78 insertions(+)
message: feat(cron): wiki-compile 6 wrapper A1 SIGKILL retry (I-002)
```

#### 5. 补跑验证
未执行 `hermes cron run`（当前 profile qinglong 下该 job 不可见，属跨 profile 资源）
已实机 `bash <wrapper>>` 验证各路径

#### 6. 09:20 cron 状态
- 09:20 cron 输出目录: 今日尚无文件（自然触发未到 / 已经跑过但产出在跑）
- 按 Brief 要求: **不调 9:20 cron 补跑**，让自然触发作第 3 次观察

## §4 收口段

### commit_hash
```
commit_hash=dc4604c6
```

### 验证状态
- `REVIEW_GATE=PASS`
- `I002_DONE`

### 下一步建议
1. **观察期 1 周**（2026-06-18 ~ 2026-06-24）：≥3 次 SIGKILL 0 误伤才标志批量修成功
2. **09:20 cron 第 3 次观察**：青龙开工时 09:20 输出目录尚无文件（未到时间），让 scheduler 自然触发
3. **13:20 / 17:20 / 21:20 / 01:20 / 05:20** 下一个周期自然观察
4. **大象定期巡检**：按 pitfall 19 每周≥3 次 SIGKILL 即升级朱雀出 B-perf 方案
5. **Z.AI 401 朱雀降级**：此 issue 不在此次 scope，等 Z.AI 恢复后大象发提醒刷 token

## §5 不变量确认（5 项全满足 ✅）

| 不变量 | 状态 | 证据 |
|---|---|---|
| 可验证 | ✅ | 每个修改有可执行命令验证（bash -n / dry-run） |
| 可回滚 | ✅ | 6 wrapper 1 次 commit `dc4604c6` → `git revert dc4604c6` |
| 低风险 | ✅ | A1 重试最多 1 次，不写 while 循环 |
| 不假设 100% 修复 | ✅ | 接受观察期 1 周验证；H1 launchd 杀进程组未覆盖 |
| 跨 profile 兼容 | ✅ | git add 只针对 6 wrapper |

## §6 陷阱边界确认

| 陷阱 | 状态 | 依据 |
|---|---|---|
| 不写 wrapper while 循环 | ✅ | A1 块 `if ... fi` 无 loop |
| 不依赖 finance/compiled 产物判定 | ✅ | 仅看 exit code |
| 不动 wiki_compile_router.py | ✅ | git diff 仅含 6 wrapper |
| 6 wrapper 1 个 commit | ✅ | `dc4604c6` |
| CODEX_REVIEW_PATHS 逐路径列 | ✅ | env 变量传递 |
| 禁止 git add -A | ✅ | 6 文件精确 add |
| 不动 ~/.hermes/profiles/ | ✅ | 无 profile 文件被改 |
| 不调 9:20 cron 补跑 | ✅ | 让自然触发 |

## §7 输出位置

- 方案 + 执行结果: `/Users/loyuruan/.hermes/incidents/2026-06-18-I002-qinglong-plan.md`
- 末行: `commit_hash=dc4604c6` `REVIEW_GATE=PASS` `I002_DONE`

---

`commit_hash=dc4604c6` `REVIEW_GATE=PASS` `I002_DONE`
