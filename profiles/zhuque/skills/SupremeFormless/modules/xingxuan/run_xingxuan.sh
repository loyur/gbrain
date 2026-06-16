#!/bin/bash
# 星选分析 cron 运行脚本
# 不加载 zshrc，避免交互式配置干扰；手动设置必要环境变量
export HOME="/Users/loyuruan"
export PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:$HOME/.local/bin"
export DYLD_LIBRARY_PATH="/opt/homebrew/opt/libpq/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"

# 加载 .env 环境变量
ENV_FILE="/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/.env"
if [ -f "$ENV_FILE" ]; then
    set -a
    source "$ENV_FILE"
    set +a
    echo "[INFO] 已加载 .env: $ENV_FILE"
fi

# 如果 .env 中没有 TUSHARE_TOKEN，尝试从其他位置读取
if [ -z "$TUSHARE_TOKEN" ]; then
    TUSHARE_TOKEN=$(security find-generic-password -s "TUSHARE_TOKEN" -w 2>/dev/null)
    if [ -n "$TUSHARE_TOKEN" ]; then
        export TUSHARE_TOKEN
        echo "[INFO] 已从 Keychain 加载 TUSHARE_TOKEN"
    fi
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
PROJECT_ROOT=$(cd "$SCRIPT_DIR/../../../.." && pwd)
SUPREME_ROOT=$(cd "$SCRIPT_DIR/../.." && pwd)

# 日志目录需与 xingxuan_analyzer.py 的 REPORT_DIR 保持一致
LOG_DIR="$PROJECT_ROOT/logs/supremeformless/xingxuan"
LOG_FILE="$LOG_DIR/cron.log"
mkdir -p "$LOG_DIR"
# ── 本地锁目录 ──
LOCK_DIR="$LOG_DIR/locks"
mkdir -p "$LOCK_DIR"

# 添加项目根目录到 Python 路径，确保模块导入正常
export PYTHONPATH="${PROJECT_ROOT}:${PROJECT_ROOT}/skills/SupremeFormless:${PYTHONPATH}"

echo "[INFO] PYTHONPATH set to: $PYTHONPATH" >> "$LOG_FILE"

# 运行分析器（使用 venv 的 Python）
REPORT_DATE=$(date -v-1d +%Y-%m-%d)
ANALYZER_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --date)
            if [[ -z "${2:-}" ]]; then
                echo "[ERROR] --date 需要 YYYY-MM-DD 参数" >> "$LOG_FILE"
                exit 2
            fi
            REPORT_DATE="$2"
            shift 2
            ;;
        --date=*)
            REPORT_DATE="${1#*=}"
            shift
            ;;
        *)
            ANALYZER_ARGS+=("$1")
            shift
            ;;
    esac
done

# ── P0-1：本地锁防重复执行 ──
LOCK_FILE="$LOCK_DIR/xingxuan_${REPORT_DATE}.lock"
if [ -f "$LOCK_FILE" ]; then
    LOCK_PID=$(cat "$LOCK_FILE" 2>/dev/null | head -1)
    LOCK_START=$(cat "$LOCK_FILE" 2>/dev/null | sed -n '2p')
    if [ -n "$LOCK_PID" ] && kill -0 "$LOCK_PID" 2>/dev/null; then
        echo "[WARN] $(date '+%Y-%m-%d %H:%M:%S') 日期 $REPORT_DATE 已有运行中实例 (PID=$LOCK_PID, 启动于 $LOCK_START)，跳过本次执行" >> "$LOG_FILE"
        exit 0
    else
        echo "[WARN] $(date '+%Y-%m-%d %H:%M:%S') 发现 stale lock (PID=$LOCK_PID)，清理后继续" >> "$LOG_FILE"
        rm -f "$LOCK_FILE"
    fi
fi
echo "$$" > "$LOCK_FILE"
echo "$(date '+%Y-%m-%d %H:%M:%S')" >> "$LOCK_FILE"
echo "$REPORT_DATE" >> "$LOCK_FILE"
# 确保退出时清理锁
trap 'rm -f "$LOCK_FILE"' EXIT

cd /Users/loyuruan/.hermes/workspace
# 优先使用 venv 中的 Python，确保环境一致性
if [ -f "skills/SupremeFormless/venv/bin/python" ]; then
    PYTHON="skills/SupremeFormless/venv/bin/python"
else
    PYTHON="python3"
fi

# ── P0-1：软超时包装 ──
ANALYZER_TIMEOUT_SEC="${XINGXUAN_ANALYZER_TIMEOUT_SEC:-1200}"

# macOS 无 gtimeout，使用 perl alarm 实现
run_with_timeout() {
    local timeout_sec="$1"
    shift

    perl -e '
        use strict;
        use warnings;
        my $timeout = $ARGV[0];
        shift @ARGV;
        my $pid = fork();
        if (!defined $pid) { die "fork failed: $!\n"; }
        if ($pid == 0) {
            exec(@ARGV);
            die "exec failed: $!\n";
        }
        $SIG{TERM} = $SIG{INT} = sub { kill("TERM", $pid); };
        eval {
            local $SIG{ALRM} = sub { die "alarm\n" };
            alarm($timeout);
            waitpid($pid, 0);
            alarm(0);
            exit($? >> 8);
        };
        if ($@ && $@ eq "alarm\n") {
            kill("TERM", $pid);
            sleep(15);
            kill("KILL", $pid);
            waitpid($pid, 0);
            exit(124);
        }
        exit($? >> 8);
    ' "$timeout_sec" "$@"
}

echo "[INFO] $(date '+%Y-%m-%d %H:%M:%S') 启动分析器，超时阈值=${ANALYZER_TIMEOUT_SEC}s" >> "$LOG_FILE"

run_with_timeout "$ANALYZER_TIMEOUT_SEC" \
    $PYTHON skills/SupremeFormless/modules/xingxuan/xingxuan_analyzer.py \
    --date "$REPORT_DATE" "${ANALYZER_ARGS[@]}" > /dev/null 2>> "$LOG_FILE"
ANALYSIS_EXIT_CODE=$?

# 检查是否超时（perl alarm 返回 124）
if [ $ANALYSIS_EXIT_CODE -eq 124 ]; then
    echo "[TIMEOUT] $(date '+%Y-%m-%d %H:%M:%S') xingxuan_analyzer.py 超时（阈值=${ANALYZER_TIMEOUT_SEC}s），已终止子进程" >> "$LOG_FILE"
    # 超时告警邮件
    MAIL_SUBJECT="星选分析 ${REPORT_DATE} [TIMEOUT 超时]"
    MAIL_CONTENT="[TIMEOUT] 星选分析器执行超时（阈值: ${ANALYZER_TIMEOUT_SEC}s），已终止。\n\n请检查 LLM provider 状态和缓存命中情况。\n\n最近日志:\n$(tail -80 "$LOG_FILE")"
    cd /Users/loyuruan/.hermes/workspace/skills/SupremeFormless
    venv/bin/python scripts/report/send_report.py \
        --channel email \
        --subject "$MAIL_SUBJECT" \
        --content "$MAIL_CONTENT" \
        >> "$LOG_FILE" 2>&1
    # 清理可能残留的 Python 子进程
    pkill -f "xingxuan_analyzer.py.*--date $REPORT_DATE" 2>/dev/null && \
        echo "[TIMEOUT] $(date '+%Y-%m-%d %H:%M:%S') 已清理残留 xingxuan_analyzer 进程" >> "$LOG_FILE"
    rm -f "$LOCK_FILE"
    exit 124
fi

# 分析器失败时，在邮件标题中标注失败，并发送错误摘要
if [ $ANALYSIS_EXIT_CODE -ne 0 ]; then
    echo "[ERROR] $(date '+%Y-%m-%d %H:%M:%S') xingxuan_analyzer.py 退出码 $ANALYSIS_EXIT_CODE，将发送失败通知邮件" >> "$LOG_FILE"
    MAIL_SUBJECT="星选分析 ${REPORT_DATE} [analyzer 失败]"
    MAIL_CONTENT="[ERROR] 星选分析器执行失败（退出码: $ANALYSIS_EXIT_CODE）。\n\n最近日志:\n$(tail -50 "$LOG_FILE")"
    cd /Users/loyuruan/.hermes/workspace/skills/SupremeFormless
    venv/bin/python scripts/report/send_report.py \
        --channel email \
        --subject "$MAIL_SUBJECT" \
        --content "$MAIL_CONTENT" \
        >> "$LOG_FILE" 2>&1
    rm -f "$LOCK_FILE"
    exit $ANALYSIS_EXIT_CODE
fi

# 发送邮件（失败仅记录，不影响分析结果退出码）
REPORT_FILE="$LOG_DIR/xingxuan_${REPORT_DATE}.md"

if [ -f "$REPORT_FILE" ]; then
    MAIL_CONTENT="$(cat "$REPORT_FILE")"
    echo "[INFO] 使用报告文件发送邮件: $REPORT_FILE" >> "$LOG_FILE"
else
    MAIL_CONTENT="$(tail -400 "$LOG_FILE" | awk '
        BEGIN { capture = 0 }
        /^# .*星选推荐报告/ {
            capture = 1
            buffer = $0 ORS
            next
        }
        capture && ($0 ~ /^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:,]+ (INFO|WARNING|ERROR) / || $0 ~ /^\[(INFO|WARN|ERROR)\]/ || $0 ~ /^✅ 邮件发送完成$/ || $0 ~ /^❌ /) {
            capture = 0
            next
        }
        capture {
            buffer = buffer $0 ORS
        }
        END {
            printf "%s", buffer
        }
    ')"
fi

# 报告提取失败时发送告警邮件，避免误判为无数据后静默跳过。
if [ -z "$(printf '%s' "$MAIL_CONTENT" | tr -d '[:space:]')" ]; then
    echo "[WARN] 未找到星选报告正文，将发送告警邮件" >> "$LOG_FILE"
    MAIL_CONTENT="[WARN] 未找到星选报告正文，请检查日志：$LOG_FILE"
fi

# ── 仅明确的无高价值资讯报告跳过邮件 ──
if echo "$MAIL_CONTENT" | grep -qiE "无高价值资讯|当日无高价值资讯通过阈值"; then
    echo "[INFO] 无数据，跳过邮件" >> "$LOG_FILE"
    rm -f "$LOCK_FILE"
    exit $ANALYSIS_EXIT_CODE
fi

cd /Users/loyuruan/.hermes/workspace/skills/SupremeFormless
venv/bin/python scripts/report/send_report.py \
    --channel email \
    --subject "星选分析 ${REPORT_DATE}" \
    --content "$MAIL_CONTENT" \
    >> "$LOG_FILE" 2>&1
MAIL_EXIT_CODE=$?

if [ $MAIL_EXIT_CODE -ne 0 ]; then
    echo "[WARN] 邮件发送失败，已记录日志，保留分析退出码: $MAIL_EXIT_CODE" >> "$LOG_FILE"
fi

rm -f "$LOCK_FILE"
exit $ANALYSIS_EXIT_CODE
