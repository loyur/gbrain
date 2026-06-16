# no_agent Cron 工作目录陷阱

## 症状

no_agent cron job 报 exit code 2，日志尾部显示：

```
Python: can't open file '...': [Errno 2] No such file or directory
```

路径中的目录层级比预期多了一级 `scripts/cron/no_agent/` 前缀。

## 根因

Hermes no_agent cron runner 执行 `.sh` wrapper 时的 **cwd（工作目录）是脚本所在目录**（`~/.hermes/scripts/cron/no_agent/`），而非 `~/.hermes/`。

因此 wrapper 内若用相对路径：

```bash
python3 scripts/crawlers/retail_sentiment_a_share.py --window midday
```

实际解析为：

```
~/.hermes/scripts/cron/no_agent/scripts/crawlers/retail_sentiment_a_share.py  ✗
```

而非预期的：

```
~/.hermes/scripts/crawlers/retail_sentiment_a_share.py  ✓
```

## 修复

在 shell wrapper 中 `python3`/`bash`/命令前先 `cd`：

```bash
cd "$HERMES_HOME"
python3 scripts/crawlers/retail_sentiment_a_share.py --window midday
```

其中 `HERMES_HOME` 默认已在脚本顶部定义回退：

```bash
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
```

## 诊断清单

- [x] 日志 error 尾部出现 `No such file or directory` + 路径包含 `scripts/cron/no_agent/`
- [x] 确认 wrapper 内使用的路径是相对路径（不以 `/`、`~`、`$HERMES_HOME` 开头）
- [x] 手动从 `~/.hermes/` 执行同样的 python 命令确认可正常工作

## 预防规则

创建新的 no_agent cron wrapper 时，在第一条业务命令前加：

```bash
cd "$HERMES_HOME"  # no_agent runner cwd = script dir, not HERMES_HOME
```

## 检查所有 no_agent wrapper

```bash
cd ~/.hermes/scripts/cron/no_agent
for f in *.sh; do
  if grep -Eq '^\s*(python3|python|bash|node|./)' "$f" | head -1; then
    if ! head -20 "$f" | grep -q 'cd.*\$HERMES_HOME'; then
      echo "⚠️  可能缺 cd \$HERMES_HOME: $f"
    fi
  fi
done
```
