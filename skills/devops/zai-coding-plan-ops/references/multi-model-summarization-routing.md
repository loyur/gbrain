# 多模型摘要路由 · 实践经验

> 2026-06-26 积压清理任务中实测各模型对金融新闻摘要的可用性。

## 路由策略

news_data 积压数据（28,374 条）按内容长度 + 预摘要分 4 档：

| 难度 | 标准 | 模型 | 实测结果 |
|------|------|------|----------|
| skip_llm | 已有预摘要 summary | 不调 LLM | ✅ 10,574 条秒过 |
| easy | 内容 < 200 字 | 讯飞 astron-code-latest | ✅ 去 reasoning 后正常, ~3s/条 |
| medium | 200-1000 字 | glm-5-turbo (zai coding plan) | ✅ 去 reasoning + timeout=60s, ~8-15s/条 |
| hard | > 1000 字 | deepseek-v4-flash | ✅ 一直正常工作, ~3s/条 |

## 关键发现

### 1. 讯飞 astron-code-latest
- API base: `https://maas-coding-api.cn-huabei-1.xf-yun.com/v2`
- key 在 workspace 根目录 `.env` 中（`XUNFEI_API_KEY`），不在 `skills/SupremeFormless/.env`
- **必须关 reasoning**：不加 `reasoning_effort: "none"` 时返回空 content + reasoning_content，耗时 ~5s
- 关 reasoning 后正常输出摘要，~2-3s/条
- system prompt 不影响；模型对中文摘要任务表现稳定

### 2. glm-5-turbo (zai coding plan)
- endpoint: `https://open.bigmodel.cn/api/coding/paas/v4`
- credential: auth.json → credential_pool.zai[0]（zcode-coding-plan, priority 0）
- token 是 manual 类型（直接存 access_token），不是 env:GLM_API_KEY
- **必须关 reasoning**：不加时超时（30s timeout 不够），加 `reasoning_effort: "none"` + timeout=60s 后 8-15s 返回
- 青龙（qinglong profile）用的 `glm-5.2` 走 same provider + credential
- 注意：config.yaml 的 key_env 是 `GLM_API_KEY`，但 auth.json 中 actual token 存于 zcode-coding-plan

### 3. deepseek-v4-flash
- 最稳的兜底模型，无 reasoning 问题
- 高并发时可能遇到 rate limit（30/min）
- 通过 SF call_llm() 或直调 `https://api.deepseek.com/v1`

### 4. 环境变量加载顺序
`_load_env_var()` 函数应依次检查：
1. `os.environ`（进程环境变量）
2. `skills/SupremeFormless/.env`
3. workspace 根 `.env`

本会话发现 workspace 根 `.env` 有 `XUNFEI_API_KEY`，但原 `_load_env_var` 只查 SupremeFormless 的 .env，需要补查。

## 数据管道注意事项

### Marker 管理
- `state/refine/marker.json` 记录 `last_processed_id`，每轮末尾更新
- 进程被 kill 后 marker 不会回退，需手动前移
- 脚本内 LLM 调用在文件重复检查之前 → 如果 marker 落后已处理位置太多，会浪费大量 LLM 调用

### 路由到现有目录
- 硬编码路由（jiuyan→韭研公社, jinfutou→金斧头）会新建不存在的目录
- 主公要求：只写现有 `macraw/finance/daily-info/` 中的目录，不新建  <!-- 2026-07-06 路径已从 raw/ 迁移至 daily-info/，此处为历史记录 -->
- 解决方案：删除硬编码路由，让无匹配 category 的数据 fallback 到"其他新闻"

## 性能数据

| 指标 | 值 |
|---|---|
| skip_llm 占比 | ~46% |
| 纯 deepseek 全量 | 12-16h |
| 去 reasoning + 多模型 | 预估 5-7h（实测受 glm 超时影响） |
| 纯 deepseek（仅跳过 skip_llm） | 最快方案，~6h |
