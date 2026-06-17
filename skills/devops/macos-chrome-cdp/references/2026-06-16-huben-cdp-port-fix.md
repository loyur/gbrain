# 2026-06-16: huben-forward CDP 端口不匹配修复

## 背景
huben-forward-final cron 持续失败，健康检查报 "CDP 端口 9223 未监听"。

## 第一轮发现
- Hermes Chrome 实例（`--remote-debugging-port=9230`, `profile=fixed-login`）一直在运行
- `huben_health_check.sh` 写死 `lsof -i :9223` → 永远检测不到 9230
- `run_forward_zsjx.sh` 正确设置 `FORWARD_BROWSER_CDP_URL=http://127.0.0.1:9230`
- `forward_zsjx_to_huben.py` 默认值也是 9223（被 env 覆盖，不影响生产）

### 修复 1：清除硬编码
1. `huben_health_check.sh:48` — 改为从 `$FORWARD_BROWSER_CDP_URL` 提取端口，默认 9230
2. `forward_zsjx_to_huben.py:165` — 默认值改为 9230（一致性）

### 修复 2：状态文件 + 动态端口
新增端口读取优先级链：env var → state/huben_chrome_port → default

Consumer scripts updated:
- `run_forward_zsjx.sh` — 新增 state file 读取
- `huben_health_check.sh` — 新增 state file 读取

## Chrome 启动困境
Hermes terminal 无法可靠启动 GUI Chrome：
- `background=true` → exit 127（后台 shell 无 GUI 上下文）
- `open -n -a` → 当已有 Chrome 实例时产生僵尸 RSS=32，端口不监听
- `launchctl submit` → 同上

**方案:** `launchd plist`（`com.hermes.huben-cdp.plist`）配合启动脚本。

## 启动脚本
`scripts/huben_start_chrome.sh`:
1. 清理 zombie Chrome 实例和 Singleton 锁文件
2. 端口自动探测（从 9230 开始，避开已占用的）
3. 用 `open -na` 启动 Chrome
4. 等待 CDP 就绪，写入 state 文件
5. 输出 CDP URL

## 当前状态
- 硬编码清除 ✅
- 状态文件模式 ✅
- launchd plist 已创建 ✅（指向启动脚本）
- 主公需手动 `launchctl load` 或运行 `bash scripts/huben_start_chrome.sh` 启动
