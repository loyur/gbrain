# gbrain Slug → Filesystem 路径映射陷阱

> 2026-07-04 实战排查

## 问题

`mcp_rainevo_put_page(slug="macraw/xxx")` 写入的文件系统位置与预期不符。

## 根因

gbrain 的 source 指向 `macwiki/` 目录：
```
default  federated  3899 pages  last sync ...
         /Users/loyuruan/.hermes/skills/rainevo/memory/macwiki
```

所以 slug `macraw/xxx` 的文件系统解析路径为：
```
macwiki/ + macraw/xxx → macwiki/macraw/xxx
```

而预期的独立 `macraw/` 目录在：
```
~/.hermes/skills/rainevo/memory/macraw/xxx
```

## 影响范围

所有使用 `put_page` 写入含 `macraw/` 前缀 slug 的脚本和 cron：
- `content-to-wiki` — Step 3 写入 raw
- `daily-reading-note` — Step 3 写入 raw（已修复为文件系统直接写入）

## 文件系统落盘验证

```bash
# 验证 put_page(slug="macraw/xxx") 是否写错位置
ls ~/.hermes/skills/rainevo/memory/macwiki/macraw/{标识}-{date}.md 2>/dev/null \
  && echo "⚠️ 路径嵌套（在 macwiki/macraw/ 下）" \
  || echo "✅ 无嵌套"

# 检查 gbrain source 配置
cd ~/.hermes/skills/rainevo/gbrain && bun run src/cli.ts sources list
```

## 修复策略

### 对 raw 内容（需要落在独立 macraw/ 目录）
改用直接文件系统写入，不走 gbrain：
```bash
MACRAW=~/.hermes/skills/rainevo/memory/macraw
cat > "$MACRAW/{标识}-{date}.md" << 'EOF'
---
type: raw
...
---
正文
EOF
```

### 对 compiled 内容（需要落在 macwiki/ 内）
slug **不要加 `macwiki/` 前缀**，因为 gbrain source 已是 macwiki：
- ✅ `reading/人文历史/xxx` → 正确写入 `macwiki/reading/人文历史/xxx`
- ❌ `macwiki/reading/人文历史/xxx` → 写入 `macwiki/macwiki/reading/...`（嵌套）

## 已验证

- `daily-reading-note` cron 创建 `macraw/reading/reading-perplexity-shu-yi-2026-07-04` 时通过 `put_page` 写入了 `macwiki/macraw/reading/...`
- 修复路径后，同一文件正确写入独立 `macraw/reading/` 目录
- `content-to-wiki` 的任何 `put_page` 调用都有相同风险
