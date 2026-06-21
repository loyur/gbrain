# 派工前 profile config 新鲜度校验（2026-06-16 实战）

> 派工前必 `cat ~/.hermes/profiles/<p>/config.yaml` 校验实际模型与 disabled_toolsets，禁凭过期 memory 派工。

## 核心规则

派工 brief 写"派 <profile>"之前：

```bash
cat ~/.hermes/profiles/<p>/config.yaml
```

读关键字段：

- `model.default`
- `model.provider`
- `model.fallback_provider` / `model.fallback_model`
- `agent.disabled_toolsets`（看 terminal / file / web / delegate / skills / cronjob / kanban 等是否可用）

**对比 memory**：

- memory 里有"<profile> 不可用 / 故障 / 已切"等历史记录 → 必校验
- memory 与 actual config 不一致 → 立即按 actual config 派工，**禁止凭 memory 派工**

## 实战背景（2026-06-16 Haystack wiki 编译错派）

### 错的派工

大象凭 memory 铁律"玄武 unicom-cloud 不可用 → wiki 改派 qinglong"派 qinglong 跑 Haystack 文章 wiki 编译。

**实际 config**：

```yaml
# ~/.hermes/profiles/xuanwu/config.yaml
model:
  default: glm-4.7
  provider: zai
  fallback_provider: deepseek
  fallback_model: deepseek-v4-flash
```

玄武早在 6-11 已切 `zai/glm-4.7`+`deepseek-v4-flash` 兜底，memory 仍写 6-15 故障记录。

**主公纠正**："玄武模型不是改了吗？"

### 正确的派工流程

```bash
# 派工前
cat ~/.hermes/profiles/xuanwu/config.yaml
# → model.default=glm-4.7, provider=zai, fallback=deepseek-v4-flash
# → 玄武当前可用

# 派工 brief 加段
### 目标 profile config 校验
- `cat ~/.hermes/profiles/xuanwu/config.yaml` 输出关键字段：
  - model.default: glm-4.7
  - model.provider: zai
  - model.fallback_provider: deepseek / model.fallback_model: deepseek-v4-flash
  - agent.disabled_toolsets: [browser, code_execution, vision, image_gen, tts, memory, delegation, cronjob, messaging, computer_use]（注意：terminal / file / web / skills / kanban **可用**）
- 校验结论：玄武当前可用
- memory 漂移检查：旧 memory "unicom-cloud 不可用" 已过期（6-11 切 zai），需更新

# 派工 brief 写明派玄武
### 角色与通道
- 角色：玄武 (xuanwu)
- 通道：直派
- 载体：delegate_task
```

## memory 漂移信号

命中其中任一就要警觉 → 立即 `cat config.yaml` 校验：

1. memory 里写"<profile> 不可用 / 故障 / 已切" 超过 7 天没刷新
2. 涉及 model/provider/fallback 的 memory 表述与任何 `config.yaml` 不一致
3. 主公提到"X 改了" / "X 不是改了吗" → 立即 `cat config.yaml` 校验
4. 同 profile 之前派工失败过，但错误类别是 `Unknown provider` / `401` / `Model not found` → 可能是 model 迁移了
5. 多次会话/任务间隔 > 7 天 → profile config 可能变更过

## 5 个 profile 当前模型（2026-06-16 实测）

| Profile | model.default | provider | fallback_provider | fallback_model | 备注 |
|---|---|---|---|---|---|
| `default`（大象） | MiniMax-M3 | minimax | - | - | 主会话 |
| `qinglong`（青龙） | - | - | - | - | 调 zcode/GLM-5.2，详见 `references/role-routing-2026-06-14.md` |
| `zhuque`（朱雀） | - | - | - | - | 调 zcode/GLM-5.2，详见 `references/role-routing-2026-06-14.md` |
| `xuanwu`（玄武） | glm-4.7 | zai | deepseek | deepseek-v4-flash | **Wiki 编译主体**（6-11 切）|
| `baihu`（白虎） | - | - | - | - | 详见 `references/role-routing-2026-06-14.md` |
| `qingshe`（青蛇） | - | - | - | - | 简单 repo-contained 执行，详见 `references/role-routing-2026-06-14.md` |

> **Note**：青龙/朱雀/白虎/青蛇的具体模型配置参考 `references/role-routing-2026-06-14.md`，本表仅列出大象与玄武的实测值。

## 派工 brief 模板（必加段）

```markdown
### 目标 profile config 校验
- `cat ~/.hermes/profiles/<p>/config.yaml` 输出关键字段：
  - model.default: <X>
  - model.provider: <Y>
  - model.fallback_provider: <Z> / model.fallback_model: <W>
  - agent.disabled_toolsets: [...]
- 校验结论：<profile 当前可用/不可用，理由>
- memory 漂移检查：<memory 表述与 actual config 是否一致；如有漂移，按 actual config 派工并 crystallize 时上报>
```

## 反例信号（命中其中任一就要警觉）

1. 派工 brief 没贴 `cat ~/.hermes/profiles/<p>/config.yaml` 的输出
2. 派工 brief 直接写"派 X" 但 X 在 memory 里被标"不可用"
3. 主公说"玄武/青龙/朱雀/白虎/青蛇 改了/切了/恢复了"——立即校验
4. 多次会话/任务间隔 > 7 天 → profile config 可能变更过

## 与相关 Pitfall 的关系

- **Pitfall 42**：wiki 任务误派青龙（按动作误派）
- **Pitfall 45**：profile primary provider 失败但 fallback 不触发（派工后被动修法）
- **Pitfall 56（本文件）**：派工前**主动**校验 profile config（派工前主动防御）

三者互补：

- Pitfall 42 = 改派方向错（语义错）
- Pitfall 45 = 派工后 provider 失败（被动）
- Pitfall 56 = 派工前未校验（主动）

## 实战工作流（推荐）

```bash
# 1. 派工前
cat ~/.hermes/profiles/<p>/config.yaml

# 2. 校验关键字段
# model.default / provider / fallback_provider / fallback_model
# agent.disabled_toolsets

# 3. 对比 memory（看是否漂移）
grep -E "unicom-cloud|deepseek|<p>" ~/.hermes/memory.md  # 或 read memory

# 4. 如漂移 → 按 actual config 派工 + crystallize 时上报

# 5. 派工 brief 加段（见模板）

# 6. 派工

# 7. fresh verification 2 件套（件套 1：角色汇报 + 件套 2：path 抽查）

# 8. 收口 crystallize（如触发）
python3 -m skills.rainevo.cli crystallize --task "<task>" --verdict pass --conclusions "派工前 profile config 校验；玄武当前 zai/glm-4.7 可用；memory 漂移已上报" --domain process
```

## 教训

派工错路往往是"凭 memory 派工"导致。memory 是历史快照，profile config 是当前状态。派工前**必校验 actual config**——这是大象派工前最容易忽略的一步。

---

## 实战 2：玄武 profile primary 缺 key → 显式 override 跑通 deepseek 兜底（2026-06-16）

> 第一次校验后**仍可能**发现 primary provider 真的不可用（如 6-16 玄武 `zai` 缺 `GLM_API_KEY`），此时需要显式 override 而**不是**降级派其它 profile。

### 现象

派工前 `cat config.yaml` 已校验 → 发现玄武：

```yaml
model:
  default: glm-4.7
  provider: zai                  # ← primary
  fallback_provider: deepseek    # ← fallback
  fallback_model: deepseek-v4-flash
```

派工时：

```bash
hermes --profile xuanwu --cli --yolo -z "..."
# ❌ Provider 'zai' is set in config.yaml but no API key was found.
#    Set the GLM_API_KEY environment variable, or switch to a different provider with `hermes model`.
```

**fallback 没自动触发**——hermes CLI 在 primary 缺 key 阶段直接报错退出，**不**进 LLM 调用链，fallback 也就没机会上场。这是 Pitfall 45（fallback 不触发）的具体表现。

### 修法：显式 `--provider` + `--model` override

```bash
# 显式走 fallback 配置（必须同时给 --provider 和 --model，缺一报另一错）
hermes --profile xuanwu --provider deepseek --model deepseek-v4-flash --cli --yolo -z "<brief>"

# 显式走非 config 内的其它 provider（如 deepseek-v4-flash 跑其它 profile 任务）
hermes --profile qinglong --provider deepseek --model deepseek-v4-flash --cli --yolo -z "<brief>"
```

**两个 hermes CLI 行为必须知道**：

1. **`--provider X` 必须配 `--model Y`**（hermes CLI 内部要求；只给 `--provider` 不给 `--model` 会报 `--provider requires --model`）
2. **fallback 在 primary 启动失败时**不自动级联——必须显式 override

### 验证 workaround 真的跑通：smoke test 模板

派工前不知道 override 是否工作？跑一次最小 smoke（3 项验证）：

```bash
hermes --profile <p> --provider <X> --model <Y> --cli --yolo -z "smoke 验证: 你是 <profile> profile. 验证 3 件事并以 markdown 表格回传:
1) 当前实际模型（从 ~/.hermes/profiles/<p>/config.yaml 读 model.default + 实际请求时用的 model）
2) 板块文件总数: 'ls <某个常驻路径> | wc -l'
3) 最近修改的 1 个 .md 文件名 + frontmatter.title 字段
**禁止**: 编译/写文件/改 _index/跑 review gate。最小消耗。
回传格式: 3 行 markdown 表格。" 2>&1 | tail -40
```

实战结果（2026-06-16 玄武 deepseek override）：

| 验证项 | 结果 |
|---|---|
| 1) 模型配置 vs 实际 | config `model.default` = `glm-4.7`, fallback = `deepseek-v4-flash`. 本次会话实际使用 **deepseek-v4-flash** — 首次请求走兜底，验证通过 |
| 2) 板块文件总数 | **293**（+3 自上轮 qinglong 写 Haystack 后的增量）|
| 3) 最近修改非索引 .md | `wx-2026-06-16-Haystack-RAG2-0-deepset-开源框架.md`（title 字段正确）|

3/3 验证通过 → workaround 真的跑通 → 可以用同模式派正式任务。

### 玄武 deepseek override 适用条件

- ✅ **适用**：玄武派工但 `zai` 缺 key；fallback API 已知 alive（curl 探活 200）
- ❌ **不适用**：fallback 也没配 key / API 也挂了 → 降级派其它 profile（青蛇/青龙/白虎）
- ❌ **不适用**：primary key 突然失效且 fallback 完全没配 → 大象自己收口（如 0 LLM 操作）或派朱雀出方案（如需决策）

### 与 Pitfall 45 / 56 的关系

- **Pitfall 45**：profile primary 失败但 fallback 不触发（**派工后**被动修法——本次触发）
- **Pitfall 56**：派工前**主动**校验 config（**派工前**主动防御）
- **本实战 2**：派工前校验发现 primary 坏 → 显式 override 跑通 fallback（**派工中**主动绕路）——三段形成完整链路：派工前校验 → 派工中绕路 → 派工后 fallback 修

### 玄武派工决策树（2026-06-16 实战总结）

```
派玄武前:
  1. cat ~/.hermes/profiles/xuanwu/config.yaml
     ↓
  2. primary provider 是否有 key?
     ├─ 有 → `hermes --profile xuanwu --cli --yolo -z "..."`（默认路径）
     └─ 无 → 走 fallback override:
            ├─ fallback API 已知 alive → `hermes --profile xuanwu --provider <fallback_provider> --model <fallback_model> --cli --yolo -z "..."`
            └─ fallback 也不可达 → 降级派青蛇/青龙/朱雀（按任务语义）
```
