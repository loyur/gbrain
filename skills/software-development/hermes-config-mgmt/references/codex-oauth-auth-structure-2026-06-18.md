# Codex OAuth Auth Structure & Recovery (2026-06-18)

## Auth.json 结构差异（关键认知）

```json
{
  "providers": {
    "openai-codex": {              // ← SINGLETON：真正的 OAuth 凭证（_read_codex_tokens 读这里）
      "tokens": {
        "access_token": "eyJhbG...",
        "refresh_token": "rt.1.A..."
      },
      "last_refresh": "2026-06-18T...",
      "auth_mode": "chatgpt"
    }
  },
  "credential_pool": {
    "openai-codex": [              // ← POOL：runtime 从 pool 选凭证（二线源）
      {
        "id": "85e1cc",
        "label": "openai-codex-oauth-1",
        "auth_type": "oauth",
        "source": "manual:device_code",
        "access_token": "eyJhbG...",
        "refresh_token": "rt.1.A..."
      }
    ]
  }
}
```

**关键差异**：

| 位置 | 谁读 | 用途 | 初始状态 |
|------|------|------|---------|
| `providers.openai-codex.tokens` | `_read_codex_tokens()` → 主链路 | 主要凭证（singleton） | **必须存在**，否则 Primary auth failed |
| `credential_pool.openai-codex[]` | `_sync_codex_pool_entries()` → 辅助链路 | 备份/多账号池 | 可选（有更好） |

**诊断陷阱**：`_read_codex_tokens` 只读 `providers.openai-codex.tokens`。如果 auth.json 只有 `credential_pool.openai-codex` 而**没有顶层 `providers.openai-codex` 块**，则：

```
hermes auth list           → ✅ 显示 credential (openai-codex-oauth-1)
hermes auth status openai-codex → ❌ "logged out"
hermes --profile zhuque chat   → ❌ "Primary auth failed"
```

## `hermes auth status` 和 `hermes auth list` 的区别

| 命令 | 读什么 | 判断"登录"的依据 |
|------|--------|-----------------|
| `hermes auth list` | `credential_pool.*` | 只要有 credential 条目就显示 |
| `hermes auth status <provider>` | `providers.<provider>.tokens` | **只有 tokens 存在**才算 logged_in |

**必须同时满足两个条件才算 Codex OAuth 可用**：
- `hermes auth list | grep openai-codex` → 有条目
- `hermes auth status openai-codex` → **不显示 "logged out"**

## 恢复路径（3 选 1）

### A. 从 Codex CLI 导入（推荐，最快）

```bash
# 前提：~/.codex/auth.json 中有有效 tokens
# Hermes 启动时自动调 _import_codex_cli_tokens()，但仅在特定条件下触发
# 手动触发：
~/.hermes/venvs/hermes-runtime/bin/python3 << 'PYEOF'
import sys, os
sys.path.insert(0, "/Users/loyuruan/hermes-agent")
os.environ.setdefault("HERMES_HOME", str(os.path.expanduser("~/.hermes")))
from hermes_cli.auth import _import_codex_cli_tokens, _save_codex_tokens
tokens = _import_codex_cli_tokens()
if tokens:
    _save_codex_tokens(tokens)
    print("✅ Imported from Codex CLI")
else:
    print("⚠️ CLI tokens expired or missing, try method B")
PYEOF
```

### B. 直接调 device code 登录（推荐，主公手动，最可靠）

```bash
~/.hermes/venvs/hermes-runtime/bin/python3 << 'PYEOF'
import sys, os
sys.path.insert(0, "/Users/loyuruan/hermes-agent")
os.environ.setdefault("HERMES_HOME", str(os.path.expanduser("~/.hermes")))
from hermes_cli.auth import _codex_device_code_login, _save_codex_tokens
# 这会打印 user_code + URL，需要在浏览器操作
creds = _codex_device_code_login()
_save_codex_tokens(creds["tokens"], creds.get("last_refresh"))
print("✅ Tokens saved to providers.openai-codex.tokens")
PYEOF
```

**Device code 登录用户操作**：
1. 浏览器访问 `https://auth.openai.com/codex/device`
2. 输入打印的 user_code（大写字母+数字）
3. 在 OpenAI 登录页完成授权
4. 脚本自动 poll 直到拿到 token
5. token 保存到 `providers.openai-codex.tokens`

### C. `hermes setup` model setup flow（不推荐——太慢、交互式）

`_model_flow_openai_codex` 在 `hermes_cli/model_setup_flows.py:353` 可用，但依赖交互式 wizard。

## `hermes auth add openai-codex --type oauth` 的坑

**这个命令未实现！** （2026-06-18 实测）

```
$ hermes auth add openai-codex --type oauth --no-browser
`hermes auth add custom:openai-codex` is not implemented for auth type oauth yet.
```

`openai-codex` 是 `custom:` 前缀 provider，`auth add` 的 OAuth 类型对 custom provider **还没实现**。只能用上面的 A/B 方法恢复。

## `hermes auth logout openai-codex` 的副作用

**这个命令会从 credential_pool 删除所有 openai-codex 条目！** （2026-06-18 实测）

```bash
# 执行前：
hermes auth list | grep openai-codex  # 1 credentials
# 执行：
hermes auth logout openai-codex        # "Logged out of OpenAI Codex."
# 执行后：
hermes auth list | grep openai-codex  # 0 credentials (!!)
```

执行后需要重新跑 device code 登录（方法 B）才能恢复。

## 验证恢复成功

```bash
# 1. 检查 auth.json 结构
python3 -c "
import json
d=json.load(open('/Users/loyuruan/.hermes/auth.json'))
state=d.get('providers',{}).get('openai-codex',{})
tokens=state.get('tokens',{})
print(f'providers.openai-codex: {bool(state)}')
print(f'  access_token: {bool(tokens.get(\"access_token\"))}')
print(f'  refresh_token: {bool(tokens.get(\"refresh_token\"))}')
print(f'  auth_mode: {state.get(\"auth_mode\")}')
pool=d.get('credential_pool',{}).get('openai-codex',[])
print(f'credential_pool.openai-codex: {len(pool)} entries')
for c in pool:
    print(f'  {c.get(\"label\")}: at={bool(c.get(\"access_token\"))} rt={bool(c.get(\"refresh_token\"))}')"

# 2. 验证 auth status
hermes auth status openai-codex  # 不应显示 "logged out"

# 3. 验证连通性
hermes --profile zhuque chat -q "ping" --yolo --cli -Q  # 成功返回 OK
```
