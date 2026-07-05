---
type: research
title: Hermes MoA 2.0 可行性评估报告
source: 'https://mp.weixin.qq.com/s/QxlNqi7MkvsFJx8AF6wV9Q'
status: draft
created: '2026-06-28T00:00:00.000Z'
ingested_via: 'mcp:put_page'
ingested_at: '2026-06-28T10:44:13.158Z'
source_kind: 'mcp:put_page'
tags:
  - hermes
  - infrastructure
  - moa
  - research
confidence: medium

# Hermes MoA 2.0 可行性评估报告

**研究日期：** 2026-06-28
**研究者：** 朱雀
**状态：** 知识库备用 — 主公暂不启用

---

## 结论：一句话总结

**值得引入，但仅限朱雀 profile 试跑。** 主公已确认暂时不用，原因：GLM 和 OpenAI 均为订阅制，MoA 额外调用可能增加订阅压力。方案存入知识库备用。

---

## 推荐方案（三档搭配，如未来启用可参考）

### 方案 A（推荐优先 🥇）：朱雀专属 —「gpt-5.5 参考 → gpt-5.5 聚合」
| 角色 | Provider | 模型 | 成本 |
|------|----------|------|------|
| 参考1 | `openai-codex` | `gpt-5.5` | 已订阅，$0 |
| 参考2 | `opencode-go` | `deepseek-v4-pro` | 免费按量额度，~$0 |
| 聚合 | `openai-codex` | `gpt-5.5` | 已订阅，$0 |

- 理由：参考=朱雀本身主模型 gpt-5.5，聚合=同一模型 → 不跨 provider 增加密钥复杂度
- 加 deepseek-v4-pro 作为第二参考视角，官方推荐组合之一
- **预估受益：** 朱雀方案质量提升 5-8%

### 方案 B（覆盖全 profile 🥈）：自洽型 —「glm-5.2 参考 → glm-5.5 聚合」
| 角色 | Provider | 模型 | 成本 |
|------|----------|------|------|
| 参考1 | `zai` | `glm-5.2` | 知谱订阅内，$0 |
| 参考2 | `deepseek` | `deepseek-v4-flash` | 免费按量，~$0 |
| 聚合 | `zai` | `glm-5-turbo` | 知谱订阅内，$0 |

- 适用于青龙执行任务（L2-L3）+ 玄武的 Wiki 编译
- **预估受益：** 3-6%

### 方案 C（最强质量 🥉）：跨 provider —「gpt-5.5 + DeepSeek V4 Pro → Opus 4.8」
官方推荐配置，但需 OpenRouter 付费。**搁置，主公特批才启用。**

---

## 实施路径（备用参考）

```yaml
# 在 ~/.hermes/profiles/zhuque/config.yaml 追加
moa:
  default_preset: zhuque-moa
  presets:
    zhuque-moa:
      reference_models:
        - provider: openai-codex
          model: gpt-5.5
        - provider: deepseek
          model: deepseek-v4-pro
      aggregator:
        provider: openai-codex
        model: gpt-5.5
      reference_temperature: 0.6
      aggregator_temperature: 0.4
      max_tokens: 4096
      enabled: true
```

### 不在 default profile 启用 MoA 的理由
- default profile（大象）目前 deepseek-v4-flash（opencode-go），即将到期后切 glm-5-turbo（zai），MoA 配置增加迁移复杂度
- default profile 承担高频问答 + 分类派工，延迟敏感
- MoA 只对 L3/L4 困难任务有价值，而大象默认只处理 L1 问答/L2 派工

### 不推荐白虎启 MoA
- 本地 ollama + 执行任务，MoA 额外延迟不可接受

---

## 风险边界

| 风险 | 场景 | 应对 |
|------|------|------|
| DeepSeek 免费额度耗尽 | 高频使用参考模型 | 将 deepseek-v4-pro 替换为 deepseek-v4-flash（更便宜） |
| OpenRouter Opus 按量计费 | 方案 C | **不启用**，除非主公特批 |
| Provider 429 | 参考模型失败 | MoA 有**优雅失败**机制，单个参考模型失败不中止整个 turn |
| 聚合模型失败 | 回退到 profile 的 fallback_model | 如朱雀 fallback = deepseek-v4-pro |

---

## 下一步 action（备用）

| 优先级 | Action | 耗时 | 负责人 |
|--------|--------|------|--------|
| P0 | 主公确认方向（已确认暂不用） | — | 已完成 |
| P1 | 朱雀 config 追加 moa 段 | 2 min | 大象 |
| P2 | `/moa` 测试 3 次 | 15 min | 朱雀 |
| P3 | 效果满意后扩展评估青龙试点 | 20 min | 朱雀 |

---

## 关键资料
- 原始文章：https://mp.weixin.qq.com/s/QxlNqi7MkvsFJx8AF6wV9Q
- Hermes 官方 MoA 文档：https://hermes-agent.nousresearch.com/docs/user-guide/features/mixture-of-agents
- 朱雀 profile config：`~/.hermes/profiles/zhuque/config.yaml`
