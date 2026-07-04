# Review Gate 相关 Pitfalls（2026-06-19/20 实战）

> 汇总 AE-2/3/4/6/7 — review gate 故障诊断和治理协议。

## AE-3: Codex CLI 401 是 `CODEX_API_KEY` env 污染，非额度未恢复

### 症状

- Codex review 报 `401 Unauthorized` + `Incorrect API key provided: codex-ap****rver`
- `env -u CODEX_API_KEY codex doctor` 立即恢复（auth configured, websocket connected HTTP 101）

### 根因

- Codex CLI 0.141.0 在有 `CODEX_API_KEY` env 时优先用它当 OpenAI API key（而不是走 ChatGPT OAuth）
- 主公机器 ChatGPT OAuth 是登入状态（`codex login status` → "Logged in using ChatGPT"）
- 但 `CODEX_API_KEY` sentinel 让 CLI 走错分支

### 修法

**Codex 走 OAuth 登录的 2 种方式**：

1. **修 review_gate wrapper 加 `env -u CODEX_API_KEY` 隔离**（推荐）：
   ```bash
   run_with_timeout "$REVIEW_DIR/review_output.txt" \
     env -u CODEX_API_KEY "$CODEX_BIN" review -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
   ```
2. **条件式 sentinel stripping**（2026-06-19 实战）：
   ```bash
   if [[ "$CODEX_API_KEY" == "codex-app-server" ]]; then
       unset CODEX_API_KEY
   fi
   ```

### 诊断 3 步

1. `echo "CODEX_API_KEY length: ${#CODEX_API_KEY}"` → 看是否真的有 env 变量
2. `env -u CODEX_API_KEY codex doctor` → 看是否恢复
3. `env -u CODEX_API_KEY codex review --commit HEAD <file>` → 独立验证

---

## AE-4: review_gate 跳过时的 governance exception 协议

### 症状

当 review_gate 不可用（GLM 422 + Codex 401）时，27B / 青龙 仍 commit 改动（"manual commit"）——违反 skill § Medium-High Acceptance 第 5 条。但完全 revert 已验证的修复会浪费工作。

### 协议

5 段必须写到 wiki entry：

1. **review_gate=skipped** + reason
2. **posthoc_review** + reviewer + verdict
3. **fresh_verification** + command + result
4. **governance_note**（解释为何接受违规）
5. **followup**：具体修复任务

**不接受 governance exception 的情况**：
- 改动涉及 dispatcher / cron / 业务逻辑
- 改动引入新行为变更（不只是 test 修复）
- 没有 posthoc 独立证据

**关键**：**不** amend commit message（保持 SHA 稳定）；在 wiki / summary 标注即可

---

## AE-6: review_gate 工具改完的立即验证（鸡生蛋规避）

### 症状

不得直接修改旧 gate 脚本后用自身验证——fix 没生效时 gate 也跑不通。

### 修法

**3 步独立验证**（不靠 review_gate）：
1. **bash 语法检查**：`bash -n scripts/<file>.sh` → exit 0
2. **直接 curl API**（绕开 review_gate）
3. **再跑 review_gate**（这时 fix 生效 + review 跑通）

**不要**直接跑 step 3（review_gate 改完用自己验证 = 鸡生蛋）

---

## AE-7: API non-200 错误体必须持久化（避免"transient vs persistent"反复争议）

### 症状

API 返回 422 时 `glm_review.sh` 只折叠为 `GLM API HTTP 422`，不保存 provider error body。下次重试如果 200 → 无法复盘"上次 422 是 transient 还是 persistent"。

### 修法

保存 sanitized provider error body 到 review artifact：
```bash
if [[ "$http_status" != "200" ]]; then
  local sanitized_body
  sanitized_body=$(printf '%s' "$body_only" | head -c 500 | tr -d '\0' | tr '\n' ' ')
  ...
  printf 'GLM provider error body (sanitized, first 500 chars):\n%s\n' "$body_only" \
    > "$REVIEW_DIR/glm_provider_error.txt" 2>/dev/null || true
fi
```

## 涉及文件（已修复）

- `scripts/codex_review_gate.sh` — 加 env -u 隔离 + sentinel stripping
- `scripts/glm_review.sh` — 加 diagnostics 保存 provider error body
- `scripts/review_gate.sh` — 统一入口
