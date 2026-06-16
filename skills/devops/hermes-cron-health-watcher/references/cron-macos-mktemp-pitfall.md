# macOS mktemp 陷阱：X 必须在模板末尾

## 表现

cron no_agent wrapper 报 exit 127，stderr 含：

```
mktemp: mkstemp failed on /var/folders/.../hermes-cron-xxx.XXXXXX.sh: File exists
```

后续行报空文件名错误：

```
line 24: : No such file or directory
chmod: : No such file or directory
```

## 根因

**macOS `mktemp` 要求 X 字符必须在模板最末尾**。后缀（`.sh`、`.py`、`.tmp` 等）会破坏随机化机制，导致 X 变成字面字符而非被随机替换：

| 模板 | macOS 行为 | 结果 |
|------|-----------|------|
| `name.XXXXXX.sh` | `name.XXXXXX.sh` | ❌ X 未被替换，每次创建同一文件名 |
| `name.XXXXXX` | `name.aB3xYz` | ✅ 正确随机化 |

因此：
1. 每次 cron 运行都创建**同一文件名**（字面 `...XXXXXX.sh`）
2. 若某次运行被 SIGKILL 或崩溃，`trap cleanup EXIT` 未触发，文件残留
3. 下次运行时 `mktemp` 发现同名文件已存在 → `File exists` → 返回空字符串
4. 后续 `cat > "$cmd_file"` 引用空变量 → 级联失败（exit 127）

## 修复

### 正确写法

```bash
# ❌ 错误：X 后有 .sh 后缀
cmd_file="$(mktemp "${TMPDIR:-/tmp}/job-name.XXXXXX.sh")"

# ✅ 正确：X 在末尾
cmd_file="$(mktemp "${TMPDIR:-/tmp}/job-name.XXXXXX")"
```

不需要 `.sh` 后缀：执行时用 `/bin/bash "$cmd_file"`，bash 不依赖文件名后缀。

### 带后缀时安全做法

如果必须保留后缀（其他工具依赖），绕路方案：

```bash
# 方案 A：PID 替代 mktemp（避免随机化问题）
cmd_file="${TMPDIR:-/tmp}/job-name.$$.sh"

# 方案 B：纯字母 TEMPLATE (利用 bash 的 $RANDOM)
cmd_file="${TMPDIR:-/tmp}/job-name.$RANDOM.sh"
# 注意 $RANDOM 碰撞概率低但非零，生产脚本不建议

# 方案 C：先 mktemp 后 mv 加后缀
tmp="$(mktemp "${TMPDIR:-/tmp}/job-name.XXXXXX")"
cmd_file="${tmp}.sh"
mv "$tmp" "$cmd_file"
```

## 验证

```bash
# 检查 mktemp 是否真的随机化
f1="$(mktemp /tmp/test.XXXXXX.sh)"
echo "$f1" | grep -q 'X' && echo "⚠️ X 未被随机化！有 .sh 后缀问题"
rm -f "$f1"

f2="$(mktemp /tmp/test.XXXXXX)"
echo "$f2" | grep -q 'X' && echo "⚠️ X 未被随机化！" || echo "✅ 正确随机化: $f2"
rm -f "$f2"
```

## 排查步骤

1. 确认错误：检查 cron 日志末尾是否含 `File exists` 和空变量错误
2. 查残留文件：
   ```bash
   ls -la "${TMPDIR:-/tmp}"/hermes-cron-<job-id>.*.sh
   ```
3. 确认文件名含字面 `XXXXXX`
4. 修复 mktemp 模板
5. fresh verification：手动跑一次 wrapper 脚本

## 适用平台

- **macOS** (BSD mktemp)：X 必须在末尾
- **Linux** (GNU mktemp)：同样要求 X 在末尾，但行为一致
- 两个平台均需遵守此规则
