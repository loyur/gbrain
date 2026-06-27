# ZCode 桌面应用运维参考

> ZCode 桌面应用（Elecron）与 Z.AI Coding Plan 共用同一订阅体系，但托管/更新方式独立。

## 安装位置

| 组件 | 路径 |
|------|------|
| 应用 bundle | `/Applications/ZCode.app` |
| 用户数据 / CLI sessions | `~/.zcode/` |
| Electron 应用数据 | `~/Library/Application Support/ZCode/` |
| 认证 / 会话持久化 | `~/.zcode/v2/` (credentials.json, config.json, setting.json) |
| 任务索引 | `~/.zcode/v2/tasks-index.sqlite` |

## 版本查询

```bash
# 当前安装版本
defaults read /Applications/ZCode.app/Contents/Info.plist CFBundleShortVersionString

# 完整 build 号
defaults read /Applications/ZCode.app/Contents/Info.plist CFBundleVersion

# 运行时进程版本（crashpad_handler annotation）
ps aux | grep ZCode | grep _version
```

## 检查是否有新版本

官网下载页面：`https://zcode.z.ai/`（底部"全部版本"表格）

官方 CDN 版本分发目录（Squirrel 格式）：
- macOS arm64: `https://cdn-zcode.z.ai/zcode/electron/releases/<VERSION>/ZCode-<VERSION>-mac-arm64.dmg`
- macOS x64: `https://cdn-zcode.z.ai/zcode/electron/releases/<VERSION>/ZCode-<VERSION>-mac-x64.dmg`

示例：`https://cdn-zcode.z.ai/zcode/electron/releases/3.1.8/ZCode-3.1.8-mac-arm64.dmg`

### 手动升级步骤（2026-06-26 验证）

```bash
# 1. 退出 ZCode
osascript -e 'quit app "ZCode"'
sleep 2
# 如果没退出则强制 kill
pgrep ZCode && kill -9 $(pgrep -f "ZCode")

# 2. 下载最新 DMG（注意 arm64 vs x64）
curl -L -o /tmp/ZCode-latest.dmg "https://cdn-zcode.z.ai/zcode/electron/releases/3.1.8/ZCode-3.1.8-mac-arm64.dmg"

# 3. 挂载 DMG 并替换 App（ditto 比 cp -R 更可靠）
hdiutil attach /tmp/ZCode-latest.dmg
ditto "/Volumes/ZCode 3.1.8-arm64/ZCode.app" /Applications/ZCode.app
hdiutil detach "/Volumes/ZCode 3.1.8-arm64"

# 4. 验证版本
defaults read /Applications/ZCode.app/Contents/Info.plist CFBundleShortVersionString

# 5. 清理临时文件
rm /tmp/ZCode-latest.dmg
```

注意：DMG 挂载卷名含版本号（如 `ZCode 3.1.8-arm64`），脚本化时需先查挂载点再操作。

## 自动更新机制

ZCode 使用 **Electron + Squirrel** 自动更新框架。

更新配置（`app-update.yml` 内嵌于 app bundle）：
```yaml
provider: generic
useMultipleRangeRequest: false
url: https://cdn-zcode.z.ai/zcode/electron/releases/update/mac/arm64/
updaterCacheDirName: '@zcodedesktop-updater'
```

Squirrel 在应用启动时自动检查更新，若有新版会自动下载并在下次启动时安装。

路径是 OSS 托管的 Alibaba Cloud 存储（`zcode-release.oss-cn-hongkong.aliyuncs.com`），无新版时返回 404（正常）。

## 核心进程

| 进程 | 说明 |
|------|------|
| `ZCode` (Electron) | 主窗口 UI 进程 |
| `ZCode Helper (Renderer)` | 渲染进程 |
| `zcode-cli` | CLI 子进程（Hermes 青龙调用 zcode 时实际对接的进程） |
| `chrome_crashpad_handler` | 崩溃上报（进程 metadata 含版本号） |

## 常见问题

### "升级 zcode"到底指什么？

当用户说"升级 zcode"时，需要确认上下文：

| 含义 | 特征关键词 |
|------|-----------|
| **桌面应用升级** | 版本、下载、DMG、安装、检查更新 |
| **Coding Plan 模型/配置升级** | 模型名、max_tokens、context、provider 配置、endpoint |

如果用户提到的是**更新桌面应用版本**：
1. 查官网确认最新版：`https://zcode.z.ai/`
2. 对比本地版本：`defaults read /Applications/ZCode.app/Contents/Info.plist CFBundleShortVersionString`
3. 若有新版，引导用户从官网下载 DMG 重新安装

本 skill 的核心职责是 Coding Plan provider 配置运维，而非桌面应用升级——桌面应用部分仅作为辅助参考，便于正确分流。

### 版本已最新但用户仍问

如果本地版本与官网最新一致，直接汇报"已是最新版"，说明证据来源（官网 + Info.plist），确认用户是否实际想升级的是其他方面（模型、provider 配置等）。

## 参考

- 官网：https://zcode.z.ai/
- 官网 changelog：https://zcode.z.ai/changelog
