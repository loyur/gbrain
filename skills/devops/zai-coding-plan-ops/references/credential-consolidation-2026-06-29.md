# 2026-06-29 GLM Credential 统一清理

## 背景

主公测试 3 个 token 对 `api.z.ai` 的连通性：

| token | api.z.ai | 结果 |
|---|---|---|
| zcode-coding-plan (b95db8...QOsU) | ❌ 429 | Rate limit |
| ZHIPU_API_KEY (0053ab...i5iP) | ❌ 401 | Auth failed |
| GLM_API_KEY env var | ❌ 未设置 | — |

主公指令："glm统一走coding plan的baseurl和key，其他的删掉"

## 清理结果

### 删除
- **ZHIPU_API_KEY**（`0053abe0452e472eb4eb8626dc3f814d.xdF2c3mMG1lEi5iP`）：从 4 个 profile 的 .env 全部删除（qinglong/zhuque/baihu/xuanwu）

### 标准化
- **GLM_API_KEY** 全部统一为 coding plan key（`b95db8ee48224805a5b35688e6819077.RyobZ8E2COw8QOsU`）
- 修正 qinglong profile 旧 key（`ae03d375ab6b4c4cb782e598c475689e.8iEmcmFIZrOXnPvx` → coding plan key）

### 新增
- `profiles/default/.env`：之前不存在，新建写入 GLM_API_KEY

### 现状（清理后）

| profile | GLM_API_KEY | ZHIPU_API_KEY |
|---|---|---|
| default | b95db8...QOsU ✅ | (无) ✅ |
| qinglong | b95db8...QOsU ✅ | (无) ✅ |
| zhuque | b95db8...QOsU ✅ | (无) ✅ |
| baihu | b95db8...QOsU ✅ | (无) ✅ |
| xuanwu | b95db8...QOsU ✅ | (无) ✅ |

## 遗留问题

所有 GLM 模型（glm-4.7/5.2/5-turbo）在 coding plan endpoint 上仍报 429（速率/配额限制）。ZHIPU_API_KEY（401）和 GLM_API_KEY 未设置的问题已解决，但 429 需要主公在 z.ai 平台确认配额。

---

## 第二次清理（2026-06-29 同日下午 — 统一 key）

主公验证 3 个 token 仍不通后，给出统一方案：

**指令**："所有glm统一用glm coding plan的baseurl，key统一用ae03d375ab6b4c4cb782e598c475689e.8iEmcmFIZrOXnPvx"

### 变更

| item | before | after |
|---|---|---|
| `auth.json` zcode-coding-plan key | b95db8...QOsU | ae03d3...nPvx |
| `auth.json` GLM_API_KEY base_url | `api.z.ai/api/coding/paas/v4` | `open.bigmodel.cn/api/coding/paas/v4` |
| `auth.json` GLM_API_KEY fingerprint | sha256:9d86... | 已清除 |
| `~/.zshrc` GLM_API_KEY | (未设置) | 已写入 |

### 同时澄清的信号

主公明确：429 是**临时算力不足**（"只是模型端卡住了，临时性算力不足"），不是 key/baseurl 配置问题。额度 99% 可用。**不**做 credential 轮换。等待算力恢复后会自行恢复。
