# Dispatcher 相关 Pitfalls（AE-8/9/11/18/22）

> 汇总 dispatcher SIGKILL false positive、bash source 递归、dispatch 流程相关 pitfall。

## AE-8: 独立 review 用 `codex review --commit HEAD` 找 P2/P3

### 症状

fix review_gate 工具时 27B 自己写的 diagnostics + env 隔离代码含 2 个真 bug（Codex 评审找出来）：
- **P2**：diagnostics 里 `printf "%s" "$body_only"` 没转义引号 → 错误体含引号破坏 JSON 输出
- **P3**：artifact 写的是未截断的 body（不是 sanitized）
- **P2**：无条件 `env -u CODEX_API_KEY` 误伤真实 key 的环境（应仅 strip sentinel）

### 修法

1. fix 完成后立即跑 `env -u CODEX_API_KEY codex review --commit HEAD` → 独立 Codex 评审找 P2/P3
2. v2 fix → 再跑 `codex review --commit HEAD` → clean PASS
3. 把 Codex P2/P3 一起修了再 commit（v2 commit）

---

## AE-9: dispatcher BRIEF_PROMPT 让 qingshe `source dispatcher.sh` = 递归隐患

### 症状

dispatcher 在 BRIEF_PROMPT 写 `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"` 让 qingshe 获取 trace helper。但 dispatcher.sh **没有 main guard**，`source` 会执行整个 main path 而不仅是函数定义。若 qingshe 严格遵循 prompt，会触发 dispatcher → qingshe → dispatcher 递归。

### 修法（4 选 1）

1. dispatcher 预分配 TRACE_NUM 并 export → BRIEF_PROMPT 改为 "DO NOT source auto_evolution_dispatcher.sh"
2. helper 函数移到独立 `_lib.sh`（无 main）
3. dispatcher.sh 加 main guard
4. 改用 pipe/heredoc 传 TRACE_NUM

**检测命令**：`grep -rn 'source.*auto_evolution_dispatcher' skills/ scripts/cron/no_agent/` → 应为空

---

## AE-11: bash source 无 main guard

### 症状

prompt 要求 qingshe `source scripts/cron/no_agent/auto_evolution_dispatcher.sh && next_trace_number "$BRIEF_DIR"` → bash source 无 main guard 会执行全脚本 main path → 确定性递归。

### 修法

- 删除 `source` 字样
- 改用 dispatcher 预分配的 TRACE_NUM
- prompt 显式写 "Do NOT source auto_evolution_dispatcher.sh"

---

## AE-18: image-vlm style archive 风险

### 症状

working tree 已有 staged R `skills/image-vlm/* → skills/.archive/image-vlm/image-vlm/*`。subagent 决定不 archive 但没 revert R 也没 `git rm` source —— archive 副本仍在 disk 但 git 没追踪。

### 修法——2 选 1

1. **若要 archive**：`git mv source/* archive/dst/` → 1 commit (rename)
2. **若要彻底删**：`git rm` + `rm -rf archive` + commit D

**派工 brief 必加段（archive 任务）**：
```markdown
## Archive 处理（禁 source rm 不 add archive）
- 方式 A：`git mv source/* archive/dst/` + 1 commit (rename)
- 方式 B：`rm -rf source/* archive/dst/*` + commit D
- 方式 C（危险）：`rm source/*` 但 archive untracked → **禁止**
```

---

## AE-22: dispatcher parse_baihu_output 未区分 HTTP 429 / 4xx

### 症状

当 baihu 的 default 模型触发 fallback 到 opencode-go，若 opencode-go 返回 HTTP 429 Rate Limit，`parse_baihu_output()` 未识别此模式 → outcome=blocked, trace 误标 failure_type。

### 修法

`parse_baihu_output()` 加 HTTP 4xx/5xx 模式匹配，`write_minimal_trace()` 不再硬编码 failure_type。

## 涉及文件（已修复）

- `scripts/cron/no_agent/auto_evolution_dispatcher.sh` — commit 31b3220c 删除 unsafe source
- `references/dispatcher-marker-only-sigkill-false-positive.md`
- `references/dispatcher-fallback-manual-delegate.md`
