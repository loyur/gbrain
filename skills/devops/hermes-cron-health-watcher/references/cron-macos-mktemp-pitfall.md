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

## 验证 mktemp 是否真的随机化

```bash
# 检查带 .sh 后缀
f1="$(mktemp /tmp/test.XXXXXX.sh)"
echo "$f1" | grep -q 'X' && echo "⚠️ X 未被随机化！有 .sh 后缀问题"
rm -f "$f1"

# 检查正确模板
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

## 验后验证：修了模板还失败怎么办

### 场景

wrapper 已从 `XXXXXX.sh` 改为 `XXXXXX`（无后缀），日志仍报 `/bin/bash: : No such file or directory`，但**没有** `mktemp: mkstemp failed` 消息。

### 排查步骤

```bash
# 1. 确认当前 wrapper 内容（不是缓存版本）
cat ~/.hermes/scripts/cron/no_agent/<job-id>.sh | grep mktemp

# 2. 手动测试 mktemp 在当前环境和模板下是否工作
mktemp "${TMPDIR:-/tmp}/hermes-cron-<job-id>.XXXXXX"
echo "exit: $?"   # 应为 0，且输出有效路径

# 3. 检查 TMPDIR 变量（cron 环境可能不同）
# cron 通常没有 TMPDIR，但 wrapper 中 `${TMPDIR:-/tmp}` 做了 fallback
# 如果 TMPDIR 指向一个不可写的目录，mktemp 也会失败
ls -la "${TMPDIR:-/tmp}"

# 4. 检查是否有并行运行实例
# cron schedule `0 7-21/2 * * *` 每 2 小时运行一次
# 如果前一次卡住未退出，新实例创建新 cmd_file 会覆盖
# 用 pgrep 查残留进程：
pgrep -f "<job-id>" | head -5
```

### 已知未解问题：空 cmd_file 但不报 mktemp 错

实际案例（huben-forward-regular，2026-06-16）：
- 15:00 运行：`mktemp: mkstemp failed ... File exists`（经典 `.sh` 后缀陷阱）→ `XXXXXX` fix 被应用
- 17:00 运行：**无 mktemp 错误**，但 `$cmd_file` 依然为空 → `/bin/bash: : No such file or directory`
- 17:06 重试：mktemp 创建了有效文件 `hermes-cron-huben-forward-regular.meS7w8` → 但主 cron run 仍然失败

这表明 `$cmd_file` 为空可能存在**第二个路径**：可能是 cookbook 脚本的 source 命令 `set -uo pipefail` 在子 shell 中的副作用，或 cron 环境独立于用户 shell 的差异。如果遇到：**直接标记为待朱雀研究的 L3+ 问题**，不要在 watcher 层面盲修。

## 适用平台

- **macOS** (BSD mktemp)：X 必须在末尾
- **Linux** (GNU mktemp)：同样要求 X 在末尾，但行为一致
- 两个平台均需遵守此规则