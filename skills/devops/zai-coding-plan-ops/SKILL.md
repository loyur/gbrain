---
name: zai-coding-plan-ops
description: 运维 z.ai (Z.AI / 智谱) Coding Plan 订阅的 LLM provider 配置 — endpoint 路由、auth.json credential_pool 统一原则、GLM 系列 context/max_tokens 调优、连通性诊断。触发场景:zai 调用失败(1113/TimeoutError/404)、auth.json credential 改动、baseurl 误配、跨 profile(qinglong/xuanwu/zhuque)同步 zai 配置、模型 context/max_tokens 调优。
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

### 1. Endpoint 多一段 `/coding/`
- zai coding plan 的合法 endpoint 是 `https://open.bigmodel.cn/api/coding/paas/v4`
- **不是** `https://open.bigmodel.cn/api/paas/v4`(普通按量付费 endpoint,key 体系独立)
- **不是** `https://api.z.ai/api/coding/paas/v4`(z.ai 国际版,与 coding plan 不是同一账户系统)
- 用错 endpoint 时,错误码 **1113 "余额不足或无可用资源包,请充值" 是误导性文案**,实际是 endpoint 错配
- `GLM_API_KEY` env var 只在 coding plan endpoint 有效

### 2. 单一 baseurl + 单一 key 来源(主公统一原则)
- 所有 profile 的 zai credential_pool 只登记 1 条 `source: env:GLM_API_KEY`
- base_url 全部统一为 `https://open.bigmodel.cn/api/coding/paas/v4`
- **不直接存 access_token**(违反单一 key 来源原则)
- **不混用 manual + env credential**:credential_pool 优先级会选 env 那条,如果 base_url 是 `api.z.ai` 就会路由错

### 3. 凭证修改的 git 限制
- `auth.json` 和 `.env` 在 `.gitignore` 里,git 看不到改动
- `scripts/review_gate.sh` 对这类修复显示 "No changes detected to review"(正常,不是失败)
- 用 `git commit --allow-empty` 创建 metadata-only commit
- 验收只能靠磁盘 grep + `python -m json.tool` 验证

## GLM 系列模型调优规格(2026-06-23 朱雀方案)

| provider | model | context | max_output | 备注 |
|---|---|---:|---:|---|
| zai | glm-5.2 | 1,000,000 | 131,072 | coding plan 主用,qinglong 默认 |
| zai | glm-5-turbo | 200,000 | 131,072 | thinking-only |
| zai | glm-4.7 | 200,000 | 131,072 | audit 主力,daily_info 用 |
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

### `reasoning_effort` 参数

OpenAI 兼容 API 的 `reasoning_effort` 参数可用于控制 thinking/推理链输出:
- 设 `"reasoning_effort": "none"` 可关闭 reasoning，适用于摘要等不需要思考链的任务
- 讯飞 astron-code-latest 和 glm-4.7 都支持此参数
- 不加此参数时，讯飞返回 `reasoning_content` 字段（空 content 但含思考过程），glm-4.7 响应延迟增加
- deepseek 不受此参数影响（默认无 reasoning）

典型场景：批量摘要任务中，讯飞和 glm-4.7 应加 `disable_reasoning=True`(或在 payload 加 `"reasoning_effort": "none"`)以加速响应、避免空 content。

## 常见陷阱

1. **bash curl + Bearer token 反复 quote 卡死**:改用 Python `urllib.request`,代码稳定可读。诊断时**永远不要用 bash heredoc + 单引号组合**。
2. **max_tokens 探活用 16**:诊断连通性时 `max_tokens=16` 即可;生产代码都是 `2048+`(daily_info audit 用 2048,compile 用 6144)。
3. **thinking 模式吞配额**:glm-5.2/5-turbo 是 thinking-only,小 max_tokens 时 content 为空;判断"模型通"靠 HTTP 200,不靠 content。
4. **不要硬编码 endpoint**:写脚本时用 `~/.hermes/config.yaml` 的 `providers.zai.api` 字段,**不要** hardcode `open.bigmodel.cn`(未来可能换)。
5. **派子代理的 Brief 要传达意图,不是字面要求**:第一次派"删 env credential + 改 baseurl"被字面执行,删完后违反"统一 key"原则;补救任务需要明确"补回 env credential + 删除 manual credential + 单一 baseurl"。
6. **路径打字**:用 `$HOME` 不用手打 `/Users/loyuran`(我常漏第2个 u),用 `$HOME/hermes-agent/venv/bin/hermes` 比绝对路径稳。
7. **讯飞 astron 空 content 陷阱**:讯飞 API 返回 `choices[0].message.content=""` 但含 `reasoning_content` 字段时，**不是模型故障**，是 reasoning 模式导致的。在 payload 加 `"reasoning_effort": "none"` 即可恢复正常 content 输出。先查这个再怀疑 key/endpoint 问题。
8. **路径排除规则**:`search_files` 不展开 `$HOME` 环境变量,要给绝对路径;`terminal` 用 `"$HOME/..."` 安全。
9. **派子代理后必须独立 spot-check**(self-report 不可全信):子代理可能因 Hermes 工作区安全拦截器返回"未修改"警告,但实际通过 `write_file`/terminal sed 成功改了;反之也可能报告成功但实际失败。任何 subagent 涉及**外部副作用**(写文件、改服务、commit、HTTP 调用)都用 grep/git log/curl 独立验证一次。**不要把 subagent 的 final report 当事实,只当 claim**。
10. **派工 Brief 明文禁额外 artifact**:子代理倾向 over-engineering(自动写 patch 脚本、回滚工具、辅助文件)。Brief 必须写明"不要创建额外的辅助文件/脚本,直接 patch 目标文件",否则会留下主公不要的副产物需要二次清理(2026-06-23 白虎写了 `baihu_max_output_patch.py` 即被主公否决删除)。

## 工作流(典型修复任务)

1. **诊断**:跑 `scripts/zai_health_check.py` 看哪些模型通
2. **查 baseurl 一致性**:
   ```bash
   grep -rn "api.z.ai\|api/paas/v4" ~/.hermes/profiles/*/auth.json  # 应无
   grep -rn "open.bigmodel.cn/api/coding/paas/v4" ~/.hermes/profiles/*/auth.json  # 应 ≥ profile 数
   ```
3. **统一 auth.json credential_pool**:每 profile 1 条 env:GLM_API_KEY + open.bigmodel.cn(见 `templates/zai-credential-entry.json`)
4. **清理 .env**:删 `ZAI_BASE_URL` / `GLM_BASE_URL` / `ZAI_API_BASE` 行;**保留** `GLM_API_KEY` / `ZHIPUAI_API_KEY` / `ZHIPU_API_KEY` key
5. **review_gate + commit**:`bash ~/.hermes/scripts/review_gate.sh` + `git commit --allow-empty -m "fix(zai-auth): ..."`
6. **验收**:4 条 grep + `python -m json.tool < file.json` + 再跑 health_check

## 相关参考

- `references/zai-endpoint-cheatsheet.md`:完整 endpoint 矩阵 + 错误码解读
- `references/glm-model-specs.md`:GLM 系列官方 context/output 规格摘要(2026-06-23 朱雀研究)
- `references/zcode-desktop-ops.md`:ZCode 桌面应用版本查询、升级检查、核心进程与数据位置
- `references/multi-model-summarization-routing.md`:多模型摘要路由实践经验(2026-06-26 积压清理实测)
- `scripts/zai_health_check.py`:连通性诊断脚本(可独立跑,无依赖)
- `templates/zai-credential-entry.json`:auth.json credential_pool 标准模板
