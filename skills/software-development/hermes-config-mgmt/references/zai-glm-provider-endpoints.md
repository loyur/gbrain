# Z.AI / 智谱 Provider 配置清单(2026-06-23 扫描)

## 三套 endpoint / 账户体系

```
# 智谱官方 coding plan(主用,GLM_API_KEY / ZHIPUAI_API_KEY)
api: https://open.bigmodel.cn/api/coding/paas/v4

# 智谱官方按量付费(旧 / 普通 API key)
api: https://open.bigmodel.cn/api/paas/v4

# z.ai 国际版(独立平台,独立 token 体系)
api: https://api.z.ai/api/coding/paas/v4
```

**规则**:
- coding plan token 只能在 `coding/paas/v4` 用
- 普通 API key 在 `paas/v4` 用,会真按量扣费
- z.ai key 只能在 `api.z.ai/...` 用
- **混用 = 1113 "余额不足"**(误导性错误,实际是"未识别该 token 属于该平台")

## 各 profile 当前状态(2026-06-23)

### `profiles/qinglong/auth.json`
```json
"zai": [{
  "label": "GLM_API_KEY",
  "source": "env:GLM_API_KEY",
  "base_url": "https://api.z.ai/api/coding/paas/v4",  // ❌ 错,应为 open.bigmodel.cn
  "priority": 0
}]
```
**影响**:qinglong profile 下所有 zai 调用会被 credential_pool 选这条 → 走错 endpoint → 报 1113 / TimeoutError。daily_info cron 6-23 20:30 失败即此原因。

### `profiles/xuanwu/auth.json`
```json
"zai": [
  {"label": "zcode-coding-plan", "source": "manual",      "base_url": "https://open.bigmodel.cn/api/coding/paas/v4", "priority": 0},  // ✅
  {"label": "GLM_API_KEY",        "source": "env:GLM_API_KEY", "base_url": "https://api.z.ai/api/coding/paas/v4", "priority": ?}   // ❌
]
```
第 2 条是错的;若 priority 不当,可能错选。

### `profiles/zhuque/auth.json`
- 第 1 条 zai:`open.bigmodel.cn/...` ✅
- 第 2 条 zai:`api.z.ai/...` ❌(同上)

### `profiles/baihu/auth.json`
- 无 zai 凭据(主 provider=opencode-go,fallback=ollama)

### `~/.hermes/config.yaml`
- `providers.zai.api = https://open.bigmodel.cn/api/coding/paas/v4` ✅
- 注意:profile auth.json 的 credential_pool 会**覆盖** config.yaml 的 provider 默认值

## 修复决策表

| 选项 | 改动 | 风险 | 推荐场景 |
|---|---|---|---|
| A. 改 base_url | 3 处字符串替换 | 极低(纯路径) | 已知修复点 / 立即可用 |
| B. 删 env:GLM_API_KEY 那条 | 删 3 个 credential entry | 低(凭据冗余) | 想统一只用 manual + coding plan |
| C. 暂不改 | 不动 | 中(下次 cron 还可能选错) | 暂未影响 / 观察期 |

**改 profile auth.json = L2 中等 + provider 凭证 = 派青龙 + review_gate**。

## 排查命令

```bash
# 列所有 zai 凭据状态
for p in ~/.hermes/profiles/*/auth.json; do
  echo "=== $p ==="
  python3 -c "
import json
d = json.load(open('$p'))
for c in d.get('credential_pool', {}).get('zai', []):
    print(f\"  id={c.get('id')} label={c.get('label')} priority={c.get('priority')} base_url={c.get('base_url')}\")
"
done

# 测 coding plan endpoint 是否通
source ~/.hermes/.env
python3 -c "
import os, json, urllib.request, time
url = 'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions'
key = os.environ.get('ZHIPUAI_API_KEY', '')
body = json.dumps({'model':'glm-5-turbo','messages':[{'role':'user','content':'ping'}],'max_tokens':16}).encode()
req = urllib.request.Request(url, data=body, headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
t = time.time()
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        print(f'HTTP={r.status} time={round(time.time()-t,2)}s body[:200]={r.read()[:200]!r}')
except urllib.error.HTTPError as e:
    print(f'HTTP_ERR={e.code} time={round(time.time()-t,2)}s body={e.read()[:200]!r}')
"

# 看某个 cron 失败时的实际 endpoint(看 stderr / 日志)
grep -E "Endpoint:|base_url|api.z.ai|open.bigmodel" ~/.hermes/logs/cron/no_agent/<job_id>_*.log | head
```

## 关联

- 诊断触发:`hermes-cron-ops` references/zai-glm-endpoint-trap.md
- 改动流程:派青龙走 `scripts/review_gate.sh`(provider 凭证 = 高后果)
