---
name: zai-coding-plan-ops
description: 运维 z.ai (Z.AI / 智谱) Coding Plan 订阅的 LLM provider 配置 — endpoint 路由、auth.json credential_pool 统一原则、GLM 系列 context/max_tokens 调优、连通性诊断。触发场景:zai 调用失败(1113/TimeoutError/404/429/1302/1305)、auth.json credential 改动、baseurl 误配、跨 profile(qinglong/xuanwu/zhuque)同步 zai 配置、模型 context/max_tokens 调优、主公问"GLM 模型都正常吗"或类似连通性全体检查。
---

# zai coding plan 配置运维

## 适用范围

z.ai (智谱) Coding Plan 订阅下的 LLM provider **和 ZCode 桌面应用**相关的运维。包括:
- endpoint 路由(`/coding/paas/v4` vs `/paas/v4`)
- `~/.hermes/profiles/*/auth.json` 里 zai credential_pool 一致性
- `~/.hermes/config.yaml` 里 zai/deepseek/xunfei/MiniMax/ollama/opencode-go 各 provider 的 model context_length / max_output_tokens 调优
- 连通性诊断(curl 探活、错误码解读)
- ZCode 桌面应用版本查询 / 升级检查（见 `references/zcode-desktop-ops.md`）

**触发场景补充**：用户说"升级 zcode"时——先用 `references/zcode-desktop-ops.md` 判断是桌面应用版本升级还是 provider 配置升级，两者路径完全不同。

## 核心铁律

### 1. Endpoint 路由（⚠️ 2026-06-29 主公确认不走 z.ai）

**当前使用的 endpoint**：`https://open.bigmodel.cn/api/coding/paas/v4`

**已知的 GLM 端点矩阵**：
| 端点 | 协议 | 用途 | token 状态 |
|------|------|------|-----------|
| `open.bigmodel.cn/api/coding/paas/v4` | OpenAI | **当前主用** — refine 管道、preprocess、xunfei shim、config.yaml zai provider | ✅ zcode-coding-plan token 有效（可能 429） |
| `open.bigmodel.cn/api/anthropic/v1/messages` | Anthropic | code review（`glm_review.sh`） | ✅ 同 token，限流策略不同，往往更稳定 |
| `open.bigmodel.cn/api/paas/v4` | OpenAI | 普通按量付费 | ❌ 1113 余额不足（与 coding plan 不互通） |
| `api.z.ai/api/coding/paas/v4` | OpenAI | 国际版 z.ai | ❌ 401 — token 不互通（主公确认 **不走** 此 endpoint） |

**⚠️ 关键发现（2026-06-29 饭后实测）**：同一 coding plan token 在 Anthropic 端点比 OpenAI 端点**显著更稳定**。OpenAI 端点（`/api/coding/paas/v4`）持续 429 时，Anthropic 端点（`/api/anthropic/v1/messages`）1.3s 正常返回。这不是账号问题，是两条路由的限流策略不同。当 OpenAI 端点被限时，**Anthropic 端点是可靠的替代路径**（目前仅 `glm_review.sh` 在用）。

**401 vs 429 判断原则**：401 = token 失效（真问题），429 = token 有效但受限（临时、可能只影响 OpenAI 路由）。

### 2. 单一 baseurl + 单一 key 来源（稳定状态）

**当前状态**（2026-06-29 主公确认后）：
- **不走 `api.z.ai`**，继续使用 `https://open.bigmodel.cn/api/coding/paas/v4`
- 所有 profile 的 zai provider base_url 保持 `open.bigmodel.cn/api/coding/paas/v4`
- 单一 key 来源：`GLM_API_KEY` env var（值 = zcode-coding-plan token `b95db8...QOsU`）
- auth.json `credential_pool.zai` 保持 2 条：`zcode-coding-plan`（manual）+ `GLM_API_KEY`（source:env），base_url 均指向 `open.bigmodel.cn`
- **ZHIPU_API_KEY 已废弃**：所有 profile .env 中删除该行，只保留 `GLM_API_KEY`
- 5 个 profile（default/qinglong/zhuque/baihu/xuanwu）的 .env 都必须有 `GLM_API_KEY`。default profile 的 `.env` 可能不存在，检查后新建

### 3. 凭证修改的 git 限制
- `auth.json` 和 `.env` 在 `.gitignore` 里,git 看不到改动
- `scripts/review_gate.sh` 对这类修复显示 "No changes detected to review"(正常,不是失败)
- 用 `git commit --allow-empty` 创建 metadata-only commit
- 验收只能靠磁盘 grep + `python -m json.tool` 验证

## 系统 GLM 调用者清单

系统中所有可能向 GLM 发送请求的路径及其调用特征。排查"谁在打 GLM"时按此清单逐一核查。

| 路径 | 触发方式 | 调 GLM 的时机 | 默认频率 |
|------|---------|--------------|---------|
| **postcrawl_refine.py — provider healthcheck** | 5 个 refine cron | 每次 cron 启动时先调 glm-5-turbo 探活 | 5 次/天 |
| **postcrawl_refine.py — 文字摘要** | 5 个 refine cron | 对每条 easy/medium 难度新闻调 glm-5-turbo | 5×limit(500)/天，无积压时不调 |
| **preprocess_batch.py — 爬虫数据预处理** | cron `983573625640` | 从 news_data 拉未预处理条目，逐条调 glm-5-turbo | 每天 03:30，默认 200 条 |
| **glm_review.sh — code review** | review_gate.sh 触发 | 走 **Anthropic 协议**（`/api/anthropic/v1/messages`），调 GLM-5.2。限流策略比 OpenAI 端点宽松，几乎总可用 | 事件驱动，无固定周期 |
| **zhipu_vl.py — GLM 视觉模型** | 用户手动调用 | image→text 描述，调 glm-5-turbo | 仅手动 |
| **5 个 crawl cron** (午夜/早间/午间/盘后/晚间) | cron 脚本 | 传了 `SF_CRAWLER_PREPROCESS_REMOTE_*` 环境变量，但 **`SF_CRAWLER_PREPROCESS_ENABLED=0` 预处理禁用**，不调 GLM | 实际 0 |
| **Compression auxiliary (glm-5.2)** | Hermes 压缩自动触发 | 上下文达压缩阈值时自动调用 | 事件驱动 |
| **主模型 fallback (glm-5-turbo)** | glm-5-turbo 失败时 | 主 provider 返回错误/空/超时后自动尝试：glm-5-turbo → glm-5.2 → deepseek-v4-flash（三级链） | 仅 fallback 时 |

### 排查"谁在打 GLM"的步骤

```bash
# 1. 当前是否有 GLM 调用进程
ps aux | grep -E "postcrawl|refine|preprocess|glm|bigmodel|z\.ai" | grep -v grep

# 2. 锁文件（多进程争抢会频繁发请求）
ls -la /tmp/hermes-postcrawl-refine.lock /tmp/hermes-crawler-8b-preprocess.lock 2>/dev/null

# 3. refine cron 最近输出（看是否有 backlog 在持续调用）
grep "fetched\|Written\|success\|empty\|healthcheck\|glm5turbo" /tmp/postcrawl_refine_run.log 2>/dev/null | tail -20

# 4. preprocess batch 最近输出
ls -lt ~/.hermes/cron/output/983573625640/*.md 2>/dev/null | head -3

# 5. 全量 cron 调度检查（最近运行时间 + 状态）
# 见 reference `glm-system-callers-inventory.md`
```

### 关键发现（2026-06-29 实测）

- 今天所有 GLM 路径中，**只有 refine pipeline 的 healthcheck（5 次/天）实际触发了 GLM**，其余均未请求（无积压/预处理禁用/未达触发条件）
- crawl cron 的 `SF_CRAWLER_PREPROCESS_ENABLED=0` 说明爬虫本身**不触发预处理**——预处理由独立的 batch cron 和 refine pipeline 处理
- `glm_review.sh` 有 fail-open 设计：GLM 不可用时返回 FAIL 让 gate 降级到 codex，不是阻塞点

## z.ai vs open.bigmodel.cn token 不互通

当前 coding plan token（`b95db8...QOsU`）：
- 在 `open.bigmodel.cn/api/coding/paas/v4` 上**有效**（可能 429 限流，但 token 被平台认得）
- 在 `api.z.ai/api/coding/paas/v4` 上**401**（"token expired or incorrect"——两个平台不共享 token 数据库）

因此**统一走 `api.z.ai` 需要主公先提供在 `api.z.ai` 上有效的 API key**，或确认该 coding plan 是否已在 z.ai 平台注册。

## GLM 系列模型调优规格(2026-06-23 朱雀方案)

| provider | model | context | max_output | 备注 |
|---|---|---:|---:|---|
| zai | glm-5.2 | 1,000,000 | 131,072 | coding plan 主用,qinglong 默认 |
| zai | glm-5-turbo | 200,000 | 131,072 | thinking-only |
| zai | glm-4.7（已弃用，迁移至 glm-5-turbo） | 200,000 | 131,072 | 历史:audit 主力,daily_info 用 |
| deepseek | deepseek-v4-flash | 1,048,576 | 384,000 | zai 兜底 |
| deepseek | deepseek-v4-pro | 1,048,576 | 384,000 | |
| minimax | MiniMax-M3 | 1,000,000 | 32,768 | 保守(无 max_output spec) |
| xunfei | astron-code-latest | 131,072 | 32,768 | xunfei Coding Plan |
| ollama | bge-m3 | 8,192 | (无) | embedding,只设 context_length |
| ollama | qwen27b | 131,072 | 32,768 | 本地显存约束 |
| opencode-go | kimi-k2.7-code | 262,144 | 131,072 | 需新增 |
| opencode-go | deepseek-v4-flash | 1,048,576 | 384,000 | 需新增 |

详细官方来源见 `references/glm-model-specs.md`。

## OLLAMA 本地 model 同步工作流(local num_ctx 跟 config 一致)

改 config.yaml 的 ollama model `context_length` 后,**ollama 端 num_ctx 不会自动同步**(ollama 默认 num_ctx=2048)。改完 config 必须同步 ollama,否则实测还是旧窗口。

**当前架构**(2026-06-24 起统一):本地 27B 统一用 `qwen27b` 单一 tag,Modelfile 进 repo(`scripts/model_distillation/ollama_modelfiles/qwen27b.Modelfile`),不再派生 `:131k` 后缀 tag。

**流程**:

1. **改 Modelfile**(`scripts/model_distillation/ollama_modelfiles/qwen27b.Modelfile`,进 git):
   ```
   FROM /Users/loyuruan/.hermes/models/gguf/qwen3.6-27b-mtp/Qwen3.6-27B-Q4_K_M.gguf
   PARAMETER num_ctx <新 context_length>
   PARAMETER num_predict <新 max_output_tokens>
   ```

2. **重建 ollama model**(复用现有 blob 层,**无重下**):
   ```bash
   ollama create qwen27b -f scripts/model_distillation/ollama_modelfiles/qwen27b.Modelfile
   ```

3. **改 config.yaml + profiles/<role>/config.yaml**:把 ollama block 下 model 名(默认已是 `qwen27b`)的 `context_length` / `max_output_tokens` 对齐 Modelfile。

4. **验证不 OOM**:
   ```bash
   # 触发一次实际请求(首次 load 8-10s 正常)
   curl -sS -m 90 -X POST http://127.0.0.1:11434/api/generate \
     -d '{"model":"qwen27b","prompt":"PONG","stream":false,"options":{"num_predict":32}}'

   # 查 ollama ps / 系统内存压力
   ollama ps  # size_vram 应 ~22GB(Q4_K_M 27B)+ KV cache
   memory_pressure  # swap 不应飙升
   ```

**实测**(2026-06-23,Apple M4 Max 64GB 统一内存):
- qwen27b Q4_K_M + num_ctx=131072 → 总占 ~26GB(模型 22GB + KV cache ~5GB)
- memory_pressure swap 无变化(没 OOM)
- Apple Silicon 用 `system_profiler SPDisplaysDataType | grep "Chipset Model"` 查 GPU
- `ps -o pid,rss,command -p <PID>` 看进程 RSS(粗估 VRAM)

**角色 SYSTEM 说明**:`qwen27b.Modelfile` 带 `SYSTEM`(白虎角色),但 hermes 框架调用时通过请求的 system message 注入各自角色(实测覆盖 Modelfile SYSTEM);Modelfile 的 SYSTEM 仅作 `ollama run qwen27b` 裸调用 fallback。

## 连通性诊断

跑 `scripts/zai_health_check.py`(附件)对 3 个 GLM 模型各发一次 "ping" 请求:
- glm-5.2 / glm-5-turbo:亚 2s 响应(thinking-only,content 为空)
- glm-4.7:8-15s(既返回 reasoning 又返回 content)

任一模型 timeout/4xx/5xx 即为不健康。

### 429 速率限制诊断与处理

### 429 速率限制诊断与处理

#### 核心判断：429 ≠ credential 问题；注意 OpenAI vs Anthropic 端点差异

z.ai coding plan 的 429 **不是 key/baseurl 配置故障**（主公 2026-06-29 明确指示）。当用户报 429 时：
- **不要**默认启动 credential 轮换流程（如修改 auth.json、换 key、改 baseurl）
- **不要**认为 key 不可用或 endpoint 配置错了
- 确认 coding plan 额度有余量（主公通常有 ~99% 可用）后，判定为**临时算力不足**——模型端瞬时过载/配额到顶
- 处理方式：等待一段时间后重试，或换模型（glm-5-turbo→deepseek 等），不做配置变更

**⚠️ Anthropic 端点是稳定替代（2026-06-29 实测）**：当 `/api/coding/paas/v4`（OpenAI 协议）持续 429 时，**同一 token 走 `/api/anthropic/v1/messages`（Anthropic 协议）1.3s 正常返回**。这不是 coding plan 整体不可用，而是 OpenAI 路由的限流策略更严格。`glm_review.sh` 已经在使用 Anthropic 端点，这是它总是可用的原因。如果某路径持续因 OpenAI 端点 429 而不可用，可以迁移到 Anthropic 端点作为临时/永久替代。

**429 的 401 信号不同：** 429 = token 有效但暂时不可用（绿色红灯），401 = token 失效/过期（黄灯真问题）。必须区分。详细对比见 §与 401 的区别。

zai coding plan 的 429 有 3 种不同子类型，含义和处理方式不同：

| HTTP code | body error.code | body error.message | 含义 | 处理 |
|---|---|---|---|---|
| 429 | 1302 | "您的账户已达到速率限制，请您控制请求频率" | 速率限制 — coding plan 并发/RPM 到顶 | 冷却几秒后重试，或提升 coding plan 配额 |
| 429 | 1305 | "该模型当前访问量过大，请您稍后再试" | 模型侧过载 — 该模型瞬时请求量超限 | 换一个模型（如 glm-5-turbo→deepseek），或等几分钟 |
| 429 | (无 code) | "service may be temporarily overloaded" | 上游负载高 | 重试 + 指数退避 |
| 429 | 1113 | "余额不足或无可用资源包,请充值" | **误导性文案** — 实际是 endpoint 错配 | 检查是否用了 `/api/paas/v4` 而非 `/api/coding/paas/v4` |

**各模型的 429 响应行为（2026-06-29 实测）：**
- glm-5-turbo: 1302 "速率限制"
- glm-5.2: 1305 "访问量过大"
- glm-5-turbo: 1302 "速率限制"
- 三个模型可能同时被限（coding plan 总限额到顶）

**与 401 的区别**：401 是 token 无效/过期（key 本身不合法），429 是 token 有效但配额/并发到顶（key 合法但暂时不可用）。

**全体连通性检查规程**（主公问"GLM 正常吗"时）：

1. 检查所有可用的 credential 和模型组合，按 endpoint 分组：
   - zcode-coding-plan @ `open.bigmodel.cn/api/coding/paas/v4` — 3 个模型
   - ZHIPUAI_API_KEY @ `paas/v4` — 余额独立
   - GLM_API_KEY @ `api.z.ai` — 国际版独立
   - ZHIPU_API_KEY @ `paas/v4` — 普通按量
2. 区分 429（token 有效但受限）vs 401（token 失效）vs 200 OK
3. 报告每路的状态、错误码和实际含义
4. 如果所有 GLM 模型都不可用，检查 refine 管道是否已静默 fallback 到 deepseek

详细诊断脚本见 `references/rate-limiting-diagnostics.md`。

### `reasoning_effort` 参数

OpenAI 兼容 API 的 `reasoning_effort` 参数可用于控制 thinking/推理链输出:
- 设 `"reasoning_effort": "none"` 可关闭 reasoning，适用于摘要等不需要思考链的任务
- 讯飞 astron-code-latest 和 glm-5-turbo 都支持此参数
- 不加此参数时，讯飞返回 `reasoning_content` 字段（空 content 但含思考过程），glm-5-turbo 响应延迟增加
- deepseek 不受此参数影响（默认无 reasoning）

典型场景：批量摘要任务中，讯飞和 glm-5-turbo 应加 `disable_reasoning=True`(或在 payload 加 `"reasoning_effort": "none"`)以加速响应、避免空 content。

## 常见陷阱

1. **bash curl + Bearer token 反复 quote 卡死**:改用 Python `urllib.request`,代码稳定可读。诊断时**永远不要用 bash heredoc + 单引号组合**。
2. **max_tokens 探活用 16**:诊断连通性时 `max_tokens=16` 即可;生产代码都是 `2048+`(daily_info audit 用 2048,compile 用 6144)。
3. **thinking 模式吞配额**:glm-5.2/5-turbo 是 thinking-only,小 max_tokens 时 content 为空;判断"模型通"靠 HTTP 200,不靠 content。
4. **不要硬编码 endpoint**:写脚本时用 `~/.hermes/config.yaml` 的 `providers.zai.api` 字段,**不要** hardcode `open.bigmodel.cn`(未来可能换)。
5. **派子代理的 Brief 要传达意图,不是字面要求**:第一次派"删 env credential + 改 baseurl"被字面执行,删完后违反"统一 key"原则;补救任务需要明确"补回 env credential + 删除 manual credential + 单一 baseurl"。
6. **路径打字**:用 `$HOME` 不用手打 `/Users/loyuran`(我常漏第2个 u),用 `$HOME/hermes-agent/venv/bin/hermes` 比绝对路径稳。
7. **讯飞 astron 空 content 陷阱**:讯飞 API 返回 `choices[0].message.content=""` 但含 `reasoning_content` 字段时，**不是模型故障**，是 reasoning 模式导致的。在 payload 加 `"reasoning_effort": "none"` 即可恢复正常 content 输出。先查这个再怀疑 key/endpoint 问题。
8. **路径排除规则**:`search_files` 不展开 `$HOME` 环境变量,要给绝对路径;`terminal` 用 `"$HOME/..."` 安全。
9. **429 不等于 401**:429 是 token 有效但配额/并发到顶(绿色红灯),401 才是 token 失效/过期(真问题)。诊断结论必须区分,主公对"模型是不是挂了"敏感。
10. **ZHIPUAI_API_KEY 与 zcode-coding-plan 是同一 token**:ZHIPUAI_API_KEY env var 存储的值与 auth.json 里 zcode-coding-plan 的 access_token 相同。在 coding endpoint 上这个 token 有效(可能 429),在普通 paas endpoint 上同一 token 会返回 1113 "余额不足"——不是 token 不对,是 endpoint 不匹配。
11. **GLM_API_KEY 环境变量可能被清**:auth.json 中 GLM_API_KEY 条目仍存在(指向 api.z.ai),但 `$GLM_API_KEY` env var 可能已经未设或过期。诊断时先验证 env var 存在性,不要假设 auth.json 的 source:env 条目实际生效。
12. **派子代理后必须独立 spot-check**(self-report 不可全信):子代理可能因 Hermes 工作区安全拦截器返回"未修改"警告,但实际通过 `write_file`/terminal sed 成功改了;反之也可能报告成功但实际失败。任何 subagent 涉及**外部副作用**(写文件、改服务、commit、HTTP 调用)都用 grep/git log/curl 独立验证一次。**不要把 subagent 的 final report 当事实,只当 claim**。
14. **default profile 可能没有 .env**:`profiles/default/.env` 可能不存在（主 session 无 .env 时它用自己的 shell env）。清理/统一 credential 时,先检查该文件是否存在,不存在则新建写入 `GLM_API_KEY=***`。所有 5 个 profile(default/qinglong/zhuque/baihu/xuanwu)的 .env 都必须有 GLM_API_KEY 且值正确。
15. **qinglong GLM_API_KEY 可能是旧 key**:qinglong 的 .env 曾保留独立旧 key(`ae03d3...vx`,不是 coding plan 的 `b95db8...QOsU`)。统一时优先以 coding plan key 覆盖,不要假设已存在的 GLM_API_KEY 就是对的。
16. **ZHIPU_API_KEY 已废弃不再保留**(2026-06-29 主公明确):清理时从所有 profile .env 中删除该行,只保留 GLM_API_KEY。ZHIPU_API_KEY 的 endpoint 和 key 体系与 coding plan 无关,混用可能导致 401 或路由错。
17. **派工 Brief 明文禁额外 artifact**:子代理倾向 over-engineering(自动写 patch 脚本、回滚工具、辅助文件)。Brief 必须写明"不要创建额外的辅助文件/脚本,直接 patch 目标文件",否则会留下主公不要的副产物需要二次清理(2026-06-23 白虎写了 `baihu_max_output_patch.py` 即被主公否决删除)。
18. **auth.json 双条目同步陷阱**: `zai` credential_pool 有两个条目 — `zcode-coding-plan`（manual，带独立 access_token）和 `GLM_API_KEY`（source:env）。改 key 时必须两个都更新：
    - zcode-coding-plan: 直接替换 `access_token` 字段
    - GLM_API_KEY: 对应环境变量 `$GLM_API_KEY`（持久化写入 ~/.zshrc 或 profile .env）
    - 同时清除两者的 `last_status`/`last_error_*` 以免 Hermes 继续使用旧错误状态做降级判定
    只改一个会导致另一个继续用旧 key/location 失败，且诊断时容易混淆（`zcode-coding-plan` 报 429 但 `GLM_API_KEY` 报 401）。

## 工作流(典型修复任务)

1. **诊断**:跑 `scripts/zai_health_check.py` 看哪些模型通
2. **查 baseurl 一致性**:
   ```bash
   grep -rn "api.z.ai\|api/paas/v4" ~/.hermes/profiles/*/auth.json  # 应无
   grep -rn "open.bigmodel.cn/api/coding/paas/v4" ~/.hermes/profiles/*/auth.json  # 应 ≥ profile 数
   ```
3. **统一 auth.json credential_pool**:每 profile 1 条 env:GLM_API_KEY + open.bigmodel.cn(见 `templates/zai-credential-entry.json`)
4. **清理 .env**:删 `ZAI_BASE_URL` / `GLM_BASE_URL` / `ZAI_API_BASE` / `ZHIPU_API_KEY` 行; **只保留** `GLM_API_KEY`（值必须是 coding plan key `b95db8...QOsU`）; 如果 `profiles/default/.env` 不存在则新建
5. **review_gate + commit**:`bash ~/.hermes/scripts/review_gate.sh` + `git commit --allow-empty -m "fix(zai-auth): ..."`
6. **验收**:4 条 grep + `python -m json.tool < file.json` + 再跑 health_check

## 相关参考

- `references/zai-endpoint-cheatsheet.md`:完整 endpoint 矩阵 + 错误码解读(含 1302/1305 429 子类型)
- `references/glm-model-specs.md`:GLM 系列官方 context/output 规格摘要(2026-06-23 朱雀研究)
- `references/zcode-desktop-ops.md`:ZCode 桌面应用版本查询、升级检查、核心进程与数据位置
- `references/multi-model-summarization-routing.md`:多模型摘要路由实践经验(2026-06-26 积压清理实测)
- `references/rate-limiting-diagnostics.md`:429 速率限制诊断 + 凭证结构现状 + 全体连通性检查规程(2026-06-29 实测)
- `references/glm-router-proxy-ops.md`:本地 glm_router_proxy 运维 — 超时配置、RemoteDisconnected 排查流程、重启步骤
- `scripts/zai_health_check.py`:连通性诊断脚本(可独立跑,无依赖)
- `templates/zai-credential-entry.json`:auth.json credential_pool 标准模板
