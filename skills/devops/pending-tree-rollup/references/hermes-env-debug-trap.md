# Hermes `.env` 调试陷阱

> **2026-07-03 实战发现**：大象和朱雀 subagent 都踩了同一个坑——API key 明明在 `.env` 中但 curl 测试返回 401。

## 现象

```bash
# 在 terminal 中直接引用 env var
curl -H "Authorization: Bearer $OPENCODE_GO_API_KEY" https://...
# 返回 401: Missing/Invalid API key
```

误判为 key 过期/无效 → 浪费 5-15 分钟排查。

## 根因

Hermes 从 `~/.hermes/.env` 加载环境变量是 **内部行为**——只在 Hermes Python 进程中有效。`terminal` 工具执行的 shell 命令不自动继承 `.env` 中的变量。

```bash
# terminal 中 $OPENCODE_GO_API_KEY 是空字符串
echo "prefix: ${OPENCODE_GO_API_KEY:0:8}..."
# 输出: prefix: ...
```

即使 `hermes auth list` 显示有凭据，`terminal` 中直接 `$VAR` 仍是空的。

## 解决方法

在 terminal 中先显式 source 或 export：

```bash
# 方案 A：source .env（简单）
cd ~/.hermes
export OPENCODE_GO_API_KEY=$(grep "^OPENCODE_GO_API_KEY=" .env | head -1 | cut -d= -f2-)

# 方案 B：单行测试
cd ~/.hermes && source <(grep OPENCODE_GO_API_KEY .env) && curl -s -w "\n%{http_code}" \
  -X POST https://opencode.ai/zen/go/v1/chat/completions \
  -H "Authorization: Bearer $OPENCODE_GO_API_KEY" \
  -d '{"model":"deepseek-v4-flash","messages":[{"role":"user","content":"ping"}],"max_tokens":1}'
```

**注意**：`grep` 出来的值可能包含尾随空格或特殊字符——用 `cut -d= -f2-` 截取完整的 `=` 右侧内容。

## 适用场景

任何需要在 terminal 中验证 Hermes 内部 API 凭据的场景：
- 测试 opencode-go / deepseek / zai 等 provider 的 API key 是否有效
- 调试 cron job wrapper 中的环境变量传递
- 排查 profile 切换后的 401/403 错误

## 关联 Pitfalls

- `pending-tree-rollup` Pitfall 14 — 白虎 profile 401 时的降级决策
- `pending-tree-rollup` Step 1 — 工作树画像中的错误预检（先验证再报修）
