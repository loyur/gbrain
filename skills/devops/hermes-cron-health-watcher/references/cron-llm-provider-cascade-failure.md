# LLM Provider 级联失败：daily_info_compile 案例

## 现场（2026-06-16 08:45）

每日信息汇总-早间 cron 的最后一步 compile 失败，三阶段流水线仅完成前两步：

```
步骤状态：
  ✅ preprocess   (rc=0) — raw 数据预处理
  ✅ append_raw   (rc=0) — 入库到 raw page
  ❌ compile      (rc=1) — LLM 编译失败
```

compile 日志揭示级联失败：

```
[daily_info_compile] Compiling shard batch_2_media/jiuyan/0 (36 items, 49286 chars)
  → xunfei/astron-code-latest
xunfei/astron-code-latest failed: no choices in response:
  {"id":"cht000ddf1d@dx19ecb95e0c1b85f582",
   "model":"astron-code-latest",
   "choices":[{"index":0,"message":{"role":"assistant","content":"","}}]}

  → fallback to zai/glm-4.7
zai/glm-4.7 failed: HTTP 401:
  {"error":{"code":"1000","message":"身份验证失败。"}}

[daily_info_compile] Final reduce failed: Final reduce LLM returned empty content
```

## 流水线架构

```
raw_items (392 items, 2 sources: zsxq=355, jiuyan=37)
  ├─ batch_1_social/zsxq/0-7  (8 shards, 40 items each)
  │    └─ model: 1 shard → deepseek/deepseek-v4-flash (高难度)
  │                7 shards → xunfei/astron-code-latest (常规)
  ├─ batch_2_media/jiuyan/0-1 (2 shards)
  │    └─ model: xunfei/astron-code-latest
  └─ batch_3_data/ → empty (跳过)
       ↓
  Final reduce (3 batch outputs → 1 compiled page)
       ↓
       model: zai/glm-4.7 (primary), deepseek (fallback)
```

## 根因分析

### 直接原因：双模型同时失败

| 层 | 模型 | 错误 | 性质 |
|---|---|---|---|
| 分片（batch_2） | xunfei/astron-code-latest | 返回空 content（content=""） | **API 行为异常**（非网络/限流） |
| 降级（batch_2） | zai/glm-4.7 | HTTP 401 身份验证失败 | **credential 失效** |
| 最终 reduce | zai/glm-4.7 (primary) → deepseek (fallback) | deepseek 也未成功/未重试 | 级联 |

xunfei 空 content 的 `choices[0].message.content=""` 表明 API 正常返回但模型未产出 text — 不是超时、也不是被取消。这可能指向 model-internal 问题（如 xunfei 端灰度更新后行为变化）。

### 间接原因

1. **原始数据污染**：审计发现 raw page 含被禁止的一级章节「小作文/段子群总结」和「当日编译记录」，虽然 provider cascade 是直接失败原因，但 raw 源本身有内容质量问题。
2. **降级链路脆弱**：仅一层降级（zai/glm → deepseek），zai/glm 是 HTTP 401（credential 层失败），降级尝试本身也没走通。

## 诊断命令

```bash
# 1. 读 compile 完整日志
cat /Users/loyuruan/.hermes/logs/cron/no_agent/68f17d30-5b09-471a-94bd-9087b67428e8_20260616_084547.log

# 2. 看 runtime dir 的 stage 产物
ls /Users/loyuruan/.hermes/state/daily_info/2026-06-15/stage_batches/

# 3. 检查 zai/glm credential
hermes config get providers.zai 2>/dev/null || cat ~/.hermes/config.yaml | grep -A5 'zai\|glm'

# 4. 验证 xunfei 当前 API 状态（直接 curl）
curl -s -w "\n%{http_code}" https://api.xunfei.cn/v1/chat/completions \
  -H "Authorization: Bearer $(hermes config get providers.xunfei.api_key 2>/dev/null)" \
  -d '{"model":"astron-code-latest","messages":[{"role":"user","content":"ping"}]}' | tail -1
```

## 修复建议

### 短期（credential 修复 + 重试）
1. 更新 zai/glm API key（`hermes config set providers.zai.api_key <new_key>`）
2. 等下一个窗口（08:45 next day）自然重试，验证 compile 是否恢复

### 中期（审计规则治理）
3. 若 raw 源持续产生「小作文/段子群总结」内容，需要：
   - 在 preprocess 阶段过滤掉该类内容
   - 或在 compile 的 system prompt 中更严格禁止输出该类章节

### 长期（降级架构加固）
4. 考虑将 xunfei 分片的降级目标也设为 deepseek（而非仅 zai/glm）
5. 或为 daily_info_compile 保留一个纯 deepseek 的 fallback 队列

## 关联检查

- 若 zai/glm HTTP 401 持续 → 排查 `~/.hermes/config.yaml` 中 `providers.zai` 的 `api_key` 是否过期/被撤销
- 若 xunfei 空 content 持续 → 排查 xunfei API 近期变更（灰度 rolling）、检查模型版本号
- 同步检查 cron_heal_state.json 的 `stats.last_scan_time` — 本例中显示 2026-05-15（距今 32 天），heal 状态机已停更，不可信
