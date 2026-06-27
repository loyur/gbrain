# Dual-Role Agent Profile：本地模型默认 + 云端审查兜底

> 2026-06-27 白虎重构实战。把 baihu profile 从纯云端模型改为本地 qwen27b 默认、云端 deepseek 审查兜底的**双角色**配置模式。

## 适用场景

需要一个 agent 既承担 L1 本地执行任务，又能在需要时切换到更强模型做审查/分析。本模式适用于：
- 低成本本地编码 agent（27B + SmallCode CLI）
- 审查/分析任务需要更强模型（云端 deepseek / GLM）
- 同一 profile 内完成执行→审查全流程，不切 profile

## 配置模板

### 1. Profile config.yaml

```yaml
model:
  default: qwen27b              # 本地模型
  max_tokens: 32768
  provider: ollama
fallback_model:
  provider: opencode-go         # 云端兜底（出错时自动切）
  model: deepseek-v4-flash
  max_tokens: 131072
agent:
  disabled_toolsets:
    # 禁用不适合本地执行场景的大工具集
    - web
    - browser
    - vision
    - image_gen
    - tts
    - memory
    - session_search
    - clarify
    - delegation
    - cronjob
    - messaging
    - computer_use
    # 注意：不禁止 code_execution（需 terminal 调 SmallCode CLI）
mcp_servers:
  codebase-memory:
    command: codebase-memory-mcp
    args:
    - serve
    timeout: 120
    connect_timeout: 60
```

### 2. 思考控制（qwen27b）

qwen27b GGUF 内置 thinking，必须在 API payload 传 `reasoning_effort: none`。
主 config.yaml ollama provider 段的 `extra_body` 已配：

```yaml
providers:
  ollama:
    # ...
    extra_body:
      keep_alive: 5m
      reasoning_effort: none    # ← 关闭 thinking
```

SmallCode CLI 侧已通过 `SMALLCODE_THINKING_DISABLE=true` 环境变量关思考。

### 3. SOUL.md 双角色策略

```markdown
# SOUL — 白虎

> 本地 27B + SmallCode CLI 编码执行与审查 agent。

## 执行模式（L1 简单代码修改）
使用 `smallcode_local_exec.py --tier simple|medium --prompt "..." --json`
走 worktree 隔离 → diff 验证 → 可选 --apply → review_gate → commit

## 审查模式
review_gate 内的 CRG+27B 审查直接调 Ollama API，不依赖 profile default。
大象派工的审查任务通过 Brief 指定 `--model deepseek-v4-flash` 覆盖。
```

### 4. MCP 服务器隔离

profile 级 `mcp_servers` 在 `~/.hermes/profiles/<name>/config.yaml` 独立配置。
与主会话的 mcp_servers 互不干扰。
`inherit_mcp_toolsets: false` 防止继承不需要的工具（rainevo、GLM web reader 等）。

### 5. SmallCode CLI 集成

**不裸调 smallcode**，必须走封装脚本 `smallcode_local_exec.py`：

| 特性 | 封装脚本 | 裸 smallcode |
|------|---------|-------------|
| worktree 隔离 | ✅ 自动创建/清理 | ❌ 直接改 workspace |
| diff 验证（tier 约束） | ✅ 文件数/行数/后缀/路径前缀 | ❌ 无内置验证 |
| 关 thinking | ✅ 已注入 | ❌ 需手动设 |
| 串行锁防 OOM | ✅ localmodel_serial_lock | ❌ 无 |
| 端点检查 | ✅ 等待 Ollama 就绪 | ❌ 无 |

调用示例：
```bash
python3 ~/.hermes/scripts/smallcode_local_exec.py \
  --tier simple --prompt "修改配置" --json

# apply 前必须确认 diff
python3 ~/.hermes/scripts/smallcode_local_exec.py \
  --tier simple --prompt "..." \
  --apply --confirm-apply --json
```

## 审查时指定云端模型

大象派工审查时通过模型覆盖：
```bash
# 方案 A：Brief 指定 --model
hermes --profile baihu chat --model deepseek-v4-flash -q "$(cat review_brief.md)"

# 方案 B：纯审查任务直接派青龙（云端强模型）
delegate_task(goal="审查 xxx", profile="qinglong", ...)
```

## 已知 Pitfalls

- **profile 配置文件在 .gitignore 中**：config.yaml 变更不走 git 历史，改前手动备份
- **27B 并发竞争**：同一时间只能一个 localmodel 调用（串行锁），review_gate CRG+27B 和 SmallCode 排队
- **thinking 空 content**：必须确保 `reasoning_effort: none` 传入 payload，否则 content 为空触发 fallback
- **SmallCode CODE_GRAPH_DB 联动已死**：CodeGraph 已退役，smallcode_local_exec.py 已移除相关代码
