#!/usr/bin/env bash
# embedding-health-check — no_agent 版
# 每 30 分钟探测 bge-m3 embedding 服务是否正常。
# 成功静默，失败报告。
set -uo pipefail

API="http://127.0.0.1:11434"
MODEL="bge-m3"
EXPECTED_DIM=1024
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/embedding-health-check_${stamp}.log"

exec > >(tee -a "$LOG_FILE") 2>&1

# 从 Hermes .env 读取认证 key（魔改 Ollama /v1 端点需要）
ENV_FILE="$HOME/.hermes/.env"
KEY=$(grep '^SMALLCODE_OLLAMA_API_KEY=' "$ENV_FILE" 2>/dev/null | cut -d= -f2)

errors=0

# 1. Ollama 服务存活
if ! curl -sf -m 5 "$API/api/version" >/dev/null 2>&1; then
    echo "【ERROR】embedding-health-check: Ollama 服务无响应 ($API)"
    errors=$((errors + 1))
fi

# 2. bge-m3 embedding 端点探测
if [ -n "$KEY" ]; then
    AUTH_HEADER="-H \"Authorization: Bearer $KEY\""
fi

resp_file=$(mktemp)
http_code=$(curl -s -m 15 -w "%{http_code}" -o "$resp_file" \
    -X POST "$API/v1/embeddings" \
    -H "Authorization: Bearer ${KEY:-dummy}" \
    -H "Content-Type: application/json" \
    -d "{\"model\":\"$MODEL\",\"input\":\"embedding health check 嵌入健康检查\"}" 2>/dev/null)

if [ "$http_code" != "200" ]; then
    echo "【ERROR】embedding-health-check: /v1/embeddings 返回 HTTP $http_code"
    cat "$resp_file" 2>/dev/null | head -5
    errors=$((errors + 1))
fi

# 3. 检查返回维度 = 1024
dim=$(python3 -c "
import json, sys
try:
    d = json.load(open('$resp_file'))
    if 'data' in d and d['data']:
        print(len(d['data'][0]['embedding']))
    else:
        print('0')
except Exception:
    print('parse_error')
" 2>/dev/null)
rm -f "$resp_file"

if [ "$dim" != "$EXPECTED_DIM" ]; then
    echo "【ERROR】embedding-health-check: 维度异常 dim=$dim (期望 $EXPECTED_DIM)"
    errors=$((errors + 1))
fi

# 4. 检查 bge-m3 是否已加载到显存（ollama ps）
loaded=$(ollama ps 2>/dev/null | grep -c "$MODEL" || true)
if [ "$loaded" -eq 0 ]; then
    # 不算硬错误（可能刚被卸载），只记 warning
    echo "【WARN】embedding-health-check: bge-m3 当前未驻留显存（ollama ps 无此模型）"
fi

# 成功静默
if [ "$errors" -gt 0 ]; then
    exit 1
fi
