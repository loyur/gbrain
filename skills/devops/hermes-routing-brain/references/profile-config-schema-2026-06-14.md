# Profile `config.yaml` 真实 Schema（2026-06-14 踩坑纪要）

> 派工 brief 涉及改 profile model / fallback / provider 时，**只**依赖本表给出的实际字段；不要凭 yaml 文件结构直觉写"model.fallback_provider"等已废弃字段。

## 1. 已废弃的字段（DEAD keys，**代码不读**）

```yaml
model:
  default: glm-5.1
  provider: zai
  fallback_provider: zai          # ← DEAD，写了等于没写
  fallback_model: glm-5-turbo     # ← DEAD，写了等于没写
```

**根因**：`get_fallback_chain()`（`hermes-agent/agent/model_resolver.py` 或类似位置）**只**读顶层 `fallback_model` / `fallback_providers`，**不**递归 `model.fallback_*`。

**症状**：brief 写"改 `model.fallback_provider` 为 opencode-go" → 执行者写完跑通配置 YAML 校验，但**实际 fallback 行为没变**（用 `hermes --profile <p> fallback ls` 验证仍返回原值）。

## 2. 真实生效的字段

```yaml
# 顶层（profile config.yaml 根级，不在 model: 段下）
fallback_model: {provider: opencode-go, model: deepseek-v4-flash}
# 或多 fallback 链
fallback_providers:
  - {provider: opencode-go, model: deepseek-v4-flash}
  - {provider: zai, model: glm-5-turbo}
```

**新版 brief 模板**（写 fallback 改动时用）：

```markdown
## 目标配置
fallback_model: {provider: <name>, model: <name>}
# （顶层，不在 model: 段下）
```

**验证命令**：

```bash
hermes --profile <p> fallback ls
# 期望：列出主模型 + 1 条或 N 条 fallback 链
```

## 3. Provider 名真相源：`~/.hermes/config.yaml` 的 `providers:` 段

| Provider 显示名 | config.yaml provider key | 备注 |
|---|---|---|
| 智谱 GLM | `zai` | **不是 `glm` / `bigmodel`**；`key_env: GLM_API_KEY`；`api: open.bigmodel.cn/api/coding/paas/v4`；models: `glm-5.1`, `glm-5-turbo`, `glm-4v-flash` |
| 智谱 MAAS | `zhipu` / `ZHIPU_API_KEY` env | 5 个 profile 都有；与 GLM 关系待确认 |
| OpenAI Codex OAuth | `openai-codex` | 白虎 / 朱雀用 |
| Gemini | `google-gemini-cli` | standard-tier（2026-06-18 后 AI Pro 权益迁移 Antigravity） |
| 讯飞 MAAS | `xunfei` / `XUNFEI_API_KEY` | OpenAI-compatible，`api: maas-coding-api.cn-huabei-1.xf-yun.com/v2` |
| 联通云 | `unicom-cloud` / `UNICOM_CLOUD_API_KEY` | kimi-k2.6（1M context） |
| opencode-go | `opencode-go` / `OPENCODE_GO_API_KEY` | deepseek-v4-flash default |
| Z.AI (zcode) | `zcode` | 待接入；OpenAI-compatible，`api: api.z.ai/api/coding/paas/v4` |

**找正确 key**：`grep -E "^[a-z_-]+:$" ~/.hermes/config.yaml | head` 查 provider 列表。

## 4. Profile .env 与 global `.env` 的合并顺序

`profiles/<p>/.env` 是 profile 启动时**主 .env 之上的叠加**（不是替换）。

**关键**：
- 主 `~/.hermes/.env` 有 `OPENCODE_GO_API_KEY=***`，`profiles/qinglong/.env` 里如果**显式设置** `OPENCODE_GO_API_KEY=***` → 覆盖主
- 如果 profile .env 里**注释掉** `OPENCODE_GO_API_KEY=*** (#)` → 主 .env 仍生效
- `python-dotenv` 行为：profile .env 是覆盖层，**注释行不覆盖**——这是派工 brief 派去"明文清理"任务时的标准做法

## 5. `disabled_toolsets` 真实选项清单

`profiles/<p>/config.yaml: agent.disabled_toolsets: [a, b, c]` 中可用的工具集名（2026-06-14 调研）：

```
web, browser, code_execution, vision, image_gen, tts,
memory, session_search, clarify, delegation, cronjob,
messaging, computer_use
```

**玄武 wiki profile 默认禁用**：`web, browser, code_execution, vision, image_gen, tts, memory, session_search, clarify, delegation, cronjob, messaging, computer_use`（13 个全禁）—— 这是**玄武**SOUL "不抢派工/不执行业务"边界的实施。

**启用 delegation 工具集**（如要让玄武走 sub-agent override）= 修改该列表，但**会**触发"玄武越界"争议，**不**建议。

## 6. 完整改 model/fallback 派工 brief 模板

```markdown
## 派工 — <profile>

### 目标配置
~/.hermes/profiles/<p>/config.yaml 的 model 段与顶层 fallback_model：

```yaml
model:
  default: <new default model>
  max_tokens: <token>
  provider: <provider name from ~/.hermes/config.yaml providers:>

# 顶层（不在 model: 段下）
fallback_model: {provider: <provider>, model: <model>}
```

### 任务边界
✅ 允许:
- 改 ~/.hermes/profiles/<p>/config.yaml（仅 model 段 + 顶层 fallback_model）
- chmod 600 保持
- 跑 YAML 合法性校验
- 跑最小功能验证：`hermes --profile <p> -z "Reply with exactly: OK"`
- 跑 `hermes --profile <p> fallback ls` 确认 fallback 链正确

❌ 禁止:
- 改其他 profile 的 config.yaml
- 改 ~/.hermes/config.yaml（除非新增 provider 段；走独立 review）
- 改 profiles/<p>/.env（key 已在）
- 改 hermes-agent 仓库
- 用 `model.fallback_provider` / `model.fallback_model`（DEAD keys）
- 跑 `git add -f profiles/<p>/config.yaml`（profiles/ 在 .gitignore）

### 验收
1. model.default / model.provider 正确
2. fallback_model 在顶层（结构化）
3. `hermes --profile <p> fallback ls` 显示新 fallback 链
4. `hermes --profile <p> -z "OK"` 返回 OK
5. chmod 600 保持
6. 不 commit
```

## 7. 关键引用

- Pitfall 28（已存 routing brain SKILL.md）：派工 brief 涉及 profile 模型/fallback → 大象必先 `read_file` 复验
- `references/role-routing-2026-06-14.md`：profiles/ 在 .gitignore → 改动不 commit
- `hermes-config-mgmt` skill：provider 注册与迁移案例
