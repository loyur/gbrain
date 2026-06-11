#!/bin/bash
# OpenViking 保活脚本 - 检查并启动
curl -s http://127.0.0.1:1933/health > /dev/null 2>&1
if [ $? -ne 0 ]; then
    nohup python3 -c "from openviking.server.app import create_app; import uvicorn; app = create_app(); uvicorn.run(app, host='127.0.0.1', port=1933, log_level='error')" > /tmp/ov.log 2>&1 &
fi
