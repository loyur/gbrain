# glm_router_proxy 运维参考

## 概述

`scripts/glm_router_proxy.py` 是一个本地代理，监听 `127.0.0.1:8888`，接收 OpenAI 协议请求并转发到 GLM/智谱 API。支持 OpenAI 和 Anthropic 双协议自动 fallback。

**用途**：所有 rainevo wiki_manager 模块（daily_info_compile 等）通过此代理调用 GLM 模型，不走 Hermes 主 provider。

## 架构示意

```
llm_config.py (client, timeout=90s)
    → localhost:8888/v1/chat/completions [OpenAI 协议]
    → glm_router_proxy (PID xxx, timeout=90s after fix)
        → 1st try: open.bigmodel.cn/api/coding/paas/v4/chat/completions [OpenAI]
        → fallback: open.bigmodel.cn/api/anthropic/v1/messages [Anthropic]
```

## 超时配置（关键）

| 参数 | 旧值 | 新值（2026-07-04 修复） |
|---|---|---|
| `OPENAI_TIMEOUT` | 25s | **90s** |
| `ANTHROPIC_TIMEOUT` | 25s | **90s** |
| 客户端 `_PER_CALL_TIMEOUT` | 90s (不变) | 90s |

**根因**：当代理超时 < 客户端超时时，客户端等待 90s，但代理在 25s 后关闭连接，客户端收到 `RemoteDisconnected: Remote end closed connection without response`。对于大 prompt 编译任务（如 daily_info_compile 审计 10K+ chars），GLM API 响应可能超过 25s。

## 排查流程：RemoteDisconnected

当 `llm_config.py` 报 `zai/glm-5-turbo failed: local provider failed; falling back: RemoteDisconnected` 时：

1. **不是 token 问题** — RemoteDisconnected 是 TCP 连接被远端关闭，不是 HTTP 错误码
2. **检查代理是否存活**：
   ```bash
   lsof -i :8888 | grep LISTEN
   # 应有 Python 进程在监听
   ```
3. **检查代理超时**：
   ```bash
   grep -n 'OPENAI_TIMEOUT\|ANTHROPIC_TIMEOUT' /Users/loyuruan/.hermes/scripts/glm_router_proxy.py
   ```
4. **测试小 prompt**（应正常返回）：
   ```bash
   curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' --max-time 60 \
     http://127.0.0.1:8888/v1/chat/completions \
     -H 'Content-Type: application/json' \
     -H 'Authorization: Bearer x' \
     -d '{"model":"glm-5-turbo","messages":[{"role":"user","content":"ping"}],"max_tokens":5}'
   ```
5. **测试大 prompt**（模拟编译负载）：
   ```bash
   # 在 no-agent-runtime venv 中直接调用
   cd /Users/loyuruan/.hermes
   /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python -c "
   import sys; sys.path.insert(0, '.')
   from skills.rainevo.core.llm_config import call_llm_str
   result = call_llm_str('回复OK即可', max_tokens=10)
   print(f'Result: |{result}|')
   "
   ```

## 重启代理

代理是持久进程，改代码后需重启：

```bash
# 1. 找到旧进程
PID=$(lsof -ti :8888) && kill "$PID"

# 2. 后台启动新代理
# 使用 terminal(background=true, notify_on_complete=false)
/opt/homebrew/Cellar/python@3.11/3.11.15_1/Frameworks/Python.framework/Versions/3.11/Resources/Python.app/Contents/MacOS/Python \
  /Users/loyuruan/.hermes/scripts/glm_router_proxy.py --port 8888 --healthz

# 3. 验证
sleep 3
lsof -i :8888 | grep LISTEN
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' --max-time 60 \
  http://127.0.0.1:8888/v1/chat/completions \
  -H 'Content-Type: application/json' -H 'Authorization: Bearer x' \
  -d '{"model":"glm-5-turbo","messages":[{"role":"user","content":"ping"}],"max_tokens":5}'
```

**注意**：重启后所有进行中的编译任务会失败，需补跑。

## 凭证来源

代理不依赖 `GLM_API_KEY` env var（客户端发来的 Authorization header 被忽略），而是从 `~/.hermes/auth.json credential_pool.zai` 中 label=`zcode-coding-plan` 的 `access_token` 取凭据。如果 auth.json 不存在或 token 过期，代理返回 500。

## 日志

代理日志输出到 stderr。建议重定向到日志文件：
```bash
scripts/glm_router_proxy.py --port 8888 --healthz >> ~/.hermes/logs/glm_router_proxy.log 2>&1
```
