# Profile Model Diagnostics

> 系统化诊断 Hermes profile 模型/provider 不可用根因。载入条件：profile 报 401/402/403/429/timeout/Broken pipe，或 SOUL.md 描述与 config 不符。
> 2026-07-03 实战：白虎 baihu profile opencode-go API key 过期 → 401 → 降级大象直做 → 更新 key 恢复。

## 排查流程（按顺序，从外到内）

### 1. 读目标 profile config

```bash
cat ~/.hermes/profiles/<name>/config.yaml
```

检查要点：
- `model.default` / `model.provider` — 当前主模型和 provider
- `fallback_model` — 兜底链的定义（正确写法是顶层字段，不是 `model.fallback_provider`）
- SOUL.md（`profiles/<name>/SOUL.md`）是否和 config 描述一致——**常见陷阱**：旧 SOUL 说 default=qwen27b 但 config 已换到 opencode-go

### 2. 读主 config.yaml 的 provider 定义

```python
python3 -c "
import yaml, json
with open('$HOME/.hermes/config.yaml') as f:
    cfg = yaml.safe_load(f)
print(json.dumps(cfg.get('providers',{}), indent=2))
"
```

检查要点：
- `api` URL 是否正确
- `key_env` 变量名拼写是否与 profile config 引用一致
- `models` 下是否有目标 model 定义
- `stale_timeout_seconds` 是否适合预期 context 大小（>40k tokens 时需要 ≥240s）

### 3. 查 git 历史找近期 config 变更

```bash
cd ~/.hermes
git log --all --oneline --diff-filter=M -- profiles/<name>/config.yaml
git log --all --oneline -- profiles/<name>/config.yaml | head -10
```

常见发现：model swap commit（如 qwen27b ↔ deepseek-v4-flash）导致 default 依赖远端 provider 但 key 已过期。

### 4. 检查环境变量

```bash
# 从主 config 读 key_env 名
grep key_env ~/.hermes/config.yaml | grep <provider>

# 检查 root .env
grep "^$KEY_ENV=" ~/.hermes/.env

# 检查 profile .env（可能覆盖 root）
cat ~/.hermes/profiles/<name>/.env 2>/dev/null | head -30
```

四种模式：

| root .env | profile .env | 结果 |
|-----------|-------------|------|
| 有 key | 无此变量或不覆盖 | ✅ 继承 root，正常 |
| 有 key | 也有同名 key | ⚠️ profile 值优先，可能为空/旧 key |
| 无 key | 有 key | ✅ profile 自给自足 |
| 都无 key | 都无 key | ❌ 缺失 |

**2026-07-03 实测**：baihu profile `.env` 无 `OPENCODE_GO_API_KEY`，但 root `.env` 有。hermes 进程启动时从 root `.env` 继承 → baihu 正常。但如果 profile `.env` 定义了该变量为空值 → 覆盖 root 的值 → 401。

### 5. 直接测试 provider API 连通性

```bash
# 从 config.yaml 抄 api URL + key_env
KEY=<从 .env 提取>
curl -s --max-time 30 -X POST <api>/v1/chat/completions \
  -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"<model_name>","messages":[{"role":"user","content":"ping"}],"max_tokens":10}'
```

解读响应：

| HTTP 状态 | 响应内容 | 判断 |
|-----------|---------|------|
| 200 | 正常 JSON（content 可能空） | ✅ API 端到端通 |
| 401 | `{"error":{"type":"AuthError","message":"Invalid API key."}}` | ❌ key 过期 |
| 401 | `{"error":{"code":"401","message":"token expired or incorrect"}}` | ❌ OAuth token 过期 |
| 429 | Rate limit / quota exhausted | ❌ 限流/欠费 |
| 402 | Insufficient balance | ❌ 余额不足 |
| timeout / 连接失败 | — | ❌ 网络/端点不通 |
| 404 | Model not found | ❌ 模型名或 URL 写错 |

**注意**：curl 返回 200 不保证 profile 能工作——某些 provider 对无效 key 返回降级 200。**必须检查 choices 是否正常**。

### 6. 用 hermes CLI 实测

```bash
hermes --profile <name> chat -m "ping" --max-turns 1
```

观察：
- 正常退出 + 有输出 = profile 可用
- 401/402/429 错误 = provider 凭证问题
- 卡住然后 Broken pipe = stale stream timeout（大 context 问题，非认证）
- 无输出但 exit 0 = 模型返回空 content（thinking 类模型已知问题）

### 7. 查历史会话找先例

```bash
session_search(query="<name> 401")
session_search(query="<name> model unavailable")
session_search(query="opencode-go 401")
```

常见发现：key 有周期性到期模式（如 opencode-go 约 30 天有效期）。

### 8. 查 key 过期/恢复时间线

```bash
stat -f "%Sm" ~/.hermes/.env
```

**注意**：`.env` 在 `.gitignore` 中，git log 无迹可循。`stat` 显示最后修改时间，配合 session_search 推断 key 过期窗口。

## 恢复方案

### A. 更新 API Key（推荐）

```bash
sed -i '' 's|^OPENCODE_GO_API_KEY=.*|OPENCODE_GO_API_KEY=<new_key>|' ~/.hermes/.env
hermes --profile <name> chat -m "ping" --max-turns 1
```

**注意**：`.env` 更新后无需重启 gateway——hermes 每次派工是新进程，重新读 .env。

### B. 交换 default/fallback（临时绕开远端 provider）

```yaml
# profiles/<name>/config.yaml
model:
  default: qwen27b          # 切到本地模型
  provider: ollama
fallback_model:
  provider: opencode-go     # 远端作 fallback
  model: deepseek-v4-flash
```

**适用**：key 短期无法续费时临时兜底。缺点是本地模型（如 qwen27b）质量显著低于云端。

### C. 切换至其他已有有效 key 的 provider

```yaml
# 可选：deepseek, openrouter, zai, minimax
model:
  default: deepseek-v4-flash
  provider: deepseek
```

检查对应 key 是否存在：
```bash
grep "^DEEPSEEK_API_KEY=" ~/.hermes/.env  # 长度 ≥ 20 即有效
grep "^OPENROUTER_API_KEY=" ~/.hermes/.env
```

### D. 降级大象直做（收口期间的应急路径）

当 profile 不可用且修复需时间，不阻塞收口：

> 直接在大象（default profile）完成审查 + review_gate + commit，用大象可用的模型。profile 的修复后续单独处理。
> 
> **2026-07-03 实战**：白虎 opencode-go API key 过期，降级 3-batch 大象直做，30 分钟全部收口。

详见 `pending-tree-rollup/SKILL.md` §14。

## Pitfalls

1. **curl 200 ≠ key 有效**：部分 provider（openrouter 等）对无效 key 返回降级 200。始终检查 response choices。
2. **SOUL.md 和 config.yaml 不同步**：模型交换后忘记更新 SOUL，后续排查误判。
3. **profile .env 会覆盖 root .env**：若 profile .env 定义同名 key 但值为空/过期，hermes 用 profile 值而不是 root 值。
4. **key 有周期性到期**：opencode-go ~30天有效期。建议加入 cron-heal-watcher 巡检或设日历提醒。
5. **hermes --profile chat 成功 ≠ cron 也成功**：cron 运行时 `HOME` 被改写为 profile home 目录，`Path.home()` 解析出错。需在 wrapper 中 export 所需 env。
6. **401 来自 tcp force close ≠ auth**：stale stream timeout 后 Hermes 主动 kill TCP 连接，下游的 `Broken pipe` 是副产物（2026-06-30 实战，commit `141dda72b`）。
7. **Profile config 在 .gitignore 中**：config.yaml 无法 commit 保留历史，改前建议手动备份。
