# Cron Wrapper 输出编码修复

> GBK → UTF-8 归一化，消除 cron supervisor 假阳性错误

## 问题

Hermes cron no_agent 模式在 wrapper 脚本中将命令输出写入 `$run_log`，并通过 `tail "$run_log"` 将尾部内容回吐给 cron supervisor 解析。如果 Python 子进程设置了 `PYTHONIOENCODING=gbk:replace`（常见于 Tushare SDK 等需要 GBK 输出的场景），则 `$run_log` 中混有 GBK 字节。cron supervisor 以 UTF-8 读取时失败：

```
Script execution failed: 'utf-8' codec can't decode byte 0xbc in position 376: invalid start byte
```

**脚本实际执行成功**（exit 0、数据正常写入），但 `last_status` 被误报为 `"error"`。

## 根因

wrapper 脚本典型模式：

```bash
#!/usr/bin/env bash
# ...
cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
export PYTHONIOENCODING=gbk:replace        # ← GBK 编码输出
cd /path/to/project && python3 script.py 2>&1 | tee -a data.log
HERMES_CRON_COMMAND

/bin/bash "$cmd_file" >"$run_log" 2>&1    # ← run_log 含 GBK 字节
rc=$?

# ...
if [ -s "$run_log" ]; then
  tail -n 80 "$run_log"                   # ← cron supervisor 以 UTF-8 解析这行输出
fi
```

cron supervisor 在 `tail` 输出的第一段即遇到 GBK 字节（0xbc 等），抛 `UnicodeDecodeError`，将整个 job 标记为 `last_status: "error"`。

## 修复方案

将命令输出通过 `iconv` 归一化为 UTF-8 后再写入 `run_log`：

### 修改前

```bash
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
```

### 修改后

```bash
/bin/bash "$cmd_file" 2>&1 | iconv -f gbk -t utf-8//replace >"$run_log"
rc=${PIPESTATUS[0]}
```

要点：
- `iconv -f gbk -t utf-8//replace`：`//replace` 确保无法转换的字节用 `?` 替代，不中断管道
- `rc=${PIPESTATUS[0]}`：管道后 `$?` 取到的是 `iconv` 的退出码而非 `cmd_file`。`PIPESTATUS[0]` 才是子脚本的真实 exit code
- `2>&1` 移到 `iconv` 之前：保证 stderr 也通过 iconv 归一化

### 验收

验证输出编码：

```bash
# 全链路测试——创造 GBK 内容 → 通过 iconv → 验证最终编码
printf '中文测试\n' | iconv -f utf-8 -t gbk | iconv -f gbk -t utf-8//replace | file -
# 期望输出: Unicode text, UTF-8 text
```

直接运行 wrapper 脚本（注意可能耗时较长）：

```bash
cd /Users/loyuruan/.hermes && /bin/bash scripts/cron/no_agent/<job>.sh 2>&1 | tail -5 | file -
# 期望: UTF-8 文本（无 "ISO-8859" 或 "Non-ISO" 标识）
```

## 涉及的工作

| 工作 | 工具 |
|---|---|
| 定位问题 | `cron output/*.md` + `log` 文件内容 + wrapper 脚本 `PYTHONIOENCODING` |
| 修复 | `patch`（wrapper 脚本的行替换） |
| 验证 | `file -` 检测输出编码 + `iconv` 独立管道测试 |
| 门禁 | `scripts/review_gate.sh --uncommitted` |
| 提交 | `gate PASS` 后 `git commit -m 'fix(self-heal): normalize cron wrapper output encoding'` |

## 历史案例

| 工作 | ID | 问题 | 修复 |
|---|---|---|---|
| Tushare 同花顺会员 | `tushare-ths-member-weekly` | GBK → UTF-8 解码失败，假阳性 error | `iconv` pipe + `PIPESTATUS[0]`，`commit 8003225` |
