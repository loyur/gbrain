# Z.AI / 智谱 GLM Endpoint 错配诊断陷阱（2026-06-23 实战）

## 核心事实

`zai` provider 在 Hermes 配置里有 **3 套并存但互不兼容**的 endpoint / 账户体系。**coding plan token 走错 endpoint 会被识别为"无订阅"账户,报 1113 "余额不足"**(误导性错误信息,实际不是配额问题)。

| Endpoint | 平台 | 适用 key | 错误 1113 含义 |
|---|---|---|---|
| `https://open.bigmodel.cn/api/coding/paas/v4` | 智谱官方 coding plan | coding plan token(GLM_API_KEY / ZHIPUAI_API_KEY) | key 没绑 coding plan |
| `https://open.bigmodel.cn/api/paas/v4` | 智谱官方按量付费 | 普通 API key | 余额真不足 |
| `https://api.z.ai/api/coding/paas/v4` | z.ai 国际版 / 独立平台 | z.ai 独立账户 | key 不属于该平台 |

**关键**:`coding/paas/v4`(有 `/coding/` 段)≠ `paas/v4`(没 `/coding/` 段)。一字之差,行为完全不同。

## 6-23 真实失败链

```
20:30 cron 97ed15dc → daily_info_daily_cron.py
  → _run_structure_audit 调用 zai/glm-4.7
  → call_llm 选 credential_pool 中 priority=0 的 zai 凭据
  → 命中 profiles/qinglong/auth.json 里 env:GLM_API_KEY 那条
  → base_url=https://api.z.ai/api/coding/paas/v4
  → 实际响应:HTTP 429 / 1113 "余额不足"(被识别为无 z.ai 订阅)
  → client 把 429 当可重试,4 次 × 3 调用 = 12 次 retry
  → 整体 timeout 上抛
  → fallback chain 没机会切到 deepseek
  → 飞书告警 "provider timeout. Fallback chain exhausted"
```

## 已知不一致清单(2026-06-23 扫描结果)

**3 处 `api.z.ai/api/coding/paas/v4` 应改为 `open.bigmodel.cn/api/coding/paas/v4`**:

| 文件 | entry id | 当前 | 应改 |
|---|---|---|---|
| `~/.hermes/profiles/qinglong/auth.json` | `b08095` (label `GLM_API_KEY`, source `env:GLM_API_KEY`) | `api.z.ai/...` | `open.bigmodel.cn/...` |
| `~/.hermes/profiles/xuanwu/auth.json` | 第 2 条 zai(`9d86fb58...` fingerprint) | `api.z.ai/...` | `open.bigmodel.cn/...` |
| `~/.hermes/profiles/zhuque/auth.json` | 第 2 条 zai(`9d86fb58...` fingerprint) | `api.z.ai/...` | `open.bigmodel.cn/...` |

**正确配置(对照组)**:
- `~/.hermes/config.yaml` zai provider:`open.bigmodel.cn/api/coding/paas/v4` ✅
- `~/.hermes/profiles/xuanwu/auth.json` 第 1 条 zai(`zcode-coding-plan` manual):`open.bigmodel.cn/...` ✅
- `~/.hermes/profiles/zhuque/auth.json` 第 1 条 zai:`open.bigmodel.cn/...` ✅

## 诊断步骤(cron 报 zai timeout 时按此序查)

1. **先看 cron output 日志末尾**,确认是 `zai/glm-X` 还是别的 provider:
   ```bash
   tail -50 ~/.hermes/logs/cron/no_agent/<job_id>_*.log
   tail -30 ~/.hermes/cron/output/<job_id>/<日期>_<时间>.md
   ```
   - 如果看到 `zai transient error / TimeoutError / 1113 / "余额不足"` → 本陷阱

2. **看 credential_pool 当前生效的 zai 凭据**(按 profile):
   ```bash
   cat ~/.hermes/profiles/<profile>/auth.json | python3 -c "import sys,json; d=json.load(sys.stdin); print(json.dumps(d['credential_pool'].get('zai',[]), indent=2, ensure_ascii=False))"
   ```

3. **不要只看 curl 通不通** —— 要看 endpoint 是不是 `coding/paas/v4`:
   ```bash
   # 正确测法
   curl -sS -X POST 'https://open.bigmodel.cn/api/coding/paas/v4/chat/completions' \
     -H "Authorization: Bearer $ZHIPUAI_API_KEY" \
     -H 'Content-Type: application/json' \
     -d '{"model":"glm-4.7","messages":[{"role":"user","content":"ping"}],"max_tokens":16}'
   # → HTTP 200 + 正常 content 才算通
   ```
   - 用 `/api/paas/v4`(没 `/coding/`)测 coding plan key → 必报 1113 "余额不足"(误导)
   - 用 `api.z.ai/...` 测 coding plan key → 报 1113 或 1305 "service overloaded"

4. **如果 endpoint 错配** → 改 profile auth.json 的 base_url(改配置 = L2 + provider 凭证 = 青龙 + review_gate,大象不直接改)

## 反模式(不要做)

- ❌ 看到 1113 "余额不足" 就当配额耗尽 → 误诊根源,主公已 6-23 纠正过
- ❌ 用 `/api/paas/v4` 端点 curl 测 coding plan → 永远拿到误导性 1113
- ❌ 凭 `api.z.ai` 域名就判断是同一家 → z.ai 是 zhipu 旗下但账户/token 体系独立
- ❌ 大象直接改 profile auth.json → 配置改动 = 派青龙走 review_gate
- ❌ 不查 credential_pool 优先级就改 main config.yaml → profile 内 entry 可能覆盖

## 修复选项(主公决策)

- **A. 改 base_url(最小改动)**:3 处全改为 `open.bigmodel.cn/api/coding/paas/v4`
- **B. 删 env:GLM_API_KEY 那条**:逼所有调用走 manual + open.bigmodel.cn 的 zcode-coding-plan 凭据
- **C. 暂不改**:cron 自然跑过(已知 coding plan 本身工作),等下次复发再处理

## 关联

- 主 config: `~/.hermes/config.yaml` zai provider 块
- Profile auth: `~/.hermes/profiles/<name>/auth.json` credential_pool.zai[]
- 失败 cron 例:`97ed15dc-c3c7-4617-84ed-433c7228e8aa`(每日信息汇总 20:30)
- 类似踩坑:`hermes-config-mgmt` references/zai-glm-provider-endpoints.md
