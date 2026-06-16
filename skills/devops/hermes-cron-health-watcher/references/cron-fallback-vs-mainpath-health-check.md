# Cron 健康检查 — fallback 不可用不应 fail 主路径

> 适用症状：cron `last_error="Script exited with code 78"` (EX_CONFIG)，但实际业务脚本不依赖该检查项；典型是 health check 把浏览器/CDP/legacy 链路判为硬红线，而真正在跑的是 HTTP API / CLI 主路径。

## 1. 现象签名

| 证据 | 含义 |
|---|---|
| `last_error` 含 `Script exited with code 78` | health check 拒跑 |
| stderr 含 `[huben_health_check] FAILED — N issue(s)` 形态 | 触发了 `errors+=` 收集 + `exit 78` 路径 |
| 业务脚本本身（如 `forward_zsjx_to_huben.py`）注释写明主路径是 HTTP API / CLI | 检查项是 fallback，被误升为硬红线 |
| 9223/9222 端口 `lsof -i` 无监听，但 `zsxq-cli` / curl / API key 都在 | 仅 fallback 链路挂 |

## 2. 根因 — health check 把 fallback 等同于主路径

典型错误设计（huben-forward-regular 修复前）：

```bash
# 3. CDP 端口 9223 在听（浏览器 fallback 需要）
if [[ -z "${HUBEN_SKIP_CDP_CHECK:-}" ]]; then
  if ! lsof -i :9223 >/dev/null 2>&1; then
    errors+=("CDP 端口 9223 未监听（浏览器 fallback 可能不可用）")  # ← 错：fallback 不应进 errors
  fi
fi
```

业务侧早已说明主路径优先级（参考 `forward_zsjx_to_huben.py:1348` 注释 "ZSXQ HTTP API posting (primary) with browser fallback"），但 health check 没区分主/辅。

**判定准则**：检查项对应能力是否业务**唯一依赖**？
- **唯一依赖**（如 cookies 文件、CLI 主命令、rate_state 时效）→ 保留硬红线
- **可选依赖 / 降级路径**（如 browser/CDP、legacy 路径、可选 external tool）→ 应为软警告

## 3. 修复模式 — 软警告而非 exit 78

```bash
# 3. CDP 端口 9223 在听（浏览器 fallback 需要）— 软警告
# 主路径是 HTTP API（zsxq-cli），浏览器/CDP 仅作 fallback；
# fallback 不可用不应 fail 主路径，仅记一条 WARN 到 stderr。
# 仍可通过 HUBEN_SKIP_CDP_CHECK=1 静默该警告。
if [[ -z "${HUBEN_SKIP_CDP_CHECK:-}" ]]; then
  if ! lsof -i :9223 >/dev/null 2>&1; then
    printf '%s\n' "[huben_health_check] WARN: CDP 端口 9223 未监听（浏览器 fallback 可能不可用；HTTP API 主路径不受影响）" >&2
  fi
fi
```

**关键设计**：
1. **`errors+=` → `printf '%s\n' "..." >&2`**：移到 stderr 警告流，不进 `errors` 数组
2. **保留 opt-out env var**：外部覆盖路径（`HUBEN_SKIP_CDP_CHECK=1`）继续工作，向后兼容
3. **不删任何已有逻辑**：仅去掉硬红线判定 + 加注释说明新设计意图
4. **`printf` 不用 `echo`**：规避 macOS bash 3.2 + 中文标点 0xEF 字节吞掉（见 `cron-encoding-utf8-byte-drops.md`）

## 4. 跨 profile 副本同步（关键陷阱）

`scripts/cron/lib/huben_health_check.sh` 是 wrapper source-of-truth，但 cron 真正拉起的是 `skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh`。profile 副本分散在两处：

| 路径 | 性质 | 是否进 git |
|---|---|---|
| `~/.hermes/scripts/cron/lib/huben_health_check.sh` | 主 source-of-truth | ✅ |
| `~/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh` | source-of-truth（cron 实际入口） | ✅ |
| `~/.hermes/profiles/xuanwu/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh` | dev 副本 | ❌ gitignored |
| `~/.hermes/profiles/baihu/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh` | dev 副本 | ❌ gitignored |

**陷阱 1：`~/.hermes/profiles/**` 在 `.gitignore` line 44** —— 跨 profile 编辑不会被 git 跟踪。改了 source-of-truth 也别忘了手动同步本地副本。

**陷阱 2：profile 副本路径可能不同** —— xuanwu/baihu 的 `run_forward_zsjx.sh` 用 `/Users/loyuruan/.hermes/workspace/...` 而非 `/Users/loyuruan/.hermes/skills/...`；可能用 `.venv/bin/python` 而非 `venvs/hermes-runtime/bin/python`；模型默认值也不同（如 `openclaw-smallcode-qwen36-27b-mtp` vs `qwen27b`）。**只动注释**，不要碰路径 / 模型 / venv 等行为差异。

**陷阱 3：patch 工具需 `cross_profile=true`** —— 否则默认的跨 profile soft guard 会拦截写入 `profiles/xuanwu/...` / `profiles/baihu/...` 的路径。一次性同步多 profile 时务必显式开启。

## 5. Fresh Verification 必跑 3 个用例

```bash
# A. 主路径：CDP 未监听，无 env override → 应输出 WARN 到 stderr，但 exit 0
bash -c 'source /Users/loyuruan/.hermes/scripts/cron/lib/huben_health_check.sh && echo "rc=$?"'

# B. 静默路径：HUBEN_SKIP_CDP_CHECK=1 → 完全无输出，exit 0
bash -c 'HUBEN_SKIP_CDP_CHECK=1 source /Users/loyuruan/.hermes/scripts/cron/lib/huben_health_check.sh && echo "rc=$?"'

# C. 未回归路径：HUBEN_SKIP_COOKIE_CHECK=1（或其他未动项）→ 行为不变，证明改动未影响其他检查
bash -c 'HUBEN_SKIP_COOKIE_CHECK=1 source /Users/loyuruan/.hermes/scripts/cron/lib/huben_health_check.sh && echo "rc=$?"'
```

每个用例 rc 应为 0。

## 6. review_gate.sh 的 uncommitted-changes 处理（关键陷阱）

`scripts/review_gate.sh` 默认从 `git diff --cached --name-only` 拿 pathspec。如果改动未 `git add`，review 阶段会报 `No changes detected to review`，auto-commit 阶段会 `Auto commit: REFUSED — no review paths resolved`。

但 git 工作区常带 **预存 uncommitted 修改**（其他 session 留下的、与本次任务无关），此时不能粗暴 `git add -A`。

**正确流程**：

```bash
# 1. 先 git status 看清楚：本次改动 vs 预存改动
git -C /Users/loyuruan/.hermes status --short

# 2. 显式 scope review + auto-commit 到本次改动的文件
CODEX_REVIEW_PATHS="scripts/cron/lib/huben_health_check.sh skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh" \
CODEX_REVIEW_AUTO_COMMIT_MESSAGE="$(cat <<'EOF'
fix(cron): <your commit message>

<body>
EOF
)" \
/Users/loyuruan/.hermes/scripts/review_gate.sh --tier medium --uncommitted
```

`CODEX_REVIEW_PATHS` 同时控制 review 范围和 auto-commit pathspec（除非显式覆盖 `CODEX_REVIEW_AUTO_COMMIT_PATHS`）。`--tier` 按 SKILL.md 风险等级判定逻辑决定（高风险 pattern 如 `cron/jobs.json` 自动 high；其余按文件数 / diff 行数 medium）。

## 7. 案例研究 — huben-forward-regular CDP 红线降级（2026-06-16 09:12）

**症状**：
```
last_status = "error"
last_error = "Script exited with code 78\nstderr:\n[huben_health_check] FAILED — 1 issue(s):\n  - CDP 端口 9223 未监听（浏览器 fallback 可能不可用）"
schedule = "0 7-21/2 * * *"
next_run_at = 2026-06-16T11:00:00+08:00
```

**根因判定**：
- `forward_zsjx_to_huben.py:1348` 注释：`# ZSXQ HTTP API posting (primary) with browser fallback`
- `forward_zsjx_to_huben.py` 在 `session_with_cookies()` 内已有 HTTP API 主路径实现
- 浏览器/CDP 仅作 fallback；fallback 不可用不应 fail 主路径

**修复**：
1. `scripts/cron/lib/huben_health_check.sh` line 43-48：`errors+=(...)` → `printf '%s\n' "WARN: ..." >&2`，加注释说明设计意图，保留 `HUBEN_SKIP_CDP_CHECK` opt-out
2. `skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh` line 53：注释 `# 发帖任务：纯浏览器模式` → `# 发帖任务：主路径 HTTP API（zsxq-cli 转发），浏览器/CDP 仅作 fallback；增量全发。`
3. 跨 profile 副本 `profiles/xuanwu/`、`profiles/baihu/` 同步更新注释（仅注释，不动路径/venv/模型差异）

**修复后验证**（rc=0 with WARN；HUBEN_SKIP_CDP_CHECK=1 静默；未回归 cookies 路径）：
```
=== POST-COMMIT VERIFICATION ===
A. source health check (no env, no CDP)  → rc=0, WARN 软提示
B. HUBEN_SKIP_CDP_CHECK=1                → 静默
C. HUBEN_SKIP_COOKIE_CHECK=1             → cookies 跳过路径未回归
```

**Commit**：`53b9fbca2faf6c7c85286cc3095f860bda742582`

**下次调度预期**：11:00 CST 触发时 CDP 检查 → WARN → `OK` → HTTP API 主路径正常发帖，预期 rc=0。

## 8. 给下次 session 的 3 个提醒

1. **exit 78 + "fallback" 字样 = 优先怀疑红线过严** —— 看到 health check 报 fallback 类问题（CDP / 浏览器 / legacy / 可选 external tool），先在业务脚本里 grep "primary" / "fallback" / "HTTP API" 注释确认主路径是否真的依赖它，再决定降级而非排查 CDP 本身。
2. **profile 副本在 git 看不见** —— `~/.hermes/profiles/**` gitignored，任何 source-of-truth 改动都要手动同步，且只能动注释 / 行为一致的字段，不要碰 profile-specific 路径 / venv / 模型默认值。
3. **review_gate 必须显式 scope** —— 预存 uncommitted 改动在场时，用 `CODEX_REVIEW_PATHS` 精确指定 pathspec，避免误把别人未提交的修改一起 commit。`--uncommitted` 只是让 review 看到未 staged 的 diff，**不**自动 scope 到本次任务。
