# 白虎 + SmallCode 集成架构

> 2026-06-27 研究产出。白虎 default 模型从 deepseek-v4-flash 改为 qwen27b（本地 Ollama），SmallCode 作为配套 CLI 编码工具链。

## 架构总图

```
┌─────────────────────────────────────────────────────────┐
│                    白虎 session                          │
│  default model = qwen27b (Ollama :11434)                │
│  fallback = deepseek-v4-flash (opencode-go)             │
│  code_execution = 启用（供 SmallCode CLI 调 terminal）   │
└─────────────┬───────────────────────────┬───────────────┘
              │                           │
              ▼                           ▼
    ┌──────────────────┐      ┌──────────────────────────┐
    │  L1 执行路径      │      │  审查路径                  │
    │                   │      │                          │
    │ smallcode_local_  │      │  A: review_gate          │
    │ exec.py           │      │     → crg_27b_review.sh  │
    │  --tier simple|   │      │     → 直接调 Ollama 27B  │
    │  simple-code|     │      │     （不依赖 default      │
    │  medium           │      │      model config）       │
    │                   │      │                          │
    │ → git worktree    │      │  B: 大象派工审查/分析     │
    │ → 27B 直接编码    │      │     → Brief 指定          │
    │ → diff 验证       │      │       --model deepseek-   │
    │ → 可选 --apply    │      │       v4-flash 覆盖       │
    │ → review_gate     │      │     → 或改派青龙（纯审查） │
    │ → commit          │      │                          │
    └──────────────────┘      └──────────────────────────┘
```

## 角色细分

| 场景 | 模型 | 工具 | 机制 |
|------|------|------|------|
| L1 执行（配置/单文件/shim） | qwen27b（本地） | SmallCode CLI via `smallcode_local_exec.py` |
| review_gate 审查 | qwen27b（本地） | CRG detect-changes + 27B verdict |
| 深度排查/风险分析 | deepseek-v4-flash（云端） | 白虎 session，`--model` override |
| 纯审查不执行 | deepseek-v4-flash（云端） | 改派青龙 profile |

## smallcode_local_exec.py 封装层

**为什么用封装脚本，不裸调 smallcode：**

| 特性 | 封装脚本 | 裸 smallcode |
|------|---------|-------------|
| git worktree 隔离 | ✅ 自动创建/清理 | ❌ 直接在 workspace 改 |
| diff 验证（tier 约束） | ✅ 文件数/行数/后缀/路径前缀 | ❌ 无内置验证 |
| 关 thinking | ✅ `reasoning_effort: none` 已注入 | ❌ 需手动 `SMALLCODE_THINKING_DISABLE=true` |
| 端点检查 | ✅ 等待 Ollama 可达 | ❌ 无 |
| CodeGraph 联动 | ✅ 自动设 `CODE_GRAPH_DB` | ❌ 需手动 |
| 串行锁 | ✅ 防并发 OOM | ❌ 无 |
| `--apply` 安全 | ✅ 需要 `--confirm-apply` + clean workspace | ❌ 无检查 |

**预置 tier：**
- `simple` → 2 files / 80 diff lines / 5min timeout
- `simple-code` → 2 files / 80 diff lines / 5min / 仅源码后缀
- `medium` → 7 files / 350 diff lines / 15min timeout

**调用示例：**
```bash
python3 ~/.hermes/scripts/smallcode_local_exec.py \
  --tier simple \
  --prompt "Add a shim for the deprecated parseDate function" \
  --json
# 输出 diff → 审查 → python3 ~/.hermes/scripts/smallcode_local_exec.py \
#   --tier simple \
#   --prompt "..." \
#   --apply --confirm-apply
```

## 审查模型分配选择树

```
任务 = 审查/风险排查？
├─ 是
│  ├─ 需要执行修复？→ 派白虎，Brief 指定 --model deepseek-v4-flash
│  │  审查完静默切换回 27B + SmallCode 执行
│  └─ 纯审查，不需要执行？→ 派青龙（更简单，青龙已是强模型）
└─ 否（L1 执行/编码）→ 派白虎 default（qwen27b + SmallCode CLI）
```

## qwen27b 思考问题的解决

| 路径 | 方式 | 验证 |
|------|------|------|
| Hermes Ollama provider | payload 传 `reasoning_effort: "none"` | ✅ 有效，实测 |
| SmallCode 环境变量 | `SMALLCODE_THINKING_DISABLE=true` | ✅ smallecode 内部注入关思考逻辑 |
| 裸 curl v1 接口 | `reasoning_effort: "none"` 字段 | ✅ content 正常返回；不传则 content 空 |

## 关键文件

| 文件 | 用途 |
|------|------|
| `~/.hermes/profiles/baihu/config.yaml` | 白虎 profile 配置，default=qwen27b/ollama |
| `~/.hermes/scripts/smallcode_local_exec.py` | SmallCode 安全执行封装（450 行） |
| `~/.hermes/scripts/crg_27b_review.sh` | review_gate 的 CRG+27B 审查，独立调 Ollama |
| `~/.hermes/skills/qwen27b/SKILL.md` | qwen27b 操作手册，含 thinking 解决记录 |

## 历史遗留清理

`smallcode_local_exec.py:28` 的锁路径：
```python
LOCALMODEL_SERIAL_LOCK = WORKSPACE_ROOT / "run" / "locks" / "localmodel-xuanwu-qingshe.lock"
```
锁文件名含已删除的 `qingshe`。功能正常，建议清理为 `localmodel-27b.lock`。
