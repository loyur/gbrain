# zai/openai-codex 429 rate-limit 派工决策实战（2026-06-23 高测股份修复链）

## 主公核心纠正（6-23 实战）

- **"青龙模型只是偶尔 429，不要一直当他是坏的"**（2026-06-23 主公）
- **"青龙出问题可以降级到 fallback 使用啊"**（2026-06-23 主公）

## 正确派工决策树

```
qinglong / zhuque / baihu 派工失败 (HTTP 429 "service may be temporarily overloaded")
│
├─ 1 次失败 → 等 30-60s 后 retry 1 次（zai 间歇性 429 是正常）
│
├─ 2-3 次失败 → hermes 应自动切 fallback：
│   ├─ qinglong fallback = deepseek-v4-flash（已 commit 7313a5f）
│   ├─ baihu fallback = qwen27b (本地 127.0.0.1:18085)
│   ├─ zhuque fallback = google-gemini-cli (gemini-3.1-pro-preview)
│   └─ 如果 hermes 自动切失败 → 手动临时改 config 角色互换：
│       default = 原 fallback_model
│       fallback = 原 default model
│       任务完后大象必恢复（zai 恢复后）
│
└─ 持续失败（同一任务 >3 次同 profile）→ 按 rules/roles.md 升级朱雀复盘
```

## 历史教训

- 6-23 实战：4 次 zai 429 后我曾想降级 baihu L1，主公纠正"不要一直当他是坏的"——应让 hermes 切 fallback
- zai fallback 实际是 deepseek-v4-flash（不是 google-gemini-cli）—— qinglong config 已改（commit 7313a5f）
- baihu fallback 实际是本地 qwen27b（不是 google-gemini-cli）—— baihu config 已用 custom + base_url
- zhuque fallback = google-gemini-cli（zai 也可能挂）—— 无本地兜底

## 主公明确偏好

1. **不要默认降级**——让 hermes 自动切 fallback
2. **持续 429 才考虑手动改 config 角色互换**——任务完必恢复
3. **白虎 L1 写 .py/.sh 临时文件触发 approval gate**——大象 inline SQL 兜底（直接 ./venv/bin/python -c "..." 或 psql -c "..."）
