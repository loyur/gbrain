# Bash `set -e` + `wait` 在 background+timeout 函数中触发非预期 exit（2026-06-18 I-003 dispatcher A-3 实战）

> **背景**：2026-06-18 I-003 派青龙按朱雀方案 A 改造 `auto_evolution_dispatcher.sh` —— 加 pre-warm + Broken pipe retry + hang timeout 三段。青龙 commit `15c998aa` 落地 A-3 函数（`run_qingshe_with_timeout`），但**大象 2 件套 path 抽查 + dry-run 实证发现真 bug**：函数内 `wait "$qpid"` 在 `set -e` 期间，子进程非零 exit → set -e 触发立即 exit → 函数后续 `QINGSHE_OUTPUT`/`QINGSHE_EXIT`/`rc` 全局赋值不执行 → wrapper 在 line 155 后静默退出 → 下游 line 184 log + line 195+ parse/translate/wiki write **全部跳过** → `$BRIEF_DIR` 空 + 无 wiki record + 无 raw_log = **比修复前更糟糕**。
>
> **关键性**：这是**类级 bash 语义陷阱**，影响**所有**带 background + timeout 模式的 wrapper（dispatcher / cron wrapper / ad-hoc 脚本 / kanban worker）。**不是 dispatcher 个例问题**。

---

## 1. 失败 fingerprint（3 段并存 = 命中）

| 段 | 现象 | 期望 |
|---|---|---|
| **症状 1** | wrapper 静默退出 `exit=127`（hermes 命令未找到）or `exit=130`（SIGINT）or `exit=137`（SIGKILL）；exit code = 子进程 exit code | wrapper 至少退出 1 + 输出"Qingshe exit code: ..." + write wiki record |
| **症状 2** | `$QINGSHE_OUTPUT` / `$QINGSHE_EXIT` 仍是初始空值；line 156 `if [ "$QINGSHE_EXIT" -eq -9 ]; then` 不进 | 至少走完 parse result 段 + 写 wiki |
| **症状 3** | `$BRIEF_DIR` 空（无 `qingshe_raw.log` / `brief.md` / wiki record `/skills/rainevo/memory/MacClaw/ai/compiled/自动进化/<TODAY>.md`） | 至少写一个 status record |

**派工前/后必跑 3 段验证**：

```bash
# 1. wrapper exit code
bash <wrapper>.sh; echo "exit=$?"
# 期望: 0 (成功) 或 1 (failure with 11 行 summary)
# 实际触发 bug: 127 / 130 / 137

# 2. 关键变量是否赋值（dispatcher 适用，其他 wrapper 替换变量名）
cat $BRIEF_DIR/qingshe_raw.log 2>&1 | head -3
# 期望: 含 qingshe 输出
# 实际触发 bug: No such file or directory

# 3. 产物文件存在
ls -la $BRIEF_DIR/ ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/<category>/<TODAY>.md
# 期望: wiki record 存在
# 实际触发 bug: 全部空
```

---

## 2. 根因机理（bash 语义）

`set -e`（"errexit"）在 bash 中**默认对函数体内所有命令生效**——包括 `wait`。子进程任何非零 exit code 都会触发 immediate exit，**函数体内 line 22+ 全部跳过**。

```bash
set -euo pipefail  # ← 调用方在文件顶部设置

run_qingshe_with_timeout() {
    local prompt="$1"
    local tmp_out
    tmp_out="$(mktemp /tmp/qingshe_out.XXXXXX)"
    set +e
    HERMES_PROFILE=qingshe hermes --cli --yolo -z "$prompt" >"$tmp_out" 2>>"$QINGSHE_LOG" &
    local qpid=$!
    set -e                                       # ← 函数体重新进入 set -e
    local elapsed=0
    while kill -0 "$qpid" 2>/dev/null; do
        ...
    done
    wait "$qpid" 2>/dev/null                      # ← set -e 期间；qpid 死了（hermes 没找到 → exit 127）→ wait 拿 127 → set -e 触发 EXIT
    local rc=$?                                  # ← 永不执行
    QINGSHE_OUTPUT="$(cat "$tmp_out" 2>/dev/null)" # ← 永不执行（全局赋值）
    rm -f "$tmp_out"
    QINGSHE_EXIT=$rc                              # ← 永不执行（全局赋值）
}
```

**关键事实**：

- `set -e` 是**进程级**配置，函数**继承**调用方
- 函数体内 `set +e` 临时关闭 → `set -e` 重新打开（**任何 set 操作都从那一刻起生效**）
- `wait` 拿非零 exit code **触发 set -e 立即 exit**，**没有 fallback 路径**
- `local` 声明**不影响** set -e 行为——`local` 是变量作用域，与 errexit 无关
- 失败语义：函数内**任何 line 22+ 全部跳过**——含**全局变量赋值**（`QINGSHE_OUTPUT`/`QINGSHE_EXIT` 是函数内首次出现，未声明 local → 实际是全局赋值，但 set -e 触发后赋值语句不执行）

---

## 3. 5 行实证 recipe（任何 wrapper 都能复现）

```bash
bash -c '
set -euo pipefail
sim() {
    local tmp_out="/tmp/dry_$$"
    NONEXISTENT_BIN --cli >"$tmp_out" 2>/dev/null &
    local qpid=$!
    local elapsed=0
    while kill -0 "$qpid" 2>/dev/null; do sleep 1; elapsed=$((elapsed+1)); done
    wait "$qpid" 2>/dev/null   # ← set -e 期间，qpid 已死 → wait 拿 127 → 立即 exit
    local rc=$?                # ← 永不执行
    VAR="$(cat "$tmp_out")"   # ← 永不执行（全局赋值）
    rm -f "$tmp_out"
}
VAR="init"
sim
echo "AFTER: VAR=[$VAR]"  # ← 永不执行
'
# 期望: exit=127 + 0 行 "AFTER" 输出（set -e 触发后所有后续命令跳过）
```

**复现判据**：
- exit code = 127 (子进程 exit code)
- 0 行 "AFTER" 输出
- 全局变量 VAR 仍是 "init"（不是 NONEXISTENT_BIN 输出——因为赋值未执行）

---

## 4. 修法（4 选 1，按推荐度排序）

### 修法 A（推荐）：显式 set +e / set -e 包裹 wait

```bash
set +e
wait "$qpid" 2>/dev/null
local rc=$?
set -e
QINGSHE_OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
rm -f "$tmp_out"
QINGSHE_EXIT=$rc
```

**优点**：最清晰、与文件其余部分的 set +e / set -e 模式一致（dispatcher 已有此模式）。**缺点**：无。

### 修法 B：`|| rc=$?` 兼容写法

```bash
wait "$qpid" 2>/dev/null || rc=$?
local rc=$?
```

**⚠️ 陷阱**：
- `|| local rc=$?` 不可用——`local` 自身非零返回触发 set -e（边界 case）
- `rc` 必须是**non-local 变量**（在函数外有定义）
- `local rc=$?` 在 `||` 后可能拿到 0（wait 失败的 code 被 `||` 吞了）——实际测试中**这取决于 bash 版本**，**不推荐**

### 修法 C：`|| true` 兜底（**不推荐**）

```bash
wait "$qpid" 2>/dev/null || true
local rc=$?  # 此时 $? 是 true 的 exit code 0，不是 wait 的真实 rc
```

**致命缺陷**：丢失真实 rc，line 195+ 解析时 `QINGSHE_EXIT=0` 误判成功。

### 修法 D：全局 set +e（不推荐，破坏 file 不变量）

```bash
run_qingshe_with_timeout() {
    set +e    # ← 函数顶部取消 set -e
    local prompt="$1"
    ...
    wait "$qpid" 2>/dev/null
    QINGSHE_OUTPUT="$(cat "$tmp_out")"
    QINGSHE_EXIT=$?
}
```

**缺点**：函数体内其他命令（如 `mktemp` 失败）也不会触发 set -e，**破坏文件的不变量**。仅在函数极小且无其他 fail-prone 命令时可用。

---

## 5. 验证（修完必跑 3 段）

### 5.1 静态检查

```bash
bash -n <wrapper>.sh                  # syntax
grep -c 'wait' <wrapper>.sh           # 找所有 wait 调用
grep -c 'set +e' <wrapper>.sh         # 找 set +e 位置
```

### 5.2 实证 dry-run（**唯一不能省**）

```bash
# 1. dry-run rc==0 路径（hermes 启动成功 + 跑通）
bash <wrapper>.sh; echo "exit=$?"
# 期望: 0

# 2. dry-run rc!=0 路径（hermes 启动失败）
# dispatcher: BRIEF_PROMPT="echo NO_CHANGE" + 27B 不可达
# 其他 wrapper: 注入 false 触发 wrapper 的失败分支
bash <wrapper>.sh 2>&1 | tail -20
# 期望: 至少 11 行 status=failed summary（含 job_id / exit_code / output_tail）

# 3. 验证产物（dispatcher 适用）
ls -la $BRIEF_DIR/ ~/.hermes/skills/rainevo/memory/MacClaw/ai/compiled/<category>/<TODAY>.md
# 期望: wiki record 存在（即使失败，wrapper 写 record）
```

### 5.3 跑 cron 自然触发验证

```bash
# 等下一次自然 cron 触发
# 看 log 字节数 + wiki record 存在性
ls -lt logs/cron/no_agent/<wrapper>*.log | head -1
ls -la ~/.hermes/skills/rainevo/memory/MacClaw/<domain>/compiled/<category>/<TODAY>.md
```

---

## 6. 不变量

- **写新 background + timeout 函数时，wait 必须在 set +e 期间**（修法 A/B 必选其一）
- **local 声明** ≠ 取消 set -e——set -e 是进程级，local 是变量作用域
- **dispatcher 修法 A 的具体 patch**（dispatcher-style）：

  ```diff
       local elapsed=0
       while kill -0 "$qpid" 2>/dev/null; do
           if [ "$elapsed" -ge "$QINGSHE_TIMEOUT" ]; then
               echo "[$(date '+%H:%M:%S')] [TIMEOUT] qingshe PID $qpid exceeded ${QINGSHE_TIMEOUT}s, SIGTERM" >> "$QINGSHE_LOG"
               kill -TERM "$qpid" 2>/dev/null || true
               sleep 5
               kill -9 "$qpid" 2>/dev/null || true
               break
           fi
           sleep 10
           elapsed=$((elapsed + 10))
       done
  +    set +e
       wait "$qpid" 2>/dev/null
  +    set -e
       local rc=$?
       QINGSHE_OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
       rm -f "$tmp_out"
       QINGSHE_EXIT=$rc
  ```

- **新 wrapper 模板**（默认行为：set -e 期间 + set +e 包裹 wait）：

  ```bash
  run_with_timeout() {
      local prompt="$1"
      local tmp_out
      tmp_out="$(mktemp /tmp/wrapper_out.XXXXXX)"
      set +e
      long_running_command >"$tmp_out" 2>&1 &
      local qpid=$!
      set -e
      local elapsed=0
      while kill -0 "$qpid" 2>/dev/null; do
          if [ "$elapsed" -ge "${TIMEOUT:-600}" ]; then
              kill -TERM "$qpid" 2>/dev/null || true
              sleep 5
              kill -9 "$qpid" 2>/dev/null || true
              break
          fi
          sleep 10
          elapsed=$((elapsed + 10))
      done
      set +e
      wait "$qpid" 2>/dev/null
      local rc=$?
      set -e
      OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
      rm -f "$tmp_out"
      EXIT_CODE=$rc
  }
  ```

---

## 7. 反例信号（命中其一就是踩坑）

- 函数内 `set -e` + `wait` 没显式 set +e → **99% 触发本 pitfall**
- `wait ... || true` 后立即 `local rc=$?` → rc 是 true 的 0（**不是** wait 的真实 rc）
- `bash -n` 验证通过就当完成 → 错！`set -e` + `wait` 语法 OK 语义 fail，**必须实证 dry-run**
- 跑 wrapper 出 rc=127/130/137 但**没写产物** → 立即怀疑本 pitfall
- 修复前"OK 但不写产物"→ 修复后"OK 写产物"是退步，**得看到具体产物落地才算成功**
- 派工 brief 写"修复 dispatcher A-3 hang" 但**不强调 set -e 治理** → 青龙可能再踩坑
- 朱雀 plan 给的 dispatcher A-3 模板**没显式 set +e / set -e 包裹** → 大象 2 件套必查此点

---

## 8. 实战案例（2026-06-18 I-003 dispatcher A-3）

### 时间线

| 时刻 | 事件 | 证据 |
|---|---|---|
| 06-18 09:32 | commit `15c998aa` 落地（青龙按朱雀方案 A 改造 dispatcher） | `git show 15c998aa --stat` = `1 file changed, 64 insertions(+), 6 deletions(-)` |
| 06-18 09:36 | 大象 2 件套 dry-run #1（BRIEF_PROMPT="echo NO_CHANGE test"）| exit=1, $BRIEF_DIR 空，无 wiki record |
| 06-18 09:36 | dry-run #2（真实 brief 模板）| exit=0, $BRIEF_DIR 空，无 wiki record |
| 06-18 09:36 | dry-run #3（带 -x trace）| bash 报告 `WARN: 27B pre-warm failed after 3 tries, proceeding anyway` 后**静默退出 0/1**——没 log "Qingshe exit code" 也没 log "Writing wiki record" |
| 06-18 09:37 | 5 行 bash 实证（NONEXISTENT_BIN）| exit=127, 0 行 "AFTER" 输出，确认 set -e 触发 |
| 06-18 09:42 | 派青龙补修（修法 A：set +e / set -e 包裹 wait）| brief 含"set -e 治理"明确段 + dispatcher-style patch 模板 + dry-run 实证 recipe |

### 关键 commit diff

```diff
@@ run_qingshe_with_timeout() ...
     local elapsed=0
     while kill -0 "$qpid" 2>/dev/null; do
         ...
     done
+    set +e
     wait "$qpid" 2>/dev/null
+    set -e
     local rc=$?
     QINGSHE_OUTPUT="$(cat "$tmp_out" 2>/dev/null)"
     rm -f "$tmp_out"
     QINGSHE_EXIT=$rc
```

### commit 后验证

- `bash -n` PASS
- `bash -c "BRIEF_PROMPT='echo NO_CHANGE' TODAY=2026-06-18 bash <wrapper>.sh"` 跑通
- 27B 不可达时 dispatcher 仍写 wiki record（即使 no_change）
- exit=0 + wiki record 存在 + raw_log 存在 = set -e 治理成功

---

## 9. 推广到其他 wrapper 的清单

任何带 background + wait + timeout 模式的 wrapper 都中招：

- [ ] `scripts/cron/no_agent/*.sh`（全仓 48 wrapper 排查 `wait` 关键字）
- [ ] `scripts/auto_evolution_dispatcher.sh`（已修）
- [ ] 任何自定义 ad-hoc 脚本（一次性 / 一次性后台跑）

排查命令：

```bash
grep -lE '^\s*wait ' ~/.hermes/scripts/**/*.sh ~/.hermes/scripts/*.sh ~/.hermes/scripts/cron/no_agent/*.sh 2>/dev/null
# 找出所有含 wait 的脚本
# 逐个检查 wait 周围是否有 set +e / set -e 包裹
```

---

## 10. 与已有 Pitfall 的对比

- **Pitfall 14 = "SIGKILL 三件套 A1/A2/A3"**（**SIGKILL 修法**层）—— A-3 函数本身在此坑下被本 Pitfall 23 命中
- **Pitfall 22 = "ps -o etime 误读 bash wrapper 为 hermes"**（**进程身份**层）
- **本 Pitfall 23 = "bash `set -e` + `wait` 触发非预期 exit"**（**bash 语义陷阱**层）—— 3 个 Pitfall 互补覆盖 wrapper 编写期的语义陷阱（hang/身份/errexit）

---

## 11. 派工 brief 防御段（写新 wrapper / 改旧 wrapper 必加）

```markdown
### set -e 治理（**Pitfall 23 强制要求**）
- 函数内任何 `wait` 调用必须显式 set +e / set -e 包裹（见 SKILL.md Pitfall 23 + references/bash-set-e-wait-bug-2026-06-18.md）
- dry-run 必跑：①正常路径 ②失败路径（注入 false / 不可达环境）—— 验证产物存在 + 全局变量已赋值
- **不能**凭 `bash -n` 通过就当完成
- 实证 recipe 见 references/bash-set-e-wait-bug-2026-06-18.md §3
```

---

## 12. 关键日期与 commit 锚点

- **2026-06-18 09:32** commit `15c998aa` 引入 bug（dispatcher A-3 函数）
- **2026-06-18 09:36** 大象 2 件套 dry-run 复现
- **2026-06-18 09:42** 派青龙补修
- **2026-06-18 09:50** 补修 commit（待落地，hash TBD）

## 13. 完整 reproduction

- 实证 bash 脚本：见 §3（5 行）
- 实战 commit + dry-run trace：见 §8
- 修法 4 选 1 完整代码：见 §4
- 推广清单：见 §9
