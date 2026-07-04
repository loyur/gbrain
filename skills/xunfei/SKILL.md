---
name: xunfei
description: glm-5-turbo 远程模型 — OpenAI 兼容 API（zai coding endpoint）；入口名 xunfei 保留，内部已迁移至 glm-5-turbo
---

# xunfei — glm-5-turbo Remote Model（入口保留，模型已迁移）

> **迁移说明**：本 skill 原为讯飞 Astron Code（astron-code-latest）封装。讯飞 key
> 到期不续费后，已于 2026-06-28 先迁移到 **glm-4.7**，后于 2026-07-04 再次迁移到 **glm-5-turbo**（智谱
> zai coding plan）。入口名 `skills.xunfei` / `skills.xunfei.cli` **保留不变**，因为
> `daily_info_preprocess.py` 等历史调用方依赖该路径；调用语义完全不变，只是底层模型
> 从讯飞先后换成 glm-4.7、glm-5-turbo。

## 触发条件

- 需要调用 glm-5-turbo 远程模型（经 xunfei skill shim）
- WIKI 编译并行 tier 调用（经 rainevo llm_config chain）
- daily_info triage（经 daily_info_preprocess → `python -m skills.xunfei.cli`）
- 需要远程模型生成/分析/摘要

## 凭证

- `api_key_env`: `GLM_API_KEY`（主，从环境变量读取，不在文件中存储明文）
- fallback envs: `ZHIPU_API_KEY`、`ZHIPUAI_API_KEY`
- 实际 endpoint 通过本地 GLM Router Proxy 转发，见下方「GLM Router Proxy」节

## 当前架构：GLM Router Proxy

> 2026-06-29 引入。原因：zai coding plan 的 OpenAI 协议端点（`open.bigmodel.cn/api/coding/paas/v4`）持续 429 速率限制，但同一 token 走 Anthropic 协议端点（`open.bigmodel.cn/api/anthropic/v1/messages`）正常工作。

所有 GLM 调用经过本地 proxy（`127.0.0.1:8888`），proxy 内部：
1. 优先请求 **OpenAI 端点**（`open.bigmodel.cn/api/coding/paas/v4`）
2. 若返回 HTTP 429 或超时（>25s），**自动 fallback** 到 **Anthropic 端点**（`open.bigmodel.cn/api/anthropic/v1/messages`），做协议/认证/模型名映射

### Proxy 管理

```bash
# 启动（后台运行，日志到 ~/.hermes/logs/glm_router.log）
scripts/glm_router.sh start

# 停止
scripts/glm_router.sh stop

# 状态 + healthz 检查
scripts/glm_router.sh status

# 重启
scripts/glm_router.sh restart

# 直接测试
curl http://127.0.0.1:8888/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"glm-5-turbo","messages":[{"role":"user","content":"回复OK"}],"max_tokens":64}'
```

### 涉及模块

以下模块的 GLM 调用已全部统一走 proxy（commit `12783c05`）：
- `config.yaml` — `providers.zai.api` 指向 `http://127.0.0.1:8888/v1`
- `scripts/postcrawl_refine.py` — healthcheck + easy/medium 摘要
- `skills/xunfei/runtime.py` + `cli.py` — 历史调用入口
- `scripts/zhipu_vl.py` — 视觉调用
- `skills/SupremeFormless/data/crawlers/llm_preprocess.py` — remote backend
- `skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh` — batch 预处理
- 5 个 crawl cron 脚本 — crawl-01~05

### ⚠️ Pitfall: proxy 必须运行

如果 proxy 未运行：
- GLM 模型调用直接失败（fallback 各模块自己的 deepseek 兜底链）
- `scripts/glm_router.sh start` 立即拉起

### ⚠️ Pitfall: RemoteDisconnected — 代理运行但上游断连

当代理运行正常（进程存在、port 8888 LISTEN、`/healthz` 返回 `{"status":"ok"}`）但 GLM 调用报错：

```
zai/glm-5-turbo failed: local provider failed; falling back: RemoteDisconnected: Remote end closed connection without response
```

**诊断要点**：
1. 代理日志在失败时间窗口通常 **无记录** — 因为连接在 proxy 的 logging 之前就被上游 RST，不走 HTTP 响应路径
2. 这不是代理故障，是 **zai 上游 API 的瞬态 TCP 连接重置**（对端主动关闭连接）
3. 代理的 25s 超时 + 429 fallback 逻辑 **没有覆盖这种场景**（RST 发生在 TCP 层面，不是 HTTP 响应）
4. 同一时间段的其他请求（如 refine-crawl 在 ±5min 内成功）不影响此判断

**处理**：
- 直接补跑即可 — 代理健康状态下重试通常能过
- 不需要重启 proxy、不需要改配置、不需要修代码

**完整诊断步骤**：
详见 `references/glm-router-remotedisconnected-diagnosis.md`

### 参考

详细 proxy 架构、协议映射表、fallback 逻辑见 `references/glm-router-proxy.md`。

## 用法

### CLI 直接调用

```bash
# Dry-run 测试（不实际请求 API）
python3 -m skills.xunfei.cli --text "你好" --dry-run

# 正常调用
python3 -m skills.xunfei.cli --text "总结以下内容" --file input.txt

# 带 system prompt
python3 -m skills.xunfei.cli --text "分析" --system-prompt "你是分析师"

# 输出到文件
python3 -m skills.xunfei.cli --text "分析" --output /tmp/result.json
```

### Python import

```python
from skills.xunfei.runtime import _call_chat
result = _call_chat(base_url, api_key, model, system, text, max_tokens)
```

## 模型行为

- glm-5-turbo：直接取 `message.content` 作为最终回答
- runtime 对空 content 仍有兜底（取 reasoning_content 末尾），兼容历史 reasoning-first 模型
- 不显式传 thinking 参数（coding endpoint 默认行为）

## 参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| --text | "" | 输入文本 |
| --file | | 输入文件路径 |
| --title | "" | 可选标题前缀 |
| --system-prompt | "" | 系统提示 |
| --input-json | | JSON 文件 {text, content, title, system_prompt} |
| --output | | 写入结果 JSON 文件 |
| --max-tokens | 32768 | 最大 token 数 |
| --timeout | 120 | 请求超时（秒） |
| --temperature | 0 | 温度 |
| --dry-run | | 干跑模式，不请求 API |

## 验证步骤

```bash
# 1. Dry-run 验证 CLI 可用
python3 -m skills.xunfei.cli --text "test" --dry-run

# 2. 检查环境变量（任一即可）
echo $GLM_API_KEY
echo $ZHIPU_API_KEY

# 3. 实际调用冒烟（需网络 + 有效 key）
python3 -m skills.xunfei.cli --text "回复OK" --max-tokens 64
```
