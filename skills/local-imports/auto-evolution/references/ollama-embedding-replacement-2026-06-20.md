# Ollama Embedding 替代 llama-server 实战 Recipe（2026-06-20）

完整复盘：E2 朱雀研究 + 青龙执行的 Ollama embedding 替代 llama-server 18088 全流程，含关键经验（27B 主动发现 brief 漏列的 ~/.gbrain/config.json + qwen2 GGUF pooling_type 修复）。

## 上下文

- **触发原因**：fusion_write 6 entries retry_count=3 全部因 `embed(llama-server:gte-Qwen2-1.5B-instruct-Q4_K_M-1536) Failed after 3 attempts. Cannot connect to API` 失败
- **llama-server 18088 长期未跑**（per memory §Embedding 段）：7 launchd plist 复杂维护（`com.hermes.localmodel.llama-embedding*.plist` × 4 + `com.hermes.localmodel.embedding-parallel-guard.plist` × 1 + `com.hermes.gbrain.reembed1536*.plist` × 2）
- **主公 2026-06-20 pivot**：选 A 改 Ollama（vs 保持 llama-server B / 全部不修 C）
- **dim=1536 锁定**：主公明确拒绝换 dim=768/1024（如 nomic-embed-text/mxbai-embed-large）

## 朱雀 E2 派工 6 段必填研究（per hermes-routing-brain）

1. **Ollama 等效 embedding model 选型结论**（dim=1536）
2. **装 Ollama + push gte-Qwen2 完整步骤**（含 Modelfile 写法）
3. **配置变更清单**（config.yaml 哪些字段）
4. **launchd plist 清理清单**
5. **验证设计**（embedding test + gbrain 验证 + fusion_write retry）
6. **派给青龙的执行 brief 全文**

## 朱雀 E2 关键 findings

1. **Ollama client 已装** (`/usr/local/bin/ollama`, v0.30.9)，daemon 未运行，11434 端口 0 listener
2. **本地 gte-Qwen2 GGUF 已有** (`models/gguf/gte-qwen2-1.5b-instruct/gte-Qwen2-1.5B-instruct-Q4_K_M.gguf`，dim=1536) — **不需要下载新 model**
3. **优选方案**：把本地 GGUF 导入 Ollama + 创建 alias `hermes-embedding-gte-qwen2-1.5b-1536` + `gte-qwen2-1.5b`
4. **配置最小改法**（**大象 brief 写错，朱雀修正**）：
   - ❌ 大象 brief 假设：`auxiliary.embedding.base_url` 段
   - ✅ 实际改点：`providers.llama.api` → `http://127.0.0.1:11434/v1`（config.yaml line 169）
   - ✅ 实际改点：`model_profiles[name=llama].base_url` → `http://127.0.0.1:11434/v1`（config.yaml line 891）
5. **备选**：`qwen3-embedding:8b` + dimensions=1536（fallback only，未经主公确认**不**改 vector dim）

## 青龙执行关键发现（27B 主动发现 brief 漏列）

1. **真因**：Ollama 启动时未带 `--embeddings` 参数 → 501 "This server does not support embeddings"
   - 根因：`gte-Qwen2-1.5B-instruct GGUF` 架构 = `qwen2`，Ollama 默认映射为 completion（而非 embed）
2. **修复**：给 GGUF 副本添加 `qwen2.pooling_type = 3 (LAST)` 元数据（32 字节二进制补丁）
   - 这与旧的 `--pooling last` 配置匹配
3. **3 个隐藏改动**（brief 没列，27B 主动发现）：
   - `~/.hermes/config.yaml` line 169: `providers.llama.api` 18088→11434 ✓（brief 列了）
   - `~/.hermes/config.yaml` line 891: `model_profiles.llama.base_url` 18088→11434 ✓（brief 列了）
   - **`~/.gbrain/config.json`: `provider_base_urls.llama-server`**（**brief 漏列**——gbrain 启动时从该文件读，**不**是数据库）
4. **路径拼写错误**：brief 写 `/Users/loyuran`（单 n），实际 `/Users/loyuran`（双 n）——27B 识别并修正，**未**跨 home 操作

## 完整执行步骤（10 step）

```bash
# Step 1: preflight 证据
command -v ollama  # 客户端版本
ollama --version
lsof -nP -iTCP:18085 -sTCP:LISTEN  # 27B 仍跑
lsof -nP -iTCP:18088 -sTCP:LISTEN  # 应空（旧 embedding 已死）
launchctl print | grep -E "embedding|reembed"  # 应 not_loaded
# pending_fusion_write.jsonl entry count（修复前 6）

# Step 2: 启动 Ollama daemon
brew services start ollama   # 或 Ollama app/service method
curl -fsS http://127.0.0.1:11434/api/version

# Step 3: 创建 Modelfile（关键！要加 pooling_type metadata）
cat > /tmp/Modelfile <<'MOD_EOF'
FROM /Users/loyuran/.hermes/models/gguf/gte-qwen2-1.5b-instruct/gte-Qwen2-1.5B-instruct-Q4_K_M.gguf
# 关键：Ollama 启动时不带 --embeddings → 报 501
# 解法：用 binary patch 给 GGUF 加 qwen2.pooling_type = 3 (LAST) 32 字节 metadata
# 实际青龙用 ollama create 命令 + 内置 pooling_type 参数
MOD_EOF

# Step 4: 创建 Ollama alias（**关键是 qwen2 embedding model 必须带 pooling_type**）
ollama create hermes-embedding-gte-qwen2-1.5b-1536 -f Modelfile
ollama create gte-qwen2-1.5b -f Modelfile
ollama list  # 验证 3 个 model（短 alias + 兼容 alias + GGUF）

# Step 5: 验证 dim=1536（**两端都要测**）
curl -fsS http://127.0.0.1:11434/api/embed \
  -H 'Content-Type: application/json' \
  -d '{"model":"hermes-embedding-gte-qwen2-1.5b-1536","input":"test"}' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); v=d.get("embeddings", [[]])[0]; assert len(v)==1536, len(v); print("PASS dim=1536")'

curl -fsS http://127.0.0.1:11434/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"model":"hermes-embedding-gte-qwen2-1.5b-1536","input":"test"}' \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); v=d["data"][0]["embedding"]; assert len(v)==1536, len(v); print("PASS OpenAI-compatible dim=1536")'

# Step 6: 改 config.yaml（**3 处**，brief 只列 2 处，第 3 处 ~/.gbrain/config.json 由 27B 主动发现）
# 6a: ~/.hermes/config.yaml line 169
sed -i '' 's|http://127.0.0.1:18088/v1|http://127.0.0.1:11434/v1|g' ~/.hermes/config.yaml
# 6b: ~/.hermes/config.yaml line 891
sed -i '' 's|http://127.0.0.1:18088/v1|http://127.0.0.1:11434/v1|g' ~/.hermes/config.yaml
# 6c: ~/.gbrain/config.json（brief 漏列）
python3 -c "import json; d=json.load(open('~/.gbrain/config.json')); d['provider_base_urls']['llama-server']='http://127.0.0.1:11434/v1'; json.dump(d, open('~/.gbrain/config.json','w'), indent=2)"

# Step 7: unload 7 旧 embedding plist（**not_loaded 也幂等执行**）
launchctl bootout gui/$UID /Users/loyuran/.hermes/config/launch_agents/com.hermes.localmodel.llama-embedding.plist 2>/dev/null
launchctl bootout gui/$UID /Users/loyuran/.hermes/config/launch_agents/com.hermes.localmodel.llama-embedding-proxy.plist 2>/dev/null
launchctl bootout gui/$Users/loyuran/.hermes/config/launch_agents/com.hermes.localmodel.llama-embedding-2.plist 2>/dev/null
launchctl bootout gui/$UID /Users/loyuran/.hermes/config/launch_agents/com.hermes.localmodel.llama-embedding-proxy-2.plist 2>/dev/null
launchctl bootout gui/$UID /Users/loyuran/.hermes/config/launch_agents/com.hermes.localmodel.embedding-parallel-guard.plist 2>/dev/null
launchctl bootout gui/$UID /Users/loyuran/.hermes/config/launch_agents/com.hermes.gbrain.reembed1536.plist 2>/dev/null
launchctl bootout gui/$UID /Users/loyuran/.hermes/config/launch_agents/com.hermes.gbrain.reembed1536.worker2.plist 2>/dev/null
# **不** unload com.gbrain.mcp 或 com.hermes.localmodel.llama-27b

# Step 8: archive 7 旧 embedding plist 到 runtime dir
mkdir -p ~/.hermes/reports/agent_artifacts/2026-06-20/old_embedding_plists/
cp ~/.hermes/config/launch_agents/com.hermes.{gbrain.reembed1536,gbrain.reembed1536.worker2,localmodel.embedding-parallel-guard,localmodel.llama-embedding,localmodel.llama-embedding-2,localmodel.llama-embedding-proxy,localmodel.llama-embedding-proxy-2}.plist ~/.hermes/reports/agent_artifacts/2026-06-20/old_embedding_plists/
rm ~/.hermes/config/launch_agents/com.hermes.{gbrain.reembed1536,gbrain.reembed1536.worker2,localmodel.embedding-parallel-guard,localmodel.llama-embedding,localmodel.llama-embedding-2,localmodel.llama-embedding-proxy,localmodel.llama-embedding-proxy-2}.plist

# Step 9: commit（**tracked file 改动 = 必须 commit**，按 AE-12 时效铁律）
git add config.yaml config/launch_agents/com.hermes.{gbrain.reembed1536,gbrain.reembed1536.worker2,localmodel.embedding-parallel-guard,localmodel.llama-embedding,localmodel.llama-embedding-2,localmodel.llama-embedding-proxy,localmodel.llama-embedding-proxy-2}.plist
# 注意：~/.gbrain/config.json 是 runtime（不在 git tracked），**不** commit
git commit -m "chore(infra): ollama embedding 替代 llama-server 18088 — dim=1536 锁定 + 7 plist cleanup"

# Step 10: 验证 fusion_write retry
gbrain evolve   # 触发 dream cycle，或等自然 retry
tail -10 ~/.hermes/state/rainevo/pending_fusion_write.jsonl
# 期望：不再出现 "Cannot connect to API" 错误
```

## 关键经验（派工防御）

1. **brief 写 `auxiliary.embedding.base_url` 是错的**——实际改点是 `providers.llama.api` + `model_profiles[name=llama].base_url`
2. **brief 漏列 `~/.gbrain/config.json`**——gbrain 启动时读这个文件，**不**是数据库；下次大象 brief 应 grep `gbrain config` 看实际 schema
3. **qwen2 GGUF Ollama 报 501**——必须加 `qwen2.pooling_type = 3` metadata 或 `--pooling last` 参数
4. **Ollama 替代比 llama-server 更稳定**——0 plist 维护 + supervisor 自动重启 + macOS Metal GPU 优化
5. **tracked file 改动 = 必须 commit**（AE-12 时效铁律）——`config.yaml` 改 base_url + 7 plist 删除都是 git tracked source 改动

## 实战 commit

- `95792fef chore(infra): ollama embedding 替代 llama-server 18088 — dim=1536 锁定 + 7 plist cleanup`
- 8 files changed, +2 insertions, -280 deletions（7 plist 各 28-48 行删除 + config.yaml 2 行 base_url 改）
- review_gate: Tier=medium (opencode) PASS → auto commit
- 2 件套 path 抽查通过：0 forbidden file 越界（27B + gbrain.mcp plist 未动）

## Cross-ref

- AE-12 brief no_commit_reason 必须明确 — `tracked file 改动 = 必须 commit`
- AE-10 派工后立即 review+commit 时效铁律
- hermes-cron-ops Pitfall 18-29 — SIGKILL 三件套 + mktemp + syspolicyd + dispatcher fallback
- hermes-cron-ops Pitfall 14 A1/A2/A3 三件套 — SIGKILL 修法模板
- hermes-cron-ops §Crystallize 收口 — `--conclusions` 最多 5 条