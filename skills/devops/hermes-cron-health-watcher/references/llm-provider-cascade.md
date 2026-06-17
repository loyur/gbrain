# LLM Provider 级联失败：daily_info_compile 案例

## 现场（2026-06-16 08:45）

每日信息汇总-早间 cron 最后一步 compile 失败：

```
❌ compile (rc=1) — LLM 编译失败

xunfei/astron-code-latest failed: no choices in response:
  {"choices":[{"index":0,"message":{"role":"assistant","content":"","}}]}

  → fallback to zai/glm-4.7
zai/glm-4.7 failed: HTTP 401: {"error":{"code":"1000","message":"身份验证失败。"}}

[daily_info_compile] Final reduce failed: Final reduce LLM returned empty content
```

## 根因

| 层 | 模型 | 错误 | 性质 |
|---|---|---|---|
| 分片（batch_2） | xunfei/astron-code-latest | 返回空 content | API 行为异常 |
| 降级（batch_2） | zai/glm-4.7 | HTTP 401 | credential 失效 |
| 最终 reduce | zai/glm-4.7 → deepseek | 未成功 | 级联 |

## 诊断

```bash
# compile 日志路径
cat ~/.hermes/logs/cron/no_agent/68f17d30-5b09-471a-94bd-9087b67428e8_20260616_084547.log

# 检查 zai/glm credential
hermes config get providers.zai

# 检查 heal 状态机时效
cat ~/.hermes/state/cron_heal_state.json | python3 -c "import json,sys;d=json.load(sys.stdin);print('last_scan:',d.get('stats',{}).get('last_scan_time','?'))"
```

## 修复建议

1. **短期**：更新 zai/glm API key，等下个窗口自然重试
2. **中期**：preprocess 阶段过滤「小作文/段子群总结」等禁止内容
3. **长期**：为 daily_info_compile 保留纯 deepseek fallback 队列
