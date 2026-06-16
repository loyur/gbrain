#!/usr/bin/env bash
# 回望 — 统一 cron 入口脚本
# 按顺序执行所有回望策略，每个策略失败不影响后续执行

set -uo pipefail

# Source 环境变量
if [[ -f "$HOME/.zshrc" ]]; then
    source "$HOME/.zshrc" 2>/dev/null || true
fi

# 工作目录
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_DIR="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$WORKSPACE_DIR"

# 日志目录
LOG_DIR="$WORKSPACE_DIR/logs/supremeformless"
mkdir -p "$LOG_DIR"

# 时间戳
TS="$(date +%Y%m%d_%H%M%S)"
SUMMARY_LOG="$LOG_DIR/cron.log"

# 策略执行函数
run_strategy() {
    local name="$1"
    local cmd="$2"
    local log_file="$LOG_DIR/${name}_${TS}.log"
    
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ▶️ 开始执行: $name" | tee -a "$SUMMARY_LOG"
    echo "  日志文件: $log_file" | tee -a "$SUMMARY_LOG"
    
    local start_time=$(date +%s)
    
    # 执行策略，失败不影响后续
    if eval "$cmd" >> "$log_file" 2>&1; then
        local rc=0
        echo "✅ $name 执行成功" >> "$log_file"
    else
        local rc=$?
        echo "❌ $name 执行失败 (exit_code=$rc)" >> "$log_file"
    fi
    
    local end_time=$(date +%s)
    local duration=$((end_time - start_time))
    
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ⏹️ 结束执行: $name (耗时 ${duration}s, rc=$rc)" | tee -a "$SUMMARY_LOG"
    echo "" | tee -a "$SUMMARY_LOG"
    
    return $rc
}

# 汇总日志头
echo "========================================" >> "$SUMMARY_LOG"
echo "🔄 回望策略批量执行 — $(date '+%Y-%m-%d %H:%M:%S')" >> "$SUMMARY_LOG"
echo "========================================" >> "$SUMMARY_LOG"
echo "" >> "$SUMMARY_LOG"

# 策略列表（按顺序执行）
STRATEGIES=(
    "xingxuan_validate:python3 skills/SupremeFormless/backtest/run_xingxuan_validate.py --days 10"
    "ma_backtest:python3 skills/SupremeFormless/backtest/run_ma_backtest.py"
    "all_strategies:python3 skills/SupremeFormless/backtest/run_all_strategies.py"
)

# 执行所有策略
overall_rc=0
for strategy in "${STRATEGIES[@]}"; do
    name="${strategy%%:*}"
    cmd="${strategy#*:}"
    run_strategy "$name" "$cmd" || overall_rc=$?
done

# 汇总结果
echo "========================================" >> "$SUMMARY_LOG"
echo "📊 执行完成 — $(date '+%Y-%m-%d %H:%M:%S')" >> "$SUMMARY_LOG"
echo "总体状态: $([[ $overall_rc -eq 0 ]] && echo '✅ 全部成功' || echo '⚠️ 部分失败')" >> "$SUMMARY_LOG"
echo "========================================" >> "$SUMMARY_LOG"
echo "" >> "$SUMMARY_LOG"

echo "✅ 回望策略执行完成，汇总日志: $SUMMARY_LOG"
exit $overall_rc
