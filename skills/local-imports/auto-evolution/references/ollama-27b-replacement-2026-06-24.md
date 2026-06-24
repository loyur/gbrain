# Ollama 27B 替代 llama-server 18085 实战 Recipe（2026-06-24）

完整复盘：主公 pivot "llama 卸载了，统一改为用 ollama" → 27B 从 llama-server 18085 (qwen27b Q4_K_M) 迁到 Ollama (hermes-baihu-qwen36-27b-mtp:131k)。dispatcher prewarm 5:00AM BLOCKED 是发现该 pivot 的关键信号。

## 上下文

- **触发原因**：cron `自动进化任务 (dispatcher)` 5:00AM 失败 `phase: prewarm_failed`
  - `prewarm_27b()` hardcode `curl 127.0.0.1:18085/health` 三次失败（30s 内）→ BLOCKED
  - `com.hermes.localmodel.llama-27b.plist` 是 `RunAtLoad=false, KeepAlive=false`（demand 模式），5:00AM 时未启动
  - 主公 8:20AM 手动 `launchctl start com.hermes.localmodel.llama-27b` 后 fallback run 成功（验证假设：prewarm 是真因）
- **主公 pivot**：选 A llama 全部卸载，统一用 Ollama（2026-06-24 08:30）

## 当前部署状态（已实测）

| 端口 | 进程 | 状态 | 模型 |
|---|---|---|---|
| **11434** (Ollama) | `ollama serve` PID 22540 (Ollama Mac App) | **常驻**（开机自启） | `hermes-baihu-qwen36-27b-mtp:131k` (17GB) + `bge-m3` (1.2GB) |
| 18085 (llama-server) | `llama-server` PID 53270 | demand 模式 | qwen27b Q4_K M |
| 18088 (embedding llama) | — | **已关**（6-20 切 Ollama） | — |

**Ollama cold/warm load 实测**（cron prewarm 必须考虑）：
- Cold start（首次 chat）: **12.6s**（模型 17GB 加载 + Metal GPU init）
- Warm（已 load）: **1.7s**

**prewarm 必须 timeout ≥ 90s** 覆盖 cold start。

## 朱雀研究输出（Z4）

派工 brief 必含 6 段：

1. **Ollama 27B model 选型结论**（`hermes-baihu-qwen36-27b-mtp:131k`）
2. **llama-27b plist 卸载 + 归档步骤**
3. **config.yaml 改点清单**（3 处同 6-20 embedding recipe）
4. **dispatcher prewarm_27b() 改 Ollama 端点**
5. **验证设计**（Ollama cold/warm + dispatcher 5:00AM cron + baihu 端到端）
6. **派给青龙的执行 brief 全文**

## 青龙执行 brief 必填段

### prewarm_27b() 新实现（替代 line 217-233）

```bash
prewarm_27b() {
    local max_tries=3
    local i
    for i in $(seq 1 $max_tries); do
        # Step 1: daemon 健康 (常驻 Ollama Mac App)
        if ! curl -sf --max-time 5 http://127.0.0.1:11434/api/version >/dev/null 2>&1; then
            log "Ollama daemon down (try $i/$max_tries), retrying"
            sleep 5
            continue
        fi
        # Step 2: 触发 27B model cold load（max-time 90s 覆盖首次加载）
        if curl -sf --max-time 90 http://127.0.0.1:11434/v1/chat/completions \
            -H "Content-Type: application/json" \
            -d '{"model":"hermes-baihu-qwen36-27b-mtp","messages":[{"role":"user","content":"ping"}],"max_tokens":3}' \
            >/dev/null 2>&1; then
            log "Ollama 27B pre-warmed (try $i/$max_tries, model=hermes-baihu-qwen36-27b-mtp)"
            return 0
        fi
        log "Ollama 27B pre-warm failed (try $i/$max_tries), retrying"
        sleep 5
    done
    log "ERROR: Ollama 27B pre-warm failed after $max_tries tries, aborting"
    return 1
}
```

**关键变化 vs 旧 18085 版本**：
- daemon health → `/api/version`（旧 `/health`，Ollama 没这个 endpoint）
- cold load timeout → 90s（旧 30s；Ollama cold start 12.6s + buffer）
- model name → `hermes-baihu-qwen36-27b-mtp`（旧 `qwen27b`）
- `--sleep-idle-seconds 300` 不需要：Ollama 自带 keep_alive=5m（per `extra_body.keep_alive` in config.yaml line 63）

### Broken pipe retry 段（line 479）

`prewarm_27b || true` 不变（函数名不变，自动用新实现）。

### plist 卸载 + 归档

```bash
# Step 1: launchctl bootout
launchctl bootout gui/$UID "$HOME/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist" 2>/dev/null || true

# Step 2: 归档 plist 到 runtime dir（per AE-12 runtime artifacts 不 commit）
mkdir -p "$HOME/.hermes/reports/agent_artifacts/2026-06-24/old_llama_plist/"
cp "$HOME/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist" \
   "$HOME/.hermes/reports/agent_artifacts/2026-06-24/old_llama_plist/"

# Step 3: 删除 plist（tracked file 删除 = 必须 commit，per AE-12）
rm "$HOME/.hermes/config/launch_agents/com.hermes.localmodel.llama-27b.plist"
```

**不**动 `com.gbrain.mcp.plist` / 任何其他 plist。

### config.yaml 改点（3 处同 6-20 embedding recipe）

| 位置 | 段 | 状态 |
|---|---|---|
| config.yaml lines 56-70 | `providers.ollama` | **已就绪** — `api: http://127.0.0.1:11434/v1`, models 含 bge-m3 + hermes-baihu-qwen36-27b-mtp（已合并为 qwen27b:latest tag） |
| config.yaml | `providers.llama` + `model_profiles[name=llama]` | **已删除**（commit `ace3ce26` rename llama→ollama + `f21b9825` baihu 27B fallback → Ollama） |
| ~/.gbrain/config.json | `provider_base_urls.llama-server` | **已就绪** — `http://127.0.0.1:11434/v1`（6-20 改过） |
| ~/.hermes/config/launch_agents/ | `com.hermes.localmodel.llama-27b.plist` | **已卸载** + git rm（commit `6d24b3d7`）  |

**关键变更**：providers.llama + model_profiles.llama 两段在 2026-06-20 后已从 config.yaml 删除（不是改名，是删掉）。Ollama 对应的 `providers.ollama` 段（line 56-70）永续运行。

**6-20 实战教训**：第三处 `~/.gbrain/config.json` 不在 git tracked，brief 容易漏列——青龙必须 `grep -rn '18088\|llama-server' ~/.gbrain/` 主动发现。

## 验证设计（brief 必填）

```bash
# 1. Ollama 27B 端到端
curl -sf --max-time 90 http://127.0.0.1:11434/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"hermes-baihu-qwen36-27b-mtp","messages":[{"role":"user","content":"ping"}],"max_tokens":3}' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["choices"][0]["message"]["content"] is not None; print("PASS Ollama 27B")'

# 2. dispatcher 语法
bash -n "$HOME/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh"

# 3. dispatcher prewarm 函数 dry-run
bash -c 'source <(sed -n "217,233p" "$HOME/.hermes/scripts/cron/no_agent/auto_evolution_dispatcher.sh"); prewarm_27b'

# 4. 18085 端点 grep 必须 0 命中
grep -rn '127.0.0.1:18085\|18085' "$HOME/.hermes/scripts/" "$HOME/.hermes/config/" 2>/dev/null | grep -v "old_llama_plist\|README" | head -5
# 期望: 空（除非有合理 fallback 引用）

# 5. cron 明早 5:00AM 自动验证
# 期望: status.json phase=final_success / final_no_change
```

## 落地 commit

```bash
# 1. add
git add scripts/cron/no_agent/auto_evolution_dispatcher.sh \
        config/launch_agents/com.hermes.localmodel.llama-27b.plist \
        config.yaml

# 2. 2 件套 path 抽查（必须只动 allowed_files）
git show --stat HEAD --name-only  # 改后
git diff --cached --stat              # 改前 stage

# 3. review_gate auto commit
CODEX_REVIEW_PATHS='scripts/cron/no_agent/auto_evolution_dispatcher.sh,config.yaml,config/launch_agents/com.hermes.localmodel.llama-27b.plist' \
CODEX_REVIEW_AUTO_COMMIT_PATHS='...' \
bash scripts/review_gate.sh --tier medium --uncommitted
```

## 关键经验（派工防御）

1. **dispatcher prewarm_27b() 是 cron 启动链路的关键 pin**——任何 local model pivot (port / endpoint / model name) **必须**同步改，否则 5:00AM 自动进化 cron **静默** BLOCKED
2. **Ollama cold load 12.6s**——prewarm timeout 必须 ≥ 90s，旧 30s 不够
3. **Ollama 没 `/health` endpoint**——daemon 健康用 `/api/version`；旧 llama-server 的 `/health` 假设要改
4. **`com.hermes.localmodel.llama-27b.plist` 卸载是 untrack 改动**——必须在主 commit 里 `git rm`，否则 plist 留在 git history 但 launchd 不再管理它
5. **`~/.gbrain/config.json` 仍 hardcode 18088/18085**（gbrain 启动时读该文件，**不**是数据库）——青龙 grep 必查
6. **Ollama Mac App 自动 keep_alive=5m**（per config.yaml `extra_body.keep_alive`）——不再需要 `--sleep-idle-seconds 300` 防 idle unload
7. **tracked file 改动 = 必须 commit**（AE-12）——`config.yaml` 改 base_url + plist 删除 + dispatcher 函数重写都是 git tracked source 改动

## Cross-ref

- AE-15 dispatcher prewarm 端点必须随 model pivot 同步改（auto-evolution §Pitfalls 2026-06-24）
- AE-12 tracked file 改动 = 必须 commit
- AE-10 派工后立即 review+commit 时效铁律
- `references/ollama-embedding-replacement-2026-06-20.md` — embedding 18088 → Ollama 完整 recipe
- `references/27b-broken-pipe-delegate-path.md` — 27B 长任务中后段 Broken pipe 处理
- `references/model-tiers.md` — 27B endpoint 改 18085 → 11434 后 SKILL.md 同步更新

## 失败信号（命中其一就是 dispatcher 没同步改）

- 5:00AM cron `phase: prewarm_failed`
- `~/.hermes/reports/agent_artifacts/<date>/auto_evolution_*.status.json` 出现 `prewarm_failed`
- `127.0.0.1:18085/health` 连续 30s 内 3 次失败
- Ollama 11434 正常 + 27B 模型已下载但 dispatcher 仍 hardcode 18085
- `com.hermes.localmodel.llama-27b.plist` 已被 bootout 但 `prewarm_27b()` 仍引用 18085
