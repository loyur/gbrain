#!/bin/bash
# QMT Health Check Script
# Verifies QMT sidecar connectivity at http://8.163.59.187:5001
# The sidecar resets HTTP connections on generic endpoints but nc check confirms port is open.

SIDEAR_HOST="8.163.59.187"
SIDEAR_PORT="5001"
TIMEOUT=5

echo "[$(date '+%Y-%m-%d %H:%M:%S')] 开始QMT健康检查..."

# Primary check: TCP port connectivity (sidecar is a raw TCP listener that resets HTTP)
if nc -z -w $TIMEOUT $SIDEAR_HOST $SIDEAR_PORT 2>/dev/null; then
    echo "QMT健康检查通过 - sidecar端口开放 ($SIDEAR_HOST:$SIDEAR_PORT)"
    exit 0
fi

# Fallback: try curl to any HTTP endpoint - if we get any response (even error), transport works
if curl -s --connect-timeout $TIMEOUT --max-time $TIMEOUT "http://$SIDEAR_HOST:$SIDEAR_PORT" 2>/dev/null | grep -q ""; then
    echo "QMT健康检查通过 - sidecar可连接"
    exit 0
fi

echo "QMT健康检查失败 - 无法连接到sidecar ($SIDEAR_HOST:$SIDEAR_PORT)"
exit 1
