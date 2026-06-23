---
name: macos-cleanup-external-tool
description: 在 macOS 上完整清理已安装的 CLI 工具——停 launchd 服务、卸载 brew/npm 二进制、删除配置目录、多维验证零残留。当用户要彻底删除本地工具（如 claude code、cc-connect 等要放弃的工具）时使用。覆盖 Homebrew formula/cask、npm 全局包、launchd plist、XDG/平台特定配置目录。
---

# macOS 完整清理外部 CLI 工具

## 适用场景

用户要求彻底清理已安装的 CLI 工具，可能涉及：
- Homebrew formula / cask
- npm / pnpm 全局包
- macOS launchd 服务（LaunchAgents / LaunchDaemons）
- 配置目录（`~/.tool-name/`、`~/Library/Application Support/<tool>/`、`~/.config/<tool>/`）
- symlink、二进制、依赖

## 标准流程（5 步）

### Step 1: 侦察（关键，决定卸载策略）

安装方式不一定是 brew，先识别：

```bash
# 1a. 找所有同名二进制
which -a <tool>
type <tool>

# 1b. brew 定位
brew info <tool> 2>&1 | head -20
brew list | grep <tool>

# 1c. npm 全局包（symlink 可能在 /opt/homebrew/bin/）
ls -la /opt/homebrew/bin/<tool>
ls /opt/homebrew/lib/node_modules/ | grep <tool>
npm list -g --depth=0 | grep <tool>

# 1d. 运行中的 daemon
ps aux | grep -i <tool> | grep -v grep
launchctl list | grep -i <tool>
ls -la ~/Library/LaunchAgents/ | grep -i <tool>
ls -la ~/Library/LaunchDaemons/ | grep -i <tool>

# 1e. 配置目录候选
ls -la ~/.<tool>/ 2>/dev/null
ls -la ~/.config/<tool>/ 2>/dev/null
ls -la ~/Library/Application\ Support/<tool>/ 2>/dev/null

# 1f. 占用
du -sh ~/.<tool>/ ~/.config/<tool>/ ~/Library/Application\ Support/<tool>/ 2>/dev/null
```

**侦察结论必须包含**：
- 安装方式（brew / npm / pip / 手动）
- 是否有 launchd 服务 + plist 路径
- 所有配置目录路径 + 大小
- 是否有运行中的进程 + PID

### Step 2: 停服务

```bash
# 停 launchd 服务（先于卸载，否则 launchd 会立即重启）
launchctl unload <plist_path>

# 杀残留进程
for pid in $(pgrep -f <tool>); do kill $pid; done
# 必要时 kill -9

# 验证服务已停
launchctl list | grep <tool>   # 应为空
pgrep -f <tool>                 # 应为空
```

### Step 3: 卸载（按侦察结论走对应分支）

```bash
# 3a. brew（首选）
brew uninstall <tool>
# 失败不一定是 brew，可能：
#   Error: No available formula or cask
#   Error: Cask '<tool>' is not installed
# 此时按 3b 处理

# 3b. npm 全局包
npm uninstall -g <package-name>      # 注意可能不是 tool 名，是 npm 包名
# 例如：claude → @anthropic-ai/claude-code
#       cc-connect → cc-connect

# 3c. 直接 rm（兜底）
rm /opt/homebrew/bin/<tool>          # symlink
rm -rf /opt/homebrew/lib/node_modules/<package-dir>

# 3d. pip / 手动安装
# 按实际定位结果对应处理
```

### Step 4: 删配置目录

```bash
# 按侦察结论删
rm -rf ~/.<tool>/
rm -rf ~/.config/<tool>/
rm -rf ~/Library/Application\ Support/<tool>/

# launchd plist 孤儿（强烈建议一起删，否则下次 launchd 加载会报错）
rm -f ~/Library/LaunchAgents/com.<tool>.*.plist
rm -f ~/Library/LaunchDaemons/com.<tool>.*.plist
```

### Step 5: 多维验证（必须全过）

```bash
# 5a. 命令找不到
which <tool>                          # exit 1, 无输出
which -a <tool>                       # exit 1, 无输出

# 5b. 二进制不在
ls -la /opt/homebrew/bin/<tool>       # No such file

# 5c. 配置目录不在
ls -la ~/.<tool>/ 2>&1                # No such file or directory

# 5d. 服务不在
launchctl list | grep <tool>          # 空

# 5e. 无残留进程
pgrep -f <tool>                       # 空

# 5f. npm 全局包确认（如适用）
npm list -g --depth=0 | grep <tool>   # 空

# 5g. brew 确认（如适用）
brew list | grep <tool>               # 空
```

## 关键陷阱

### 1. 安装方式不一定是 brew

CLI 工具的二进制在 `/opt/homebrew/bin/` 不代表是 brew 安装。**先 `ls -la` 看 symlink target**，可能指向 `../lib/node_modules/<npm-pkg>/`，那是 npm 全局包。直接 `brew uninstall` 会失败。

### 2. `kill` 报 "No such process" 不一定是错误

launchd unload 时会自动 reap 子进程。kill 时进程已死是正常信号，不是卸载失败。

### 3. launchd plist 必须显式删

不删孤儿 plist，下次系统启动或登录时 launchd 会尝试加载并报错。即使 `launchctl unload` 了，plist 文件还在。

### 4. grep `<tool>` 会误命中其他工具

历史对话文本含 `<tool>` 字样的进程（如 Codex 的 SkyComputerUseClient 客户端命令行带历史对话文本）会被 `grep -i <tool>` 命中。**先看完整进程名 + 路径**，只杀 `comm=<tool>` 或 `path contains <tool> install dir` 的。

### 5. 配置目录可能有多个候选位置

不仅 `~/.<tool>/`，还要检查：
- `~/.config/<tool>/`（XDG）
- `~/Library/Application Support/<tool>/`（macOS native）
- `~/Library/Caches/<tool>/`
- `~/Library/Logs/<tool>/`

### 6. 备份决策不可省

不可逆动作必须主公确认范围（备份 / 不备份）。默认建议至少备份：
- `~/.<tool>/skills/`（如有自定义 skill）
- `~/.<tool>/sessions/`、`~/.<tool>/history.*`（如要追溯历史）

## 决策点（执行前必须确认）

| 决策项 | 选项 | 默认 |
|---|---|---|
| 备份 | A. 不备份（全清）/ B. 备份关键目录（skills/、sessions/） | 主公选 |
| launchd plist | 一起删（推荐）/ 保留 | 推荐一起删 |
| brew 之外的残留 | 自动清理 / 手动确认 | 自动清理 |

## 不在本 skill 范围

- macOS App（`/Applications/*.app`）—— 走 Finder 拖废纸篓
- 系统级 daemon（`/Library/LaunchDaemons/`）—— 需要 sudo + 更高权限
- Docker / 虚拟机内的工具 —— 单独处理
- 其他 profile 的 skills（hermes 等）—— 走对应 profile 清理流程