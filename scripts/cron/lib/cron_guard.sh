#!/usr/bin/env bash
# cron_guard.sh — Hermes no_agent cron wrapper 共享加固原语
#
# 提取自 huben-forward-regular.sh 实战验证的加固逻辑，供所有 no_agent wrapper 复用。
# 根治三类反复出错的缺陷（见 incidents/2026-06-17..18-I001~I005）：
#   1. macOS 机会性 SIGKILL（launchd/RunningBoard/瞬时内存压力）→ mem_preflight + run_with_sigkill_retry
#   2. 0 字节静默误报（启动期被杀来不及写日志）→ early_stamp + emit_diag
#   3. mktemp 字面量路径陷阱（坑8a：.XXXXXX.sh 不被 BSD mktemp 替换）→ mktemp_safe
#
# 使用方式（在 wrapper 里 source 后调用）：
#   source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
#   cron_guard::early_stamp "$run_log" "$JOB_ID" "$_HARD_TIMEOUT"
#   cron_guard::mem_preflight "$run_log" "$JOB_ID"   # rc=$? 非零表示应跳过本次
#   cron_guard::run_with_sigkill_retry "$run_log" "$JOB_ID" "$_runner_fn"
#
# 设计原则：
#   - 横切函数，不接管 wrapper 的执行逻辑（cmd_file 内容因任务而异）
#   - 只做加固，不改变成功路径的输出契约（success=静默，failure=诊断）
#   - 全部可独立测试（纯函数 + 可注入参数）
set -uo pipefail

# ─────────────────────────────────────────────────────────────────────────────
# early_stamp — 在 run_log 写入起始标记，防止启动期被 SIGKILL 后留下 0 字节日志
#   家族 A（0 字节 run_log）的根因之一是进程在写日志前被杀。先写一行即消除静默误报。
# 参数: $1=run_log路径  $2=JOB_ID  $3=hard_timeout(秒,可选)
# 副作用: 写入 run_log 第一行
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::early_stamp() {
  local _run_log="$1" _job_id="$2" _timeout="${3:-}"
  local _ts; _ts="$(date -Iseconds)"
  if [ -n "$_timeout" ]; then
    echo "[$_ts] starting $_job_id (timeout ${_timeout}s)" > "$_run_log"
  else
    echo "[$_ts] starting $_job_id" > "$_run_log"
  fi
}

# ─────────────────────────────────────────────────────────────────────────────
# mem_preflight — 内存压力预检，缓解 macOS jetsam SIGKILL
#   macOS kern.memorystatus_vm_pressure_level: 1=normal 2=warn 3=urgent 4=critical
#   level>=4: jetsam 正在杀进程，运行必被 SIGKILL，跳过本次等下个 cron tick
#   level==3: 高压力软降级，调用方可据返回值降低负载（如减小批量）
# 参数: $1=run_log路径  $2=JOB_ID
# 返回: 0=可运行 | 70=跳过(critical,应 exit 0 静默) | 输出到 stdout: 内存级别数字
# 环境变量: CRON_GUARD_MEM_LEVEL (供调用方读取实际级别)
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::mem_preflight() {
  local _run_log="$1" _job_id="$2"
  CRON_GUARD_MEM_LEVEL="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
  echo "[$(date -Iseconds)] mem_pressure_level=$CRON_GUARD_MEM_LEVEL" >> "$_run_log"

  # Supplement: loadavg check — loadavg>10 means CPU saturation, jetsam likely imminent
  local _load1 _load_threshold="${CRON_GUARD_LOADAVG_THRESHOLD:-10}"
  _load1="$(sysctl -n vm.loadavg 2>/dev/null | awk '{print $2}')"
  _load1="${_load1:-0}"
  echo "[$(date -Iseconds)] loadavg_1min=$_load1" >> "$_run_log"
  if awk "BEGIN{exit !($_load1 > $_load_threshold)}"; then
    echo "[$(date -Iseconds)] SKIP $_job_id: loadavg_1min=$_load1 (>$_load_threshold) — deferring to next run" >> "$_run_log"
    return 70
  fi

  if [ "$CRON_GUARD_MEM_LEVEL" -ge 4 ] 2>/dev/null; then
    echo "[$(date -Iseconds)] SKIP $_job_id: mem_pressure=$CRON_GUARD_MEM_LEVEL (critical) — deferring to next run" >> "$_run_log"
    return 70
  fi
  if [ "$CRON_GUARD_MEM_LEVEL" -ge 3 ] 2>/dev/null; then
    echo "[$(date -Iseconds)] WARN high memory pressure (level=$CRON_GUARD_MEM_LEVEL), consider soft-degrade" >> "$_run_log"
  fi
  echo "$CRON_GUARD_MEM_LEVEL"
  return 0
}

# ─────────────────────────────────────────────────────────────────────────────
# run_with_sigkill_retry — A1 SIGKILL 外层重试
#   macOS launchd/RunningBoard 偶发 SIGKILL（exit -9/137），对幂等任务重跑一次可自愈。
#   最多 1 次，不写 while 循环避免长任务叠跑。
# 参数: $1=run_log路径  $2=JOB_ID  $3=runner函数名(无参,返回 rc)
#       $4=diag_log(可选,重试时 tail 的辅助日志路径,如 forward.log)
# 返回: 最终 rc（设置全局 CRON_GUARD_FINAL_RC）
# 安全前提: 调用方必须确认任务幂等（forwarded_to_huben mark / 幂等查询 / 去重），
#   非幂等任务不要用本函数，改用 emit_diag 仅做诊断。
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::run_with_sigkill_retry() {
  local _run_log="$1" _job_id="$2" _runner="$3" _diag_log="${4:-}"
  "$_runner"
  CRON_GUARD_FINAL_RC=$?
  if [ "$CRON_GUARD_FINAL_RC" -eq -9 ] || [ "$CRON_GUARD_FINAL_RC" -eq 137 ]; then
    # SIGKILL 瞬间取证：抓系统状态 + 内存大户 + unified log，归因四类机制
    # （post-mortem mem_pressure=1 无信息量，需抓 top_rss + rss轨迹交叉判断）
    cron_guard::sigkill_forensics "$_run_log" "$_job_id" "" "$_diag_log"

    # Adaptive backoff: check loadavg before retry, skip if still saturated
    local _retry_load _retry_wait=30
    _retry_load="$(sysctl -n vm.loadavg 2>/dev/null | awk '{print $2}')"
    _retry_load="${_retry_load:-0}"
    if awk "BEGIN{exit !($_retry_load > 10)}"; then
      echo "[$(date -Iseconds)] ABORT retry $_job_id: post-kill loadavg=$_retry_load (>10) — system still saturated" >> "$_run_log"
      return "$CRON_GUARD_FINAL_RC"
    fi
    # Scale backoff: longer wait if loadavg is elevated but below threshold
    if awk "BEGIN{exit !($_retry_load > 5)}"; then
      _retry_wait=120
    elif awk "BEGIN{exit !($_retry_load > 3)}"; then
      _retry_wait=60
    fi

    echo "[$(date -Iseconds)] retrying once in ${_retry_wait}s (loadavg=$_retry_load) — $_job_id is idempotent" >> "$_run_log"
    sleep "$_retry_wait"
    "$_runner"
    CRON_GUARD_FINAL_RC=$?
  fi
  return "$CRON_GUARD_FINAL_RC"
}

# ─────────────────────────────────────────────────────────────────────────────
# emit_diag — 失败时统一输出诊断，消除静默误报
#   按 no_agent 调度器契约：stdout 有内容=失败告警推送，stdout 空=静默成功。
# 参数: $1=run_log  $2=JOB_ID  $3=JOB_NAME  $4=rc  $5=started_at  $6=elapsed_sec
# 副作用: 失败时输出诊断到 stdout；成功时无输出
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::emit_diag() {
  local _run_log="$1" _job_id="$2" _job_name="$3" _rc="$4" _started="$5" _elapsed="$6"
  if [ "$_rc" -eq 0 ]; then
    return 0  # 成功静默
  fi
  echo "job_id=$_job_id"
  echo "job_name=$_job_name"
  echo "mode=no_agent"
  echo "log=$_run_log"
  echo "started_at=$_started"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=$_elapsed"
  echo "status=failed"
  echo "exit_code=$_rc"
  if [ -s "$_run_log" ]; then
    echo "--- output_tail ---"
    tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$_run_log"
  else
    echo "output=(empty)"
  fi
}

# ─────────────────────────────────────────────────────────────────────────────
# mktemp_safe — 创建安全的临时 cmd_file，根治坑8a（.XXXXXX.sh 字面量陷阱）
#   BSD mktemp 只替换结尾连续的 X。带 .sh 后缀时 XXXXXX 不在结尾，不被替换，
#   每次创建同名文件，撞 "File exists" 或清理竞态。
# 参数: $1=前缀名（如 hermes-cron-crawl-01）
# 输出(stdout): 生成的临时文件路径
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::mktemp_safe() {
  local _prefix="$1"
  mktemp "${TMPDIR:-/tmp}/${_prefix}.XXXXXX"
}

# ─────────────────────────────────────────────────────────────────────────────
# rss_sampler_start — 后台 2s 轮询子进程 RSS，画内存轨迹
#   post-mortem 的 vm_pressure=1 无信息量（Pitfall 13），空 jetsam 日志不能
#   排除运行期瞬时峰值（Pitfall 18）。唯一能定"瞬时峰值 vs policy kill"的无
#   sudo 确定性手段是死亡前的 RSS 轨迹：飙升=OOM jetsam，flat=非内存原因。
#   sampler 跑在父 wrapper 进程树里，子进程被杀时它仍存活，最后一行 RSS 即
#   死亡前 ~2s 的内存快照。
# 参数: $1=child_pid  $2=sidecar_log 路径
# 副作用: 后台启动 sampler，设全局 CRON_GUARD_SAMPLER_PID
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::rss_sampler_start() {
  local _pid="$1" _sidecar="$2"
  (
    while kill -0 "$_pid" 2>/dev/null; do
      printf '%s rss=%s\n' "$(date +%H:%M:%S)" \
        "$(ps -o rss= -p "$_pid" 2>/dev/null | tr -d ' ')" >> "$_sidecar"
      sleep 2
    done
    printf '%s child_gone rc_probe=%s\n' "$(date +%H:%M:%S)" \
      "$(kill -0 "$_pid" 2>/dev/null; echo $?)" >> "$_sidecar"
  ) &
  CRON_GUARD_SAMPLER_PID=$!
}

cron_guard::rss_sampler_stop() {
  [ -n "${CRON_GUARD_SAMPLER_PID:-}" ] && kill "$CRON_GUARD_SAMPLER_PID" 2>/dev/null || true
}

# ─────────────────────────────────────────────────────────────────────────────
# sigkill_forensics — SIGKILL 瞬间取证快照（无 sudo L0）
#   unified logging 的事故窗口已实证全空（非 runningboardd/jetsam/launchd），
#   故 SIGKILL 来自 kernel memorystatus 非日志路径或瞬时内存峰值。本函数在
#   wait 返回 -9/137 的瞬间（retry 之前）抓取决定性证据，交叉归因四类机制。
# 参数: $1=run_log  $2=job_id  $3=child_pid  $4=rss_sidecar(可选)
# 副作用: 追加取证快照到 run_log；停 sampler
# ─────────────────────────────────────────────────────────────────────────────
cron_guard::sigkill_forensics() {
  local _rl="$1" _jid="$2" _pid="$3" _sidecar="${4:-}"
  {
    echo ""
    echo "=== SIGKILL_FORENSICS job=$_jid pid=$_pid @ $(date -Iseconds) ==="
    echo "[mem] pressure=$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null) compressor=$(sysctl -n vm.compressor_mode 2>/dev/null)"
    echo "[loadavg] $(sysctl -n vm.loadavg 2>/dev/null)"
    echo "[vm_stat]"; vm_stat 2>/dev/null | head -8
    echo "[top_rss_KB]"; ps -axo rss,pid,comm 2>/dev/null | sort -rn | head -12
    if [ -n "$_sidecar" ] && [ -s "$_sidecar" ]; then
      echo "[rss_trajectory_tail]"; tail -6 "$_sidecar" 2>/dev/null
    fi
    echo "[power_darkwake]"; pmset -g log 2>/dev/null | tail -4
    echo "[unified_log_90s]"; log show --last 90s --style compact 2>/dev/null \
      --predicate 'process=="runningboardd" OR eventMessage CONTAINS "jetsam" OR eventMessage CONTAINS[c] "killed" OR eventMessage CONTAINS[c] "exhausted"' | tail -30
    echo "=== END SIGKILL_FORENSICS ==="
  } >> "$_rl" 2>&1
  cron_guard::rss_sampler_stop
}
