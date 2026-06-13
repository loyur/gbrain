# cron-heal-watcher — Codex CLI Auth Blocked

> 2026-06-13 21:07 CST cron-heal-watcher 巡检发现 `tushare-ths-member-weekly` (GBK decode error)，Fix Brief 已起草但 Codex CLI 认证失败。

## 背景

Cron-heal-watcher（玄武，每6h）发现异常时，按流程应调用 Codex CLI 修复。本次发现 `tushare-ths-member-weekly` 的 `last_status=error`，报错 `'utf-8' codec can't decode byte 0xbc...`（GBK 编码文件被 Python 以 UTF-8 读取）。

Fix Brief 已存在于 `~/.hermes/cron/fix_briefs/tushare-gbk-fix.md`，但从未被执行。

## Codex CLI 认证诊断

### 环境

| 配置 | 值 |
|------|-----|
| Codex CLI 版本 | v0.139.0 |
| `openai_base_url` | `http://127.0.0.1:8787/v1`（headroom proxy） |
| `CODEX_API_KEY` | 已设，16 字符，前缀 `codex-ap` |
| `OPENAI_API_KEY` | **空**（headroom proxy 需要的 key） |
| headroom proxy | 运行中，`/opt/homebrew/bin/headroom proxy --host 127.0.0.1 --port 8787` |
| headroom 后端 | Cloudflare relay（`cf-ray`、`server: cloudflare`） |

### 故障路径

#### 路径 A：Codex → headroom proxy (8787)

Codex CLI 配置了 `openai_base_url = http://127.0.0.1:8787/v1`，代理期望 `Authorization: Bearer <OPENA...>`。但 `OPENAI_API_KEY` 为空，`CODEX_API_KEY` 也不匹配 headroom 可接受的 key。

返回：`401 Unauthorized — Missing bearer authentication`

#### 路径 B：Codex → 直连 api.openai.com

即使不通过 headroom proxy（覆写 `openai_base_url=""`），Codex CLI 使用 `CODEX_API_KEY` 直连 OpenAI 的 Responses API 端点（`wss://api.openai.com/v1/responses`）。

但 `CODEX_API_KEY` 已过期/无效：

```
Incorrect API key provided: codex-ap****rver
```

## 已知可用的 key

| Env Var | 状态 | 说明 |
|---------|------|------|
| `CODEX_API_KEY` | ❌ 过期 | 前缀 `codex-ap`，直连 OpenAI 401 |
| `OPENAI_API_KEY` | ❌ 为空 | headroom proxy 需要的 key |
| Hermes 各 provider 的 key | 通过各自 env var | 但 Codex CLI 不使用这些 |

## 影响

- cron-heal-watcher 通过 Codex 修复的错误**无法自动修复**
- `tushare-ths-member-weekly` 的 GBK decode 问题持续
- 需要用户手动刷新 `CODEX_API_KEY` 或配置 `OPENAI_API_KEY` 后，重新调用 Codex 执行 Fix Brief

## 恢复步骤（人工执行）

```bash
# 方案一：刷新 CODEX_API_KEY（优先）
# 在 OpenAI 平台生成新 key，然后：
export CODEX_API_KEY=$(cat ~/.hermes/secret_never_committed/codex_key 2>/dev/null || echo "***")
codex exec -C /Users/loyuruan/.hermes/skills/SupremeFormless < ~/.hermes/cron/fix_briefs/tushare-gbk-fix.md

# 方案二：设置 OPENAI_API_KEY 使 headroom proxy 通过
export OPENAI_API_KEY="<正确的 key>"
codex exec -C /Users/loyuruan/.hermes/skills/SupremeFormless < ~/.hermes/cron/fix_briefs/tushare-gbk-fix.md
```

## Codex CLI v0.139.0 正确调用方式

注意：`--sandbox` 和 `--ask-for-approval` **不存在于 v0.139.0**。正确的用法：

```bash
# 读取 stdin 作为 prompt
codex exec < fix_brief.md

# 或直接传 prompt 参数
codex exec "你的指令"

# 配置覆写
codex exec -c model="gpt-5.5" -c 'sandbox_permissions=["disk-full-read-access"]' < fix_brief.md
```

sandbox 通过 `-c sandbox_permissions=...` 配置，不是独立 flag。
