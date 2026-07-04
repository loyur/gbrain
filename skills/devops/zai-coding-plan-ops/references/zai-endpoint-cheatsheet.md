# zai Endpoint Cheatsheet

## 三个不同的 zai endpoint(容易混淆)

| endpoint | 适用 | key 体系 | 备注 |
|---|---|---|---|
| `https://open.bigmodel.cn/api/coding/paas/v4` | **zai Coding Plan** | `GLM_API_KEY` env var | 本会话主用 |
| `https://open.bigmodel.cn/api/paas/v4` | 普通按量付费智谱 | 普通 API key | 用 Coding Plan key 会报 1113 |
| `https://api.z.ai/api/coding/paas/v4` | z.ai 国际版(独立账户) | z.ai 账户 token | 与 Coding Plan 不是同一套 |

## 错误码解读(实测)

| HTTP code | body error.code | 含义 | 真实原因(2026-06-23 实战) |
|---|---|---|---|
| 200 | — | 成功 | thinking 模式时 content 可能为空,这是正常的 |
| 429 | 1302 | "您的账户已达到速率限制" | coding plan 并发/RPM 到顶,冷却重试或提配额 |
| 429 | 1305 | "该模型当前访问量过大" | 模型侧瞬时过载,换模型或等几分钟 |
| 429 | 1113 | "余额不足或无可用资源包,请充值" | **误导性文案**,真实原因 99% 是 endpoint 错配(用了 `/api/paas/v4` 而不是 `/api/coding/paas/v4`) |
| 429 | (无 code) | "service may be temporarily overloaded" | 上游真实过载(罕见),可以重试 |
| 401 | — | 鉴权失败 | key 无效 / 用了错误 endpoint |
| 5xx | — | 服务端故障 | 重试 + fallback |

## 错误码 1113 的诊断流程

1. **检查 endpoint**:确认是 `/api/coding/paas/v4`(不是 `/api/paas/v4`,不是 `api.z.ai`)
2. **检查 key 来源**:确认 `GLM_API_KEY` env var 已 source(且未被 .env 之外的脚本覆盖)
3. **curl 测试**:
   ```bash
   GLM_API_KEY=$(grep ^GLM_API_KEY ~/.hermes/.env | cut -d= -f2-)
   # 用 Python urllib,避免 bash quote escape 问题
   python3 -c "
   import json, urllib.request, os
   url = 'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions'
   req = urllib.request.Request(url, data=json.dumps({
       'model': 'glm-5-turbo', 'messages': [{'role': 'user', 'content': 'ping'}],
       'max_tokens': 16
   }).encode(), headers={
       'Authorization': f'Bearer {os.environ[\"GLM_API_KEY\"]}',
       'Content-Type': 'application/json'
   })
   try:
       with urllib.request.urlopen(req, timeout=30) as r:
           print('HTTP', r.status, r.read()[:200])
   except urllib.error.HTTPError as e:
       print('HTTP', e.code, e.read()[:300])
   "
   ```

## auth.json credential 模板(单一来源原则)

每个 profile 的 zai credential_pool 只放 1 条 `env:GLM_API_KEY`:

```json
{
  "credential_pool": {
    "zai": [
      {
        "id": "<6位hex>",
        "label": "GLM_API_KEY",
        "auth_type": "api_key",
        "priority": 0,
        "source": "env:GLM_API_KEY",
        "last_status": null,
        "last_status_at": null,
        "last_error_code": null,
        "last_error_reason": null,
        "last_error_message": null,
        "last_error_reset_at": null,
        "base_url": "https://open.bigmodel.cn/api/coding/paas/v4",
        "request_count": 0
      }
    ]
  }
}
```

**禁止**:
- 直接存 `access_token` 字段(违反单一 key 来源)
- 用 `source: "manual"` + 直接 access_token(应该用 env var)
- 用 `source: "env:GLM_API_KEY"` 但 base_url 是 `api.z.ai`(错配)
- 混用多条 credential(只留 1 条 env:GLM_API_KEY)

## .env 应当只放 key,不放 baseurl

✅ 保留:
```
GLM_API_KEY=...
ZHIPUAI_API_KEY=...
```

❌ 删除:
```
ZHIPU_API_KEY=...          # 已废弃(2026-06-29 主公明确)
ZAI_BASE_URL=...
GLM_BASE_URL=...
ZAI_API_BASE=...
```

**2026-06-29 更新**:ZHIPU_API_KEY 已从所有 profile 的 .env 中删除。所有 GLM 调用统一走 coding plan endpoint + GLM_API_KEY(coding plan key)。清理时确保 5 个 profile(default/qinglong/zhuque/baihu/xuanwu)的 .env 都只有 GLM_API_KEY,且值是 coding plan 的 `b95db8...QOsU`。

baseurl 是 **provider 级别配置**,统一放在 `config.yaml` 的 `providers.<provider>.api` 字段,不分散到 .env。

## 历史教训(2026-06-23 cron 故障链路)

1. cron 跑 daily_info_daily_cron.py → 调 zai/glm-4.7 审计
2. hermes 选 qinglong profile 的 zai credential_pool(优先级 0 那条)
3. credential_pool 里 base_url 是 `https://api.z.ai/api/coding/paas/v4`(错!)
4. GLM_API_KEY 被发到 api.z.ai → z.ai 把它当普通按量付费账号 → 返 1113
5. client retry 4 次 × 3 调用 = 12 次全 timeout 上抛
6. cron 标红,飞书发告警

**修复**:3 个 profile 统一为 `env:GLM_API_KEY` + `open.bigmodel.cn/api/coding/paas/v4`,commit `1f3db7e2`。
