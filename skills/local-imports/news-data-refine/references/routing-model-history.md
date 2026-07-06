# 路由规则 & 模型选型历史记录

> 此文件记录 postcrawl_refine.py 路由和模型相关的 session 级发现。
> 主 SKILL.md 为类级知识，此文件为具体调试过程和决策依据。

## 路由修复（2026-06-26）

### 问题
<!-- 2026-07-06 路径已迁移至 daily-info/，此处为历史记录 -->
`postcrawl_refine.py` 的 `ROUTING_MATRIX` 和 `route_category()` fallback 硬编码了 `({"jiuyan"}, set(), "韭研公社")` 和 `({"jinfutou_zsxq"}, set(), "金斧头")`，但 `macraw/finance/raw/` 下没有这两个目录。

### 修复
1. 从 ROUTING_MATRIX 删除两条硬编码
2. jiuyan 改为: 检查 llm_preprocess.category 是否匹配已有目录 → 匹配则用该目录，否则 fallback 到 "其他新闻"
3. jinfutou 改为: 全部 fallback 到 "其他新闻"

### 已有目录列表（2026-06-26 验证）
AI板块, AI算力, QMT实盘, archive, auto_investing_learning, finance, learnings, procedures, stock, 个股分析, 交易规则, 其他新闻, 半导体板块, 参考杂项, 宏观分析, 宏观研究, 市场热点, 投资复盘, 散户情绪, 新能源, 新能源板块, 方法论, 材料, 消费医药, 知识星球, 研报政策, 系统运维, 群围观记录, 行业研究, 雪球

---

## 模型测试记录（2026-06-26）

### 第一轮测试（12:00-16:00）→ 误判为不可用

| 模型 | 现象 | 误判原因 |
|---|---|---|
| deepseek-v4-flash | ✅ 正常 | — |
| 讯飞 astron-code-latest | 返回空 content | 仅测了一次，内容为 `""`，没做不同 prompt 的多次测试 |
| glm-4.7 via zai | 30s read timeout | timeout 太短（30s），且用了 `ZHIPU_API_KEY` env var（实际应该用 auth.json credential_pool.zai 的 zcode-coding-plan token） |

### 主公纠正后修复（18:30-19:30）

**讯飞**:
- Key 在 workspace/.env（`XUNFEI_API_KEY`），不是 SupremeFormless/.env
- `_load_env_var()` 原来只查两个位置，改成查三个（加 workspace 根 .env）
- 第二次测试（主公坚持）发现: astron-code-latest 返回正常内容，但带 `reasoning_content` 字段（thinking）。需设 `reasoning_effort: "none"` 禁用。
- 之前空内容可能是特定 prompt/内容组合导致的，不是模型本身的问题

**glm-4.7**:
- 青龙 glm-5.2 用 `provider: zai`，base_url = `open.bigmodel.cn/api/coding/paas/v4`
- 认证用 auth.json credential_pool.zai 中的 `zcode-coding-plan`（priority 0），不是 ZHIPU_API_KEY
- 关键值: `access_token` 直接可用，base_url 已包含
- 30s timeout 不够 → 加到 60s
- 也需设 `reasoning_effort: "none"` 禁用 thinking

### 最终验证结果

| 模型 | 路线 | timeout | disable_reasoning | Key 来源 |
|---|---|---|---|---|
| 讯飞 astron-code-latest | ✅ 可用 | 30s | ✅ | `_load_env_var("XUNFEI_API_KEY")` → workspace/.env |
| glm-4.7 | ✅ 可用 | 60s | ✅ | `auth.json → credential_pool.zai → zcode-coding-plan token` |
| deepseek-v4-flash | ✅ 主力 | 30s | N/A | `_load_env_var("DEEPSEEK_API_KEY")` |

### 教训
1. **模型测试要多轮多 prompt** — 一次空内容不意味着模型不可用
2. **API key 来源要查全** — 先确认 config.yaml 的 `key_env`，再查 auth.json credential_pool、各 .env 文件
3. **base_url 要和 profile 一致** — 不要自己配，看对应 profile（青龙/玄武）的 config.yaml 中 provider 定义
4. **timeout 先设大再优化** — 30s 对某些模型/长内容不够，先设 60s
5. **thinking/reasoning 是常见问题** — 许多国产模型默认输出 reasoning_content，加速/去 thinking 需在 payload 里加 `reasoning_effort: "none"`

---

## _load_env_var 修复

### 问题
原实现只检查 `os.environ` + `skills/SupremeFormless/.env`。但 `XUNFEI_API_KEY` 存在 `workspace/.env`（根目录 `.env`）中。

### 修复
改为按序检查:
1. `os.environ[name]`
2. `WORKSPACE_ROOT / "skills" / "SupremeFormless" / ".env"`
3. `WORKSPACE_ROOT / ".env"`

### .env 文件分布
| 文件 | 包含的 key |
|---|---|
| workspace/.env | XUNFEI_API_KEY, DEEPSEEK_API_KEY（注释指引） |
| SupremeFormless/.env | ZHIPU_API_KEY, KIMI_API_KEY |
| auth.json | credential_pool.zai (zcode-coding-plan token, GLM_API_KEY fingerprint) |

---

## 积压清理时间线（2026-06-26）

| 时间 | 操作 | marker | 结果 |
|---|---|---|---|
| 12:00 | refine-crawl-03 首次运行 | 0→3001 | 500 条，wiki compile 超时 |
| 12:55 | 第一次 manual-backlog limit=30000 | 3001→4347 | 部分处理 |
| 16:39 | 多模型版（glm-4.7 + 讯飞） | 4347→~44610 | glm 超时+讯飞空内容 |
| 18:30 | 简化版（skip_llm + deepseek only） | 44000→44610 | 正常运行 |
| 19:00 | marker 前移 | 44610→53800 | 跳跃到接近已处理位置 |
| 19:30 | 最终版（三模型+disable_reasoning） | 53800→ | 各模型正常工作 |

**教训**: 全量处理前应先:
1. 验证各模型调用（检查 content 非空，不仅看 HTTP 200）
2. 将 marker 前移到接近最新已处理位置（通过文件系统倒推最大 ID）
3. 检查文件存在性再调 LLM（代码优化项，当前 LLM 调用在文件检查之前）
