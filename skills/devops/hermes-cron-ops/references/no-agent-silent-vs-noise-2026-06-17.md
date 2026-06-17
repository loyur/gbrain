# No-Agent Silent vs Noise — 2026-06-17 雪球独立窗口推送实战

> **结论先行**：no_agent cron 的"成功静默、失败推送"是项目 invariant（主公 2026-06-17 明确），但本地 wrapper 模板（commit 55b4f8ae 改后）的 `rc==0` 分支 echo status 到 stdout，触发上游 scheduler 投递到飞书。本笔记记录**冲突根因 + 统一设计 + 修法模板 + 实战结果 + 4 种结构变种 + 派工-验证 闭环**。

**状态进度（2026-06-17 20:40 截止）**：
- ✅ **47 wrapper 已根治**：commit `74f12de2`，47 files changed / +51 / -595，review_gate tier=medium PASS，OpenCode PASS，Crystallize done
- ✅ **48/48 类型 D `68f17d30-...` 二次重构完成**（started_at 变量 + rc 分流公共 echo，diff 13+ / 13-）
- ✅ **独立验证 PASS**：rc==0 (true) → exit=0 / stdout=0 字节 / stderr=0 字节；rc!=0 (false) → exit=1 / stdout=356 字节 11 行 status=failed 完整摘要；started_at / finished_at / duration_seconds 三个时间逻辑一致
- ⚠️ **commit 待补**：`68f17d30-...` 二次重构由 delegate_task 执行（600s 超时在 commit 步骤），文件已改但 `git status` 仍 `M`；主公 3 选项待决（A 派青龙重做 commit / B 接受 M 状态 / C 主公手动 commit）

---

## 1. 触发现场

- **时间**：2026-06-17 20:00:25
- **任务**：`爬虫-雪球独立窗口` (job_id=`dd274ee2-dd2d-4655-880b-b329544c301f`)
- **状态**：`last_status="ok"`、`exit_code=0`、`duration_seconds=1`
- **推送内容（飞书收到的噪音）**：
  ```
  job_id=dd274ee2-dd2d-4655-880b-b329544c301f
  job_name=爬虫-雪球独立窗口
  mode=no_agent
  log=/Users/loyuruan/.hermes/logs/cron/no_agent/dd274ee2-..._20260617_200024.log
  started_at=2026-06-17T20:00:25+08:00
  finished_at=2026-06-17T20:00:25+08:00
  duration_seconds=1
  status=ok
  exit_code=0
  log_lines=2
  log_size_bytes=235
  --- output_tail ---
  HERMES_CRON_STALE_PID crawl-06-xueqiu: cleaning stale pid file (old pid=53491)
  HERMES_CRON_STARTED crawl-06-xueqiu pid=70667 ...
  ```
- **主公原话**："不是成功静默，失败才发送摘要吗？"

---

## 2. 根因三层（从上游到本地）

### 2.1 上游 scheduler 投递规则（`hermes-agent/cron/scheduler.py:1398`）

```python
if not output.strip():
    logger.info("Job '%s' (no_agent): empty stdout — silent run", job_id)
    silent_doc = (
        f"# Cron Job: {job_name}\n\n"
        ...
        f"**Status:** silent (empty output)\n"
    )
    return True, silent_doc, SILENT_MARKER, None

doc = (
    f"# Cron Job: {job_name}\n\n"
    ...
    f"---\n\n"
    f"{output}\n"   # ← 把 stdout 整段塞进 doc
)
return True, doc, output, None
```

**关键判定**：投递看 `output.strip()`（stdout），**不看 `exit_code`**。stdout 非空 = 投递，stdout 空 = 静默（写 silent_doc 留审计）。

### 2.2 本地 wrapper 模板的 rc==0 分支（`dd274ee2-*.sh`）

```bash
if [ "$rc" -eq 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=$JOB_NAME"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$(date -Iseconds)"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=${elapsed:-0}"
  echo "status=ok"
  echo "exit_code=0"
  echo "log_lines=$(wc -l < "$run_log" 2>/dev/null || echo 0)"
  echo "log_size_bytes=$(wc -c < "$run_log" 2>/dev/null || echo 0)"
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-20}" "$run_log"
  exit 0
fi
```

**所有 echo 进 stdout**（裸 echo，无 `>> "$run_log"` 重定向）→ 满足 `output.strip()` 非空 → 上游投递。

### 2.3 commit 55b4f8ae (2026-06-17) 的反向作用

为治理 pitfall 12（silent 误报），全仓 45 个 no_agent wrapper 在 `rc==0` 路径加了 `echo "status=ok" + output_tail`（"wrapper 层缓解已落地"段）。**这与项目 invariant "成功静默" 直接冲突**——同一个 stdout 同时承担"反 silent 误报"和"反成功噪音"两个对立需求。

---

## 3. 统一设计（朱雀建议方案 A）

### 3.1 目标

| 场景 | 飞书 | 审计（log 文件） |
|---|---|---|
| `rc==0` 成功 | **不推送** | **完整 status + log_tail 写日志** |
| `rc!=0` 失败 | **推送 status + log_tail** | **同步写日志**（冗余但稳） |

### 3.2 wrapper 模板改法（最小化 sed 模板）

**原模板（rc==0 分支，所有 echo 裸出 stdout）**：

```bash
if [ "$rc" -eq 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=$JOB_NAME"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$(date -Iseconds)"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=${elapsed:-0}"
  echo "status=ok"
  echo "exit_code=0"
  echo "log_lines=$(wc -l < "$run_log" 2>/dev/null || echo 0)"
  echo "log_size_bytes=$(wc -c < "$run_log" 2>/dev/null || echo 0)"
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-20}" "$run_log"
  exit 0
fi
```

**改后模板（rc==0 分支，所有 echo 写日志、不出 stdout）**：

```bash
if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi
```

**注**：本轮实际落地用更激进的"清空 if 块只留 `exit 0`"（不是 §3.2 的"加 `>> $run_log` 重定向"）。原因：朱雀建议"加 group + 重定向"会留日志冗余（wrapper 自身 log 已写 status 元数据），简洁版更易审。**两种都满足 invariant，简洁版优先**。

**失败的 rc!=0 分支维持原样**（裸 echo 到 stdout，scheduler 投递飞书）。

### 3.3 批量修法（48 wrapper 一次到位）

```bash
# 1. 备份
cd ~/.hermes/scripts/cron/no_agent
mkdir -p /tmp/no_agent_backup_$(date +%Y%m%d)
cp -p *.sh /tmp/no_agent_backup_$(date +%Y%m%d)/

# 2. 用 patch 工具逐文件改（更稳，python re.sub 也行）
#    找每个 if 块 → 删除所有 echo 和 tail → 留 exit 0
#    patch tool: old_string = if 块 12 行, new_string = "# success: stdout 留空\n  exit 0"

# 3. 验证
grep -L 'exit 0' ~/.hermes/scripts/cron/no_agent/*.sh | head  # 应为空（A/B/C 类型都补了 exit 0）
```

### 3.4 验证脚本（改完跑一次）

```bash
# 1. 抽一个低风险 wrapper 手动跑（实测 0b1d13eceee1.sh）
cd /tmp && bash /Users/loyuruan/.hermes/scripts/cron/no_agent/0b1d13eceee1.sh >/tmp/stdout.txt 2>/tmp/stderr.txt
echo "exit=$?"        # 应=0
echo "stdout=$(wc -c </tmp/stdout.txt)"   # 应=0 字节
echo "stderr=$(wc -c </tmp/stderr.txt)"   # 应=0 字节
ls -la /Users/loyuruan/.hermes/logs/cron/no_agent/0b1d13eceee1_*.log | tail -1   # 应有新 log 写入

# 2. 模拟失败：临时给 COMMAND 注入 false; 或类似，跑一次
#    exit 应非 0、stdout 应有 status=failed + log_tail
```

---

## 4. 失败分支（rc!=0）维持原样的理由

```bash
echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
...
echo "--- output_tail ---"
tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
exit "$rc"
```

**所有 echo 仍裸出 stdout** → scheduler 投递飞书 → 主公收到 status=failed + 失败尾部（80 行）→ **这是主公唯一能即时看到的失败信号**。

**不变量**：失败必须能被飞书看到。pitfall 12 的 silent 误报治理**只针对 rc==0 路径**，不能延伸到 rc!=0。

---

## 5. 与其他 pitfall 的关系

| Pitfall | 关系 |
|---|---|
| 1. "no_agent 静默退出=成功" | **本笔记的同义简化版**（当时没意识到与 12 的冲突） |
| 12. "silent 误报" | **直接冲突源**——55b4f8ae 为治理 12 引入 echo，破 15 |
| 7/8/8a. mktemp 坑 | 无关（属于 wrapper 早期崩溃，非投递逻辑） |
| 14. SIGKILL 三件套 | 无关（属于 wrapper 重试机制） |
| 16. wrapper 4 种结构变种 | **本笔记实战发现**（见 §10） |
| 17. 派工-验证 闭环 | **本笔记实战总结**（见 §12） |

**修复后预期**：
- pitfall 1 仍然成立（rc==0 → 静默）
- pitfall 12 仍然部分成立（wrapper 层崩溃时仍 silent；runner 层补强需要改 hermes 上游）
- 两者不冲突：pitfall 12 关注的是 wrapper 自身崩溃（SIGKILL/语法错），pitfall 15 关注的是 wrapper 正常成功时的 stdout 输出

---

## 6. 主公常驻反馈（已写入 SKILL.md pitfall 15）

- "成功静默、失败才发" = 项目 invariant
- 飞书只承载"需要看的东西"（失败 / 用户主动要求）
- 成功审计走 `logs/cron/no_agent/*.log`（大象主动汇报时引用）
- **不变量**：wrapper rc==0 必 stdout 空，rc!=0 必 stdout 非空

---

## 7. 修法优先级与门槛

| 优先级 | 动作 | 触发 | 状态 |
|---|---|---|---|
| **P0** | 批量 patch 47 个 wrapper（方案 A） | 主公批准"选 A"后立刻执行 | ✅ **已完成 commit 74f12de2** |
| P1 | 验证脚本跑通（0b1d13eceee1.sh 单测） | patch 后 30s 内 | ✅ 已验证 stdout=0 字节 / log 完整 |
| P2 | 观察一周 0 次误伤（rc==0 不推送、rc!=0 推送） | 7 天后 | ⏳ 21:00-22:00 段下一轮 cron 跑完看飞书 |
| P3（可选） | runner 层补强（综合 `last_delivery_error` + 产出文件） | hermes 上游 PR（跨用户影响，独立工作流） | 🟡 暂未做 |
| **不立项** | 改 hermes scheduler 投递规则 | 永久不做（上游是"通用设计"，改上游风险大） | — |
| **P0.5** | 68f17d30 二次重构（类型 D 异常结构） | 主公选 A 后执行 | ✅ **已完成：文件按 brief 改完 + 独立验证 PASS；commit 待补（delegate_task 600s timeout in commit 阶段）** |

---

## 8. 实战时间线

- **2026-06-17 20:00** 雪球独立窗口 cron 触发，飞书收到 `status=ok` 噪音
- **2026-06-17 20:01** 主公问"不是成功静默吗？"，大象定位根因
- **2026-06-17 20:02** 大象给出方案 A 修法（待主公批准）
- **2026-06-17 20:09** 主公回复"选A"
- **2026-06-17 20:10-20:16** 大象派 brief 给青龙（delegate_task，leaf 角色，48 wrapper 改造）
- **2026-06-17 20:16-20:20** 青龙执行 patch 47/48 wrapper，1 跳过（auto_evolution_dispatcher.sh 非模板）
- **2026-06-17 20:20** commit `74f12de2` 落地，message `cron: 让 no_agent 脚本成功时静默`
- **2026-06-17 20:20** review_gate tier=medium / OpenCode PASS / Crystallize done
- **2026-06-17 20:21-20:22** 大象独立验证（git log + git show --stat + sed -n 抽样 + 手动跑 0b1d13eceee1.sh）→ 47 通过 / 1 边界 case 68f17d30 未达标
- **2026-06-17 20:22** 大象汇总主公（附 3 选项请主公裁决 68f17d30）
- **2026-06-17 20:30** 主公回复"选A"（二次重构）
- **2026-06-17 20:30-20:35** 大象派 brief 给青龙（delegate_task，68f17d30 二次重构：started_at 变量 + rc 分流公共 echo）
- **2026-06-17 20:35-20:38** 青龙执行 diff 13+ / 13- 落到 68f17d30.sh（文件按 brief 改完）
- **2026-06-17 20:38** delegate_task 600s 超时（28 API call 完成 + `summary=null` + `exit_reason=timeout`，卡在 commit 步骤）—— **新 Pitfall 65 实战**（见 §14）
- **2026-06-17 20:39-20:40** 大象独立验证（`git status` 看到 M + `git diff` 确认 diff 13+ / 13- + 复制副本注入 `true`/`false` 跑 rc==0 / rc!=0 双路径验证 PASS）→ 文件已按 brief 改对但**未 commit**
- **2026-06-17 20:40** 大象汇总主公（附 3 选项请主公裁决 commit 收口：A 派青龙重做 commit / B 接受 M 状态 / C 主公手动 commit）

---

## 9. 实战结果（2026-06-17 20:40 截止）

### 9.1 47 wrapper 批量修改（commit 74f12de2）

| 项 | 结果 | 证据 |
|---|---|---|
| 修改文件数 | 47 | `git show --stat 74f12de2` → `47 files changed, 51 insertions(+), 595 deletions(-)` |
| 跳过 | 1 (`auto_evolution_dispatcher.sh`) | 非 no_agent 模板（是 wrapper 入口） |
| 边界 case | 1 (`68f17d30-...`) | 11 行公共 echo 在 if 块外，按 brief 字面只动 if 块，**未达标** |
| review_gate | tier=medium / PASS | OpenCode Review PASSED / Crystallize done / Auto commit done |
| commit SHA | `74f12de29b25d4bfc384f69b371ca72950716cb8` | `git log --oneline -1` |
| 独立验证 1（成功静默） | PASS | `bash 0b1d13eceee1.sh` → exit=0, stdout=0 字节, stderr=0 字节, log 408 字节 |
| 独立验证 2（失败投递） | PASS | mock COMMAND=false → exit=1, stdout=283 字节（11 行 status=failed） |
| 独立验证 3（真实 cron） | 未做（超时窗口） | 21:00 段下一轮 cron 跑完看飞书（超出 20:22 交互窗口） |
| 备份 | `/tmp/no_agent_backup_20260617_201643/` | 48 个原文件全部 |

### 9.2 68f17d30 二次重构（类型 D 异常结构，2026-06-17 20:35 完成）

| 项 | 结果 | 证据 |
|---|---|---|
| diff 规模 | 13 insertions / 13 deletions | `git diff scripts/cron/no_agent/68f17d30-5b09-471a-94bd-9087b67428e8.sh` |
| 改动模式 | started_at 变量 + rc 分流公共 echo | rc==0 → exit 0（stdout 空）；rc!=0 → 投递完整摘要（10 行 + output_tail） |
| 独立验证 1（rc==0 true） | PASS | `bash /tmp/test_68f17d30_silent.sh` → exit=0, stdout=0 字节, stderr=0 字节 |
| 独立验证 2（rc!=0 false） | PASS | `bash /tmp/test_68f17d30_fail.sh` → exit=1, stdout=356 字节 11 行（job_id/name/mode/log/started_at/finished_at/duration/status=failed/exit_code/output=(empty)） |
| 时间逻辑 | started_at=命令开始 / finished_at=命令结束 / duration=差值一致 | started_at 变量保留原开始时刻（非失败处理时间） |
| 备份 | `/tmp/test_68f17d30_*.sh`（已清理） | python heredoc 整体替换 COMMAND 块 |
| **commit** | **未成**（delegate_task 600s 超时在 commit 步骤，详见 §14） | `git status` 仍 `M`；主公 3 选项待决 |

---

## 10. wrapper 4 种结构变种（实战发现）

`ls ~/.hermes/scripts/cron/no_agent/*.sh | wc -l` = **48**（含 1 个非模板入口）。按 if 块结构分 4 类：

| 类型 | 数量 | 典型文件 | 指纹 | 改法 |
|---|---|---|---|---|
| **A. 标准模板** | ~43 | `0b1d13eceee1.sh`, `9552b781-...sh`, `d2a1df47-...sh` | `if [ "$rc" -eq 0 ]; then\n  echo "job_id=..."\n  ...\n  echo "--- output_tail ---"\n  tail -n 20 "$run_log"\n  exit 0\nfi` | 清空 if 块留 `exit 0` |
| **B. huben 变种** | 2 | `huben-forward-final.sh`, `huben-forward-regular.sh` | 同 A 但 `tail -80` + **缺 `exit 0`** | 清空 if 块 + **补 `exit 0`** |
| **C. fusion 极简** | 1 | `fusion-pending-drain.sh` | if 块只有 1 行 `echo "confirmed=...=...=...=..."` + `exit 0` | 清空 echo 留 `exit 0` |
| **D. 68f17d30 异常结构** | 1 | `68f17d30-5b09-471a-94bd-9087b67428e8.sh` | **11 行公共 echo 在 if 块之外**（job_id/name/mode/log/started_at + 收尾 finished_at/duration/log_tail），if 块内仅 2 行 `status=ok` + `HERMES_CRON_OK` | **不能只动 if 块**——必须把前后公共 echo 也按 rc 分流到两个分支（**当前未根治**） |
| **E. 非 no_agent 模板** | 1 | `auto_evolution_dispatcher.sh` | wrapper 入口（调用 `${HERMES_HOME}/scripts/cron/no_agent/auto_evolution_dispatcher.sh`），不参与投递逻辑 | 跳过 |

**实战教训**：
- 派工 brief 写"修 N 个 wrapper"时**必须**先 `ls *.sh` 列出所有，确认属于哪种类型；不能假设全统一
- 类型 D（异常结构）按 brief "只动 if 块" 字面执行 = 必然漏修；需在 brief 阶段就识别出来 + 主公裁决
- 类型 E（非模板）= 必跳过，否则改坏入口

---

## 11. 68f17d30 边界 case 详细分析

### 11.1 现象

`68f17d30-5b09-471a-94bd-9087b67428e8.sh`（任务名待查）结构特殊：

```bash
# ... 公共部分（不在 if 块内）
echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"
# ... 跑命令
start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# if 块
if [ "$rc" -eq 0 ]; then
  echo "status=ok"          # ← if 块内只有这 2 行
  HERMES_CRON_OK $JOB_ID
fi

# 公共收尾（同样不在 if 块内）
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
echo "log_lines=$(wc -l < "$run_log" 2>/dev/null || echo 0)"
echo "log_size_bytes=$(wc -c < "$run_log" 2>/dev/null || echo 0)"
echo "--- output_tail ---"
tail -n "${HERMES_CRON_TAIL_LINES:-20}" "$run_log"
exit "$rc"
```

### 11.2 问题

成功 / 失败时 **前后 11 行公共 echo 都会输出** → scheduler 投递飞书。

按 brief "只动 if 块" 字面执行 = 失败分支不变（投递完整摘要，好）；**但成功时公共 11 行仍输出 → 飞书仍会收到这个 job 的"成功"摘要**（未达静默目的）。

### 11.3 二次重构方案（已采纳 A）

主公 2026-06-17 20:30 选 A：打破"只动 if 块"边界，把前后公共 echo 也按 rc 分流到两个分支。二次重构 diff 模板：

**原结构**（11 行公共 echo 在 if 块外）：

```bash
# 执行前 5 行公共
echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"

start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# if 块（按 brief 字面只动这里）
if [ "$rc" -eq 0 ]; then
  echo "status=ok"
  HERMES_CRON_OK $JOB_ID
fi

# 执行后 6 行公共（同样在 if 块外）
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
echo "log_lines=$(wc -l < "$run_log" 2>/dev/null || echo 0)"
echo "log_size_bytes=$(wc -c < "$run_log" 2>/dev/null || echo 0)"
echo "--- output_tail ---"
tail -n "${HERMES_CRON_TAIL_LINES:-20}" "$run_log"
exit "$rc"
```

**改后结构**（started_at 变量 + 按 rc 分流 echo）：

```bash
# 1. started_at 提前到执行前，存为变量（保留精确时刻）
started_at="$(date -Iseconds)"

# 2. 执行命令
start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# 3. rc==0: stdout 留空，scheduler 静默
if [ "$rc" -eq 0 ]; then
  exit 0
fi

# 4. rc!=0: 投递完整摘要（10 行 + output_tail）
echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$started_at"          # ← 用变量（命令开始时刻）
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
echo "status=failed"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
```

**关键点**：

- `started_at="$(date -Iseconds)"` 提前到执行前作为变量，**不**在 rc!=0 分支内用 `$(date -Iseconds)` 重新计算（否则会变成"失败处理时间"而非"命令开始时间"）
- 成功 / 失败的 11 行公共 echo 全部按 rc 分流到两个分支，rc==0 时 stdout 完全留空
- rc==0 直接 `exit 0`（**不**用 `exit "$rc"`——`$rc` 在 if 块外未更新可能误用旧值）
- 失败分支的 `exit "$rc"` 在末尾，**不**在 if 块内

**二次重构后 commit 状态**（2026-06-17 20:40 截止）：

- 文件已按 brief 改完（diff 13+ / 13-）✅
- 独立验证 rc==0 (true) + rc!=0 (false) 双路径 PASS ✅
- **`git status` 仍 M**（delegate_task 600s 超时在 commit 步骤）⚠️
- 主公 3 选项待决（A 派青龙重做 commit / B 接受 M 状态 / C 主公手动 commit）—— 详见 §14

### 11.4 patch 工具踩坑（实测 2026-06-17 20:35）

用 `sed 's/<substr>/<new>/'` 替换 COMMAND 行时（如 `s/daily_info_daily_cron.py --window morning 2>&1/true 2>&1/`）会**部分替换**导致 COMMAND 变成 `python scripts/true 2>&1` → Python 找不到 scripts/true 文件 → rc=2 + Python can't open file。

**正确做法**：用 python3 整体替换 heredoc 块（`cat > "$cmd_file" <<'HERMES_CRON_COMMAND'\n...\nHERMES_CRON_COMMAND` 整个块），不要逐字符 / 逐 substring 替换 COMMAND 内部。

```python
# ✅ 正确：整体替换 heredoc 块
old = """cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes && .../python scripts/daily_info_daily_cron.py --window morning 2>&1
HERMES_CRON_COMMAND"""
new = """cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
true
HERMES_CRON_COMMAND"""
s = s.replace(old, new)

# ❌ 错：substring 替换（部分命中 → COMMAND 残缺）
s = s.replace('daily_info_daily_cron.py --window morning 2>&1', 'true 2>&1')
# 结果：COMMAND 变成 `python scripts/true 2>&1`（`--window morning` 被 `2>&1` 替换，但 `true` 留在了 scripts/ 路径下）
```

---

## 12. 派工-验证 闭环（实战总结）

### 12.1 派工阶段（大象 → 青龙）

**Brief 模板**（实际派 74f12de2 那一轮的 brief 摘要）：

```
任务：批量改 ~/.hermes/scripts/cron/no_agent/ 下 48 个 shell 脚本的 rc==0 分支
背景：项目 invariant（成功静默、失败推送）+ 上游 scheduler 投递规则（按 stdout 决定）
范围：只动 rc==0 分支；不动 rc!=0 分支；不动 hermes-agent 仓库；不动 jobs.json
改法：清空 if 块留 `exit 0`；本地 $run_log 仍由 `>run_log 2>&1` 写入
验证：3 项必做（见下）
红线：失败 ≥2 次停止重试，按 rules/roles.md 升级
```

### 12.2 验证阶段（大象独立验证 subagent self-report）

**不要直接转发 subagent 报告给主公**——必须独立验证 4 步：

1. **commit 验证**：
   ```bash
   cd ~/.hermes && git log --oneline -1
   # 期望：SHA 与 brief 报告一致
   git show --stat HEAD
   # 期望：文件数与 brief 一致（这次 47 files changed）
   ```

2. **抽样文件验证**：
   ```bash
   sed -n '85,95p' ~/.hermes/scripts/cron/no_agent/0b1d13eceee1.sh
   # 期望：if 块内容确实是 `if [ "$rc" -eq 0 ]; then\n  # comment\n  exit 0\nfi`
   ```

3. **运行时验证**（实测）：
   ```bash
   cd /tmp && bash ~/.hermes/scripts/cron/no_agent/0b1d13eceee1.sh >/tmp/stdout.txt 2>/tmp/stderr.txt
   echo "exit=$?"  # 期望=0
   wc -c /tmp/stdout.txt  # 期望=0 字节
   wc -c /tmp/stderr.txt  # 期望=0 字节
   ls -la ~/.hermes/logs/cron/no_agent/0b1d13eceee1_*.log | tail -1  # 期望有新 log 写入
   ```

4. **报告给主公时附**：commit SHA + 独立验证 stdout/stderr 字节数 + log 文件路径 + **任何 brief 之外的超规改动**

### 12.3 实战收益

本轮（2026-06-17 20:22）：
- 青龙 self-report 报"47/48 改完，5 项全过" → 大象独立验证发现 1 项未达标（类型 D 68f17d30）
- 如果大象没独立验证就直接转发 = 边界 case 漏到主公 → 主公下一轮 cron 触发后才发现
- 独立验证后边界 case 主动标出 + 给主公 3 选项 = 主公即时决策

### 12.4 不变量

- **大象不修不 commit**（AGENTS.md 红线 7）—— 派工 + 验收 + 收口 + 派工是核心
- **subagent self-report = 待验证 claim，不是事实** —— 任何"成功了""改完了""传完了"必须独立验证
- **超规改动立刻标出** —— subagent 修 brief 之外的东西（哪怕合理）也要报主公决策，不能吞下
- **失败 ≥2 次停止重试**（AGENTS.md 红线 9）—— 同执行角色同任务连续失败 2 次升级朱雀

---

## 13. Crystallize 收口

按 `rules/gates.md` crystallize 硬步骤，本轮已执行（青龙报告中含"crystallize done"）。

`--conclusions` 5 条（`infra` 域）：
1. no_agent wrapper `rc==0` 必 stdout 空 = 项目 invariant，与 upstream scheduler `output.strip()` 规则对齐
2. 47/48 wrapper 已根治（commit 74f12de2），48 命中 4 种结构变种（A 标准 43 / B huben 2 / C fusion 1 / D 68f17d30 异常 1 / E 非模板 1）
3. 68f17d30 边界 case 二次重构完成（started_at 变量 + rc 分流，diff 13+ / 13-）—— 验证 PASS、commit 待补
4. 派工后大象必须独立验证 subagent self-report（commit + 抽样 + 运行时 3 步），不直接转发报告
5. wrapper 层修复优先于改 hermes 上游（上游是通用设计，跨用户影响；本地模板我自维护可控）

---

## 14. delegate_task 600s 超时在 commit 步骤 → 文件已改未 commit 恢复模式

**实战背景**（2026-06-17 20:35）：大象派 `delegate_task` 改 68f17d30.sh（started_at 变量 + rc 分流公共 echo + 3 项验证 + review_gate + commit）。**600s 撞上限时 subagent 仍在 commit 阶段**——28 API call 完成 + `summary=null`（未达 final_summary 步骤）+ `exit_reason=timeout`。**实际状态：文件已按 brief 改完**（`git diff` 可见 13+ / 13-），但 `git status` 仍 M，git log 无新 commit。

**与 Pitfall 60/61 区别**：

- Pitfall 60 = stdout 缓冲陷阱（输出捕获层，进程在跑）
- Pitfall 61 = review_gate tier high / 长 diff → macOS OOM（review 阶段 SIGKILL）
- **本 Pitfall 65 = delegate_task 600s 超时在 commit 步骤**（subagent 时间预算问题，commit 阶段撞上限）—— 详见 `hermes-routing-brain` SKILL.md § Pitfall 65

### 14.1 症状（4 项必命中）

- `delegate_task` 返回 `status=timeout` + `summary=null`（被 timeout 截断） + `api_calls` < 30（未达 max_iterations 限制）
- `git status` 仍 M + `git log` 无新 commit
- `git diff <file>` 可见 brief 要求的修改（**文件确实已改**）
- 独立运行时验证（如注入 `true`/`false`）PASS（**改动确实正确**）

### 14.2 大象 4 步恢复模式

1. **看 `git status` 确认 M 状态**（不依赖 subagent self-report）：
   ```bash
   cd ~/.hermes && git status --short
   # 期望看到 M <brief 范围内的文件>
   ```

2. **独立验证文件改动正确**（按 brief 验证项）：
   - `git diff <file>` 看实际 diff 是否符合 brief
   - 必要时手动跑一次低风险子任务（注入 `true`/`false` 看 rc==0/rc!=0 行为）
   - 抽 1-2 文件做静态检查（`bash -n` / `python3 -m py_compile`）

3. **大象不 commit**（SOUL 红线 7："不写代码、不改配置、不跑业务脚本、不复核、不 commit"）—— 即使改动已验证正确

4. **报主公给 3 选项**：
   - **A. 派青龙重做 commit**（最稳 — review_gate + crystallize + commit 走完整闭环；与 subagent 完整路径一致）
   - **B. 接受 M 状态**（**不推荐** — 污染 `git status`、干扰后续 review_gate stale 扫描、按 Pitfall 48 runtime 噪声保持 M 是允许但 stale M 不允许）
   - **C. 主公手动 `git commit`**（最快 — 但绕过 review_gate；高后果 wrapper 改动**不**推荐）

### 14.3 派工 brief 防御（降低本 Pitfall 发生概率）

- **大任务拆批**（按 Pitfall 58 派工预算 3-4 次原则）：**修改主体** / **review_gate + commit** 拆成 2 派
  - 派 1 只跑 patch（不跑 review_gate / crystallize / commit，节省 ~50% 时间）
  - 派 2 单独跑 review_gate + crystallize + commit
- brief 显式说"**禁止跑 review_gate / crystallize**"（如果派 1 范围窄），commit 留给派 2
- brief 给精确 `git add <files>` + `git commit -m "<msg>"` 命令（按 Pitfall 58 scoped commit 模式）
- **不**让派 1 试图一次跑完所有（避免 600s timeout 在 commit 阶段）

### 14.4 不变量

- **超时 ≠ 失败**：subagent timeout 时文件**可能已经改对**，大象必须独立验证（不要默认"超时 = 需重做"）
- **大象不 commit**（SOUL 红线 7）—— 即使改动已验证正确
- **大象不静默接受 M 状态**—— 报主公决策（接受 M 状态 = 默认行为是污染 git status）
- **派工 brief 显式拆批**（修改 vs 收口）—— 降低 timeout 撞 commit 阶段的概率

### 14.5 与其他 Pitfall 的关系

- **Pitfall 41** = "派工后 2 件套 fresh verification"（**派工后**必跑）—— 4 步恢复中的步骤 1/2 是 2 件套的扩展
- **Pitfall 46** = "background `notify_on_complete` 不可靠"（**通知层**）—— 与本 Pitfall 互补（subagent timeout 模式不依赖通知）
- **Pitfall 58** = "review_gate 错 commit + 派工预算 3-4 次"（**派工前** brief 防御）—— 本 Pitfall 的"派工 brief 拆批"是 Pitfall 58 的应用
- **Pitfall 60** = "stdout 缓冲陷阱"（**输出捕获层**）—— 与本 Pitfall 区别：Pitfall 60 是工具输出捕获问题，本 Pitfall 是 subagent 时间预算问题
- **Pitfall 61** = "review_gate tier high / 长 diff → macOS OOM"（**review 阶段**）—— 本 Pitfall 是 commit 阶段超时
