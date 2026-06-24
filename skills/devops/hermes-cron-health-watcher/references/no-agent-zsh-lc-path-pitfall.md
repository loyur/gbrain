# no_agent Wrapper `zsh -lc` PATH 不可靠陷阱

## 错误症状

cron job 报 `Script exited with code 127`，run_log 仅一行：

```
zsh:1: command not found: <binary>
```

但该 binary **确实存在于** shell 预期的 PATH 目录中（`ls -la` 正常、手动执行正常），wrapper 脚本也通过 `export PATH=...:` 显式设置了包含该目录的 PATH。

## 根因

Hermes no_agent cron wrapper 惯用模式将业务命令嵌入 `zsh -lc '...'` 字符串内：

```bash
cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; export PATH="/path/to/bin:$PATH" && <binary> do-something'
HERMES_CRON_COMMAND
```

`zsh -lc` 启动**登录 shell**，先 source .zprofile/.zshrc 等 rc 文件。在 macOS 下，rc 文件可能：

1. 重置 PATH（某些 .zshrc 配置无条件覆盖 PATH）
2. 因 `set -euo pipefail` 提前中止执行（export 前的某个 command 失败）
3. 因环境变量注入时的竞态条件导致 export 不生效
4. 因 PATH 中包含特殊字符或过长被截断

**症状表现**：虽然 shell 命令字符串中包含 `export PATH=...`，但 `zsh -lc` 下的 PATH 解析行为不稳定——同一命令在手动测试时正常，在 cron 触发时偶发或持续失败。

## 与「cwd 相对路径陷阱」的区别

| 维度 | cwd 陷阱 | zsh -lc PATH 陷阱 |
|---|---|---|
| exit code | 2（Python file not found） | 127（command not found） |
| 错误路径 | `.../scripts/cron/no_agent/scripts/...`（双段 scripts/） | 无路径错误，仅 `command not found` |
| 根因 | cwd=`scripts/cron/no_agent/`，python3 相对路径错位 | `zsh -lc` login shell 下 PATH 不稳定 |
| 修复 | wrapper 内 `cd "$HERMES_HOME"` | 业务命令改用**绝对路径** |

## 修复

将 wrapper 中用 `zsh -lc` 执行的命令的 binary 名称改为**绝对路径**，完全跳过 PATH 解析：

```bash
# BEFORE（依赖 PATH）
/bin/zsh -lc 'set -euo pipefail; export PATH="/Users/loyuruan/.hermes/skills/rainevo/scripts/bin:$PATH" && gbrain dream --source default && echo OK'

# AFTER（绝对路径，无 PATH 依赖）
/bin/zsh -lc 'set -euo pipefail; /Users/loyuruan/.hermes/skills/rainevo/scripts/bin/gbrain dream --source default && echo HERMES_CRON_OK'
```

### 注意事项

- **绝对路径必须用 `$HERMES_HOME` 模板化**：wrapper 头部已有 `HERMES_HOME` 变量（或硬编码 fallback），命令中用 `"$HERMES_HOME/skills/.../bin/gbrain"` 而非裸路径，保持可迁移性。
- **仍保留 `zsh -lc`**：不需要去掉 `-lc`。`-l` 登录 shell 的 rc 文件加载对某些 cron 环境是必要的（加载 PATH 和其它环境变量供业务脚本子进程继承）。只改 binary 的调用方式。
- **测试用绝对路径时注意括号中的 shell 引用**：如果绝对路径含空格（macOS 常见 `/Users/loyuruan/Library/Application Support/...`），必须在 heredoc 中用引号包裹。

## 批量扫描命令

查找所有使用 `zsh -lc` + 命令（非绝对路径）的 no_agent wrapper：

```bash
grep -rn "zsh -lc" ~/.hermes/scripts/cron/no_agent/*.sh | grep -v "exec\|/bin/"
```

如果输出中 `zsh -lc` 后面的命令行包含不加绝对路径的 binary，就可能命中该陷阱。

## 实战（2026-06-25）

- 任务：`rainevo-gbrain-dream-fallback` (job_id: `68938899-964a-4275-83df-4c60337ad090`)
- 文件：`~/.hermes/scripts/cron/no_agent/68938899-964a-4275-83df-4c60337ad090.sh`
- 命令：`gbrain dream --source default`
- 日志：`zsh:1: command not found: gbrain`（00:05 因文件尚未创建，04:05 复现时文件已存在）
- 修复：`gbrain` → `/Users/loyuruan/.hermes/skills/rainevo/scripts/bin/gbrain`
- 验证：手动执行 wrapper → exit 0 + dream cycle 正常完成
