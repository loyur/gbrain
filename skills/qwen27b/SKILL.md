---
name: qwen27b
description: Qwen3.6 27B MTP llama.cpp read-only helper for log summaries, commit summaries, simple routing, JSON repair, Wiki/news prechecks, and simple Wiki drafts
---

# qwen27b — Qwen3.6 27B MTP Read-Only Helper

Migrated from `skills/localmodel/runtime/llama_task_helper.py` on 2026-06-14.

## 触发条件

- 需要本地只读预检：log-summary, commit-summary, simple-exec, wiki-news, wiki-simple-draft, wiki-health
- 需要执行预案/review 预扫：qinglong-plan, review-prescan
- 需要通用 JSON 摘要：generic

## 运行时

> **2026-06-23 架构迁移**：27B 从独立 llama-server（:18085）迁到 Ollama（:11434）。原 llama-server 已 bootout 卸载，plist 保留备用。baihu fallback 改指向 Ollama。

- `runtime`: Ollama（Apple Silicon 走 MLX 后端，GGUF-on-MLX）
- `ollama_model`: hermes-baihu-qwen36-27b-mtp
- `model_path`: ~/.hermes/models/gguf/qwen3.6-27b-mtp/Qwen3.6-27B-Q4_K_M.gguf
- `modelfile`: scripts/model_distillation/ollama_modelfiles/hermes-baihu-qwen36-27b-mtp.Modelfile
- `endpoint`: http://127.0.0.1:11434/v1（provider: ollama）
- `context_tokens`: 65536
- `max_output_tokens`: 8192（开思考时 reasoning + content 共享预算，需大值兜底）
- 常驻：Ollama.app 开机自启，模型按需加载/卸载

### 思考模式（重要约束）

Ollama 0.30.9 的 `/v1/chat/completions`（Hermes chat_completions transport）**无法关闭 Qwen3.6 的思考模式**。已穷尽验证（2026-06-23）：PARAMETER think / Jinja 模板覆盖 / chat_template_kwargs / 顶层 think 字段 / Go TEMPLATE 全部无效。仅原生 `/api/chat` + `think:false` 有效，但 Hermes 不走该接口。

**当前状态**：接受开思考，靠 `max_output_tokens: 8192` 兜底确保 content 在 reasoning 之后能产出。代价：每次调用 30s-4min（含 reasoning），简单问题也会先思考几百 token。

### 旧架构（已弃用，仅存档）

- `endpoint`: http://127.0.0.1:18085/v1（llama-server，已 bootout 卸载）
- `plist`: config/launch_agents/com.hermes.localmodel.llama-27b.plist（保留，`launchctl bootstrap` 可重启）
- 重启命令：`launchctl bootstrap gui/$(id -u) ~/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist`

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
- 只读：不写文件、不执行命令、不做最终决策
- 不是 SmallCode 执行路径、不是 CodeGraph
- 不作为玄武正式编译 fallback
- 不作为默认推理路由或 fallback——仅维护已有调用兼容
- Provider 名 `localmodel-local/qwen27b` 不变

## 验证步骤

```bash
# 1. Dry-run 验证 CLI 可用
python3 -m skills.qwen27b.cli --dry-run --text "test"

# 2. 检查服务在线
curl -s http://127.0.0.1:18085/health

# 3. 实际调用
python3 -m skills.qwen27b.cli --mode log-summary --text "测试日志内容"
```
