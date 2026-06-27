# LLM provider 返回空内容：hidden reasoning 根因诊断（2026-06-27）

## 通用诊断模式

LLM provider HTTP 200 但 `message.content` 为空的最常见根因：
**hidden/默认 thinking 消耗了输出预算**，`message.reasoning_content` 非空而 `message.content` 为空或截断。

### 诊断三步

1. **最小 probe**（max_tokens=10, "请只输出：OK"）
2. **检查 response**：`content` vs `reasoning_content` vs `finish_reason` vs `usage.completion_tokens_details.reasoning_tokens`
3. **加 thinking 控制后重试**：`thinking:{type:"disabled"}` 或 `reasoning_effort:"none"`（视 provider 支持情况）

### 各 provider 的 thinking 控制

| Provider | 关闭 thinking 的参数 | 效果 | 备注 |
|---|---|---|---|
| **DeepSeek V4** | `thinking: {type: "disabled"}` | ✅ 有效（0.61s 返回 OK） | 不要传 `reasoning_effort:none`（只允许 high/max） |
| **讯飞 astron** | 无有效参数 | ❌ 无效 | `reasoning_effort:none` 和 `thinking:disabled` 都不生效。**必须提高 max_tokens**（推荐 1200+）让 content 有预算 |
| **GLM/ZAI glm-4.7** | 无有效参数 | ❌ 无效 | `reasoning_effort:none` 不关 reasoning 且增加延迟。去掉即可（保留实际不影响 content，但增加 latency）。**必须提高 max_tokens**（推荐 1200+） |

## DeepSeek V4 Flash 修复方案

### 根因
DeepSeek V4 Flash **默认 thinking enabled**。postcrawl_refine.py 脚本未传 `thinking:{type:"disabled"}`，也不检查 `reasoning_content`。当 `max_tokens` 较小或输入较长时，thinking 消耗全部输出预算 → `message.content=""`, `message.reasoning_content` 非空, `finish_reason=length`。

### 证据（live probe）

```python
# 1. 当前风格（无 thinking control）
payload = {'model':'deepseek-v4-flash','messages':[{'role':'user','content':'请只输出：OK'}],
           'max_tokens':10,'temperature':0}
# HTTP 200, content="", reasoning_content="我们被要求只输出"OK"。用户说...",
# finish_reason="length", usage.completion_tokens_details.reasoning_tokens=10

# 2. 修复后（加 thinking disabled）
payload = {'model':'deepseek-v4-flash','messages':[{'role':'user','content':'请只输出：OK'}],
           'max_tokens':10,'temperature':0,'thinking':{'type':'disabled'}}
# HTTP 200, content="OK", has_reasoning=False, 0.61s
```

### 修复
在 `_urllib_chat_completion()` 或 `call_llm_summary()` 中对 DeepSeek provider 的请求体加入：`"thinking": {"type": "disabled"}`

### 临时 fallback
`deepseek-chat` 当前映射到 V4 non-thinking 模式，可作为临时兜底，但 2026-07-24 deprecate。

## 讯飞 astron-code-latest 修复方案

### 根因
讯飞 Coding Plan endpoint (`maas-coding-api.cn-huabei-1.xf-yun.com/v2`) 有 **hidden reasoning 无法通过 API 参数关闭**。`reasoning_effort:none` 和 `thinking:{type:"disabled"}` 均无效。当 `max_tokens=200` 时，reasoning_content 消耗大部分预算，content 为 None 或严重截断。

### 证据（live probe）

```python
# 1. 最小请求，max_tokens=10
# HTTP 200, content="", reasoning_content="好的，用户让我只输出"OK"。我",
# finish_reason="stop", usage.completion_tokens=16, reasoning_tokens=16

# 2. postcrawl 风格短摘要，max_tokens=200
# HTTP 200, content="公司公告显示"（仅6字截断），reasoning_len=341
# completion_tokens=200 已用完但在 reasoning 里

# 3. 修复后：max_tokens=800
# HTTP 200, content="市场成交活跃，科技板块上涨..."（完整摘要），content_len=51
```

### 修复
`max_tokens` 从 200 提到 **1200**（主公 2026-06-27 明确可再提高）。不依赖 thinking 控制参数。

### 验证脚本
```python
import os,json,urllib.request
key = os.environ['XUNFEI_API_KEY']
content = ('公司公告称市场成交活跃科技板块上涨...'*35)[:1500]
payload = {'model':'astron-code-latest','messages':[
    {'role':'system','content':'你是金融新闻摘要助手。'},
    {'role':'user','content':'为以下新闻写20-80字中文摘要，只输出摘要。\n标题：测试\n内容：'+content}],
    'max_tokens':1200,'temperature':0.3}
req = urllib.request.Request('https://maas-coding-api.cn-huabei-1.xf-yun.com/v2/chat/completions',
    data=json.dumps(payload,ensure_ascii=False).encode(),
    headers={'Content-Type':'application/json','Authorization':'Bearer '+key}, method='POST')
body = json.loads(urllib.request.urlopen(req, timeout=30).read())
msg = body['choices'][0]['message']
print({'status':'ok','content_len':len((msg.get('content') or '').strip()),
       'reasoning_len':len(msg.get('reasoning_content') or ''),
       'content_preview':(msg.get('content') or '')[:80]})
```

## GLM glm-4.7 via ZAI coding plan 修复方案

### 根因
1. `reasoning_effort:none` **未关闭 reasoning**，且显著增加延迟（3.69s → 28.06s）
2. `zhipuai-coding-plan/glm-4.7` 是第三方 wrapper 前缀，raw coding endpoint **只能用** `glm-4.7`（否则 400 code 1211）
3. 普通 `/api/paas/v4` + env GLM/ZHIPU key 当前 429 余额不足

### 证据（live probe）

```python
# 1. 当前风格（reasoning_effort:none, 最小请求）
# HTTP 200, 28.06s, content="OK", reasoning_len=246

# 2. 去掉 reasoning_effort（不传该参数）
# HTTP 200, 3.69s（快 7.6x）, content="OK", reasoning_len=267

# 3. zhipuai-coding-plan/glm-4.7 错误 model id
# HTTP 400: {"error":{"code":"1211","message":"模型不存在，请检查模型代码。"}}

# 4. 普通 paas endpoint + GLM_API_KEY
# HTTP 429: {"error":{"code":"1113","message":"余额不足或无可用资源包,请充值。"}}
```

### 修复
- 保持 `base_url=https://open.bigmodel.cn/api/coding/paas/v4`
- 保持 `model=glm-4.7`
- **去掉 `reasoning_effort` 字段**
- **不要用** `zhipuai-coding-plan/glm-4.7`
- `max_tokens` 提到 1200（主公同意）
- timeout 保留 60s，但 healthcheck 超 20s 标记 degraded

### 验证脚本
```python
import json, urllib.request, time
cred = json.load(open('auth.json'))['credential_pool']['zai'][0]
base = cred['base_url'].rstrip('/')
key = cred['access_token']
payload = {'model':'glm-4.7','messages':[{'role':'user','content':'请只输出：OK'}],
           'max_tokens':10,'temperature':0}
t = time.time()
req = urllib.request.Request(base+'/chat/completions',
    data=json.dumps(payload).encode(),
    headers={'Content-Type':'application/json','Authorization':'Bearer '+key}, method='POST')
body = json.loads(urllib.request.urlopen(req, timeout=20).read())
msg = body['choices'][0]['message']
print({'status':'ok','elapsed_s':round(time.time()-t,2),'content':msg.get('content')})
```

## 双保险 healthcheck 策略

每 run 开始执行一次 provider healthcheck（`--healthcheck-only`）：

```
healthcheck fail => 本 run 禁用该 provider => fallback 到 DeepSeek non-thinking
全部 provider down => fail-fast => stall marker（不写无摘要文件）
                           => 仅 `--fallback-summary=content-prefix` 时才写
```

## 参考

- 完整朱雀方案：`~/.hermes/plans/llm-provider-fix-2026-06-27.md`
- 全量恢复青龙 brief：`~/.hermes/plans/llm-provider-fix-2026-06-27.md` 第 5 段
- 模型路由表：`news-data-refine` SKILL.md §模型选型
