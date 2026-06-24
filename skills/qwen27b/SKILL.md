---
name: qwen27b
description: Qwen3.6 27B MTP Ollama read-only helper for log summaries, commit summaries, simple routing, JSON repair, Wiki/news prechecks, and simple Wiki drafts
---

# qwen27b — Qwen3.6 27B MTP Read-Only Helper

Migrated from `skills/localmodel/runtime/llama_task_helper.py` on 2026-06-14. 2026-06-24 后端从独立 llama-server（:18085）统一切到 Ollama（:11434）。

## 触发条件

- 需要本地只读预检：log-summary, commit-summary, simple-exec, wiki-news, wiki-simple-draft, wiki-health
- 需要执行预案/review 预扫：qinglong-plan, review-prescan
- 需要通用 JSON 摘要：generic

## 运行时

- `runtime`: Ollama（Apple Silicon 走 MLX 后端，GGUF-on-MLX）
- `ollama_model`: qwen27b（工作区统一的本地 27B 主模型名，白虎主模型候选 + 本 skill 通用 helper + SmallCode + crawler 预处理共用；32768 ctx / 32768 output，白虎角色 SYSTEM 作裸调用 fallback）
- `model_path`: ~/.hermes/models/gguf/qwen3.6-27b-mtp/Qwen3.6-27B-Q4_K_M.gguf
- `modelfile`: scripts/model_distillation/ollama_modelfiles/qwen27b.Modelfile
- `endpoint`: http://127.0.0.1:11434/v1（provider: ollama）
- `context_tokens`: 32768（Modelfile num_ctx；2026-06-24 从 131072 降下来，见下方"性能调优"）
- `max_output_tokens`: 8192（关思考后纯 content 预算，runtime 默认 reasoning_effort:none）
- 常驻：Ollama.app 开机自启，模型按需加载/卸载

### 性能调优（2026-06-24）

| 参数 | 旧值 | 新值 | 实测收益 | 配置位置 |
|---|---|---|---|---|
| num_ctx | 131072 (128k) | 32768 (32k) | RSS 27→18.4GB，冷加载 12.6→5s | qwen27b.Modelfile |
| OLLAMA_NUM_PARALLEL | 1（默认）| 2 | 真 2 路并发（白虎+SmallCode 不排队）| ~/.ollama/ensure-keepalive.sh setenv |
| keep_alive | 5m | 5m（不变）| 按需驻留 | 同上 |

依据：无调用方真正用 128k ctx（runtime 声明 65536 但实际摘要/预检 prompt 多在 2-8k；baihu 审查最大约 16-20k diff）。32k ctx 的 KV cache 约 2.5GB（vs 128k 的 10GB），省下的内存正好开第二个并发 slot。64GB 机器并发后 free 仍 18GB+，无 swap 压力。

### 思考模式（重要约束）

Qwen3.6 默认进 thinking 模式。**关思考的正确机制（实测 2026-06-24，Ollama 0.30.9）**：

| 接口 | 关思考方式 | 有效？ |
|---|---|---|
| `/v1/chat/completions` | payload 加 `"reasoning_effort":"none"` | ✅ **有效** |
| `/api/chat`（原生）| payload 加 `"think":false` | ✅ 有效 |
| `/v1/chat/completions` | `/no_think` 指令 | ❌ 无效，且会把答案也吞掉 |
| `/v1/chat/completions` | 裸调用（不传任何参数）| ❌ content 为空（默认进 thinking 但 v1 不回传）|
| Modelfile | TEMPLATE 硬塞空 `<think></think>` 块 | ❌ 无效（已删除）|

**当前状态**：`runtime.py` 的 `_call_chat` 已默认传 `reasoning_effort:"none"` 关思考。效果：调用从 30s-4min 降到数秒级（纯生成时间），简单预检/摘要不再浪费思考 token。

> 历史结论修正：2026-06-23 记录的"v1 接口无法关闭思考"已过期，彼时可能未测 `reasoning_effort` 字段或 ollama 版本不同。
>
> 注：本 skill 的 `response_format: json_object` 经实测（2026-06-24）能被 Ollama `/v1/chat/completions` 正确接受，简单 prompt 下可产出纯 JSON；runtime 另有 `json.loads` try/except 兜底，思考混入时退化为 `{"raw": ...}` 不崩。

## 用法

### CLI 直接调用

```bash
# Dry-run（不请求服务）
python3 -m skills.qwen27b.cli --dry-run --text "test"

# Log summary
python3 -m skills.qwen27b.cli --mode log-summary --text "日志/Diff摘要"

# Wiki news precheck
python3 -m skills.qwen27b.cli --mode wiki-news --title "标题" --text "正文"

# Commit summary
python3 -m skills.qwen27b.cli --mode commit-summary --text "变更提交上下文"

# Qinglong plan
python3 -m skills.qwen27b.cli --mode qinglong-plan --file /tmp/task.txt

# Review prescan
python3 -m skills.qwen27b.cli --mode review-prescan --text "diff内容"

# Simple exec eligibility
python3 -m skills.qwen27b.cli --mode simple-exec --text "B2 错峰调度"
```

### Python import

```python
from skills.qwen27b.runtime import _call_chat, PROMPTS
result = _call_chat(base_url, model, PROMPTS["log-summary"], user_input, max_tokens)
```

## 模式

| 模式 | 输入 | 输出 |
|---|---|---|
| log-summary | --text/--file | summary, key_findings, risk_points, open_questions, change_impact, suggested_next_actions, confidence |
| wiki-news | --title + --text/--file | symbols, industries, themes, summary, evidence, routing_notes, risks, confidence |
| wiki-health | --text/--file | issues, stale_candidates, duplicate_candidates, orphan_candidates, evidence, confidence |
| wiki-simple-draft | --title + --text/--file | title, source_anchors, current_findings, timeline, open_questions, draft_markdown, confidence |
| qinglong-plan | --file/--text | plan, risk_points, verification, forbidden_actions, commit_scope, confidence |
| review-prescan | --text/--file | findings, risk_level, evidence, suggested_checks, confidence |
| simple-exec | --text/--file | eligible, tier, allowed_actions, forbidden_actions, target_files, max_files, max_diff_lines, verification, baihu_review_required, baihu_commit_allowed, qinglong_commit_required, rationale |
| commit-summary | --text/--file | file_changes, impacted_domains, risk_level, regression_risk, verification_plan, suggested_blockers, confidence |
| generic | --text/--file | summary, candidates, risks, evidence, confidence |

## 约束

- **已退役用于新任务**（2026-06-14）：新路由一律走 `skills.xunfei.cli`，不再新建 qwen27b 调用点
- 只读：不写文件、不执行命令、不做最终决策（本 skill runtime 自身；SmallCode 走 27B 时是另一条执行路径）
- 不作为玄武正式编译 fallback
- 不作为默认推理路由或 fallback——仅维护已有调用兼容
- Provider 名 `localmodel-local/qwen27b` 不变

## 工具链集成（2026-06-24 配齐）

27B 作为本地小模型执行链路的推理后端，三件套协同：

| 工具 | 角色 | 配置 | 实测 |
|---|---|---|---|
| **SmallCode** | AI coding agent（27B 执行器）| `.env` 里 `SMALLCODE_*`（provider=openai, model=qwen27b, base_url=11434/v1, thinking_disable=true）| ✅ read_file/search + 27B 分析代码跑通 |
| **CodeGraph** | 代码符号索引/查询/影响分析（MCP server）| `config.yaml` mcp_servers.codegraph + `codegraph init`（.codegraph/，3349 文件/45086 节点）| ✅ callers/impact/query 跑通 |
| **understand-anything** | 代码库→知识图谱（plugin 形态）| repo 保留在 `~/.understand-anything/`，**未装进 Hermes**（plugin.json 无 Hermes 适配，与 CodeGraph 功能重叠）| 备用 |

### SmallCode 关键坑

裸 SmallCode 走 v1 接口但**不传** `reasoning_effort`，Qwen3.6 默认思考 → v1 不回传 thinking → **content 空 + 超时**。必须设 `SMALLCODE_THINKING_DISABLE=true`（smallcode 内部 applyThinkingBudget 会在 v1 请求里注入关思考逻辑）。

另一条执行路径 `scripts/smallcode_local_exec.py` 不受此影响（它自己设环境变量 + worktree 隔离 + 关思考参数）。

### CodeGraph 集成

- MCP 配置写入 `config.yaml`（codegraph install --target hermes --location global）
- 索引 DB 在 `.codegraph/codegraph.db`（gitignored）
- Hermes session 重启后，27B/白虎可通过 MCP 查代码图谱（callers/callees/impact/query），不必盲读文件

## 验证步骤

```bash
# 1. Dry-run 验证 CLI 可用
python3 -m skills.qwen27b.cli --dry-run --text "test"

# 2. 检查服务在线
curl -s http://127.0.0.1:11434/v1/models

# 3. 实际调用
python3 -m skills.qwen27b.cli --mode log-summary --text "测试日志内容"
```
