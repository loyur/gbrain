# Complex Script Silent改造模式

## 场景

某些 no_agent cron 脚本（如 `auto_evolution_dispatcher.sh`）不是简单的一行 wrapper，而是几百行的**编排脚本**，内部有 `print_status()` 等函数专门写 stdout 供 cron 投递。直接删掉输出会破坏逻辑；不改则 cron 每次推送噪音。

## 核心原则

**不破坏文件写入和业务逻辑，只重定向 stdout 输出管道。**

| 不改 | 改 |
|---|---|
| 文件写入（trace_*.json、wiki、brief、STATUS_FILE） | stdout 输出 |
| 诊断日志（已经写 stderr 的不动） | stdout 内容改为只在失败时输出 |
| exit code 语义（BLOCKED → exit 1，其它 exit 0） | 成功路线的 exit 0 改为空 stdout |
| 中间状态写入（STATUS_FILE、log 文件） | `print_status()` 类输出函数 |

## 三步改造法

### 1. 识别输出函数

搜索脚本中所有 `echo "..."` 或专用 `print_*()` 函数。区分：
- **业务输出（只写 stdout）** → 需要改造
- **诊断日志（已有 `>&2` 或写到文件）** → 不动
- **文件写入（`cat > "file"`、`printf`）** → 不动

### 2. 重定向 output 函数到 stderr

```bash
# 改造前
print_status() {
    echo "$status"
    echo "Run: ${RUN_ID}"
    echo "Outcome: ${status}"
}

# 改造后
print_status() {
    echo "$status" >&2
    echo "Run: ${RUN_ID}" >&2
    echo "Outcome: ${status}" >&2
}
```

### 3. 最终阶段分支输出

在脚本末尾决定写什么到 stdout：

```bash
# 成功（DONE/NO_CHANGE/DONE_WITH_CONCERNS）：空 stdout
if [ "$OUTCOME" = "success" ]; then
    exit 0
fi

# 失败（BLOCKED）：输出错误摘要到 stdout，exit 0
if [ "$OUTCOME" = "blocked" ]; then
    print_status "BLOCKED" >&1   # 显式写回路 stdout
    echo "Error: ..." >&1
    exit 0
fi

# 无变化：空 stdout
exit 0
```

关键点：
- `>&1` 在重定向函数后用于失败路径**显式写回 stdout**
- 成功路径不产生任何 stdout 输出
- 所有 exit 都是 0（no_agent 无 error exit，cron 失败通过 stdout 内容判断）

## 特殊注意事项

### 1. 脚本末尾的 `print_status` 调用

```bash
# 原始（在成功路径末尾无条件调用）
print_status "DONE"

# 改造：移到 stderr 或只在失败路径用 >&1
print_status "DONE" >&2    # 静默 → cron 收不到
```

### 2. 中间阶段的 stdout 状态输出

有些脚本在运行过程中会向 stdout 写阶段性状态（如 `echo "status: prewarm_ok"`）。这些都是 cron 噪音，全部改为 `>&2` 或写到 STATUS_FILE。

### 3. `print_status` BLOCKED 路径

BLOCKED 是"失败"语义，需要确保错误摘要能到达 cron。方法：在函数层面统一改 `>&2`，然后在 BLOCKED 分支显式 `>&1`：

```bash
# 统一改函数
print_status() { echo "$*" >&2; }

# 失败路径显式写回 stdout
print_status "BLOCKED" >&1
```

### 4. 文件写入的 `cat > "file" << EOF`

不修改——这些是 side-effect 写入，不是 stdout 内容。但确保 `cat` 不把写入过程的信息 echo 到 stdout（bash 的 `cat > file << EOF` 本身不写 stdout）。

## 验证清单

- [ ] `bash -n <script>` 通过
- [ ] 成功路径：`bash <script>` → 无任何 stdout 输出
- [ ] 失败路径（模拟）：`bash <script>` → 仅有错误摘要到 stdout
- [ ] 文件写入正常（trace、wiki、brief、STATUS_FILE 均有内容）
- [ ] exit code 符合预期（其他路径 exit 0，保持原有 exit 1 只在 BLOCKED）
