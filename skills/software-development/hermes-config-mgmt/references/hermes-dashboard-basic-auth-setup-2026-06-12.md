# Hermes Dashboard Basic Auth Setup — 2026-06-12

## 场景

从局域网 Windows 用 Hermes Desktop 连接 Mac 上的 dashboard，使用用户名/密码认证（basic_auth）。

## 关键发现

### 端口区分

| 服务 | 端口 | 用途 | Desktop 用哪个 |
|------|------|------|----------------|
| Dashboard Web UI | **9119** | 登录页 + 桌面版网关 WebSocket | ✅ Desktop 连这个 |
| API Server (OpenAI HTTP) | **8642** | 第三方客户端（ChatBox、LobeChat） | ❌ 不相关 |

### Dashboard 认证配置

编辑 `~/.hermes/config.yaml`：

```yaml
dashboard:
  basic_auth:
    username: 'loyuruan'
    password_hash: 'scrypt$16384$8$1$...'   # 推荐，无明文落盘
    # password: '明文密码'                    # 备选
    secret: '<base64 随机 32+ 字节>'          # 固定密钥，重启后 session 不失效
```

**生成密码哈希：**
```bash
cd /Users/loyuruan/hermes-agent
python3 -c "from plugins.dashboard_auth.basic import hash_password; print(hash_password('你的密码'))"
```

### 登录端点路径

- ✅ **正确**: `POST /auth/password-login`（无 `/api/` 前缀）
- ❌ 错误: `POST /api/auth/password-login`（被 auth 中间件拦截返回 401 "no_cookie"）

### 请求体格式

```json
{"provider": "basic", "username": "loyuruan", "password": "1234oiCQ"}
```

- `provider` **必须提供**，值固定为 `"basic"`（BasicAuthProvider 注册名）
- 缺少 `provider` 返回 404（不泄露 provider 存在性）

### 验证命令

```bash
# 验证登录页可达
curl -s -o /dev/null -w "%{http_code}" http://192.168.5.4:9119/login
# → 200

# 验证密码登录
curl -s -X POST "http://192.168.5.4:9119/auth/password-login" \
  -H "Content-Type: application/json" \
  -d '{"provider":"basic","username":"loyuruan","password":"1234oiCQ"}'
# → {"ok":true,"next":"/"}
```

### LAN 绑定

launchd 默认用 `--host 127.0.0.1`，需修改 plist：

```xml
<!-- ~/Library/LaunchAgents/com.nousresearch.hermes.dashboard.plist -->
<!-- 改 <string>127.0.0.1</string> 为 <string>0.0.0.0</string> -->
```

```bash
launchctl unload ~/Library/LaunchAgents/com.nousresearch.hermes.dashboard.plist
launchctl load ~/Library/LaunchAgents/com.nousresearch.hermes.dashboard.plist
```

绑定非 loopback 地址时自动启用 auth gate（要求至少注册一个 DashboardAuthProvider）。

### 多实例共存

macOS 上 SO_REUSEADDR 允许两个 dashboard 绑定同一端口不同地址：
```
Python *:9119 (LISTEN)      # 手动/plist 改 0.0.0.0
Python 127.0.0.1:9119       # launchd 默认
```

### 日志

```
~/.hermes/logs/dashboard-auth.log         # 认证事件（登录成功/失败）
~/.hermes/logs/dashboard.launchd.out.log  # launchd stdout
~/.hermes/logs/dashboard.launchd.err.log  # launchd stderr
```

## provider 注册名

BasicAuthProvider 的 `name = "basic"`，`display_name = "Username & Password"`。注册时检查 `config.yaml` 中 `dashboard.basic_auth.username` 和 `password_hash`/`password` 是否非空。

## key 实现文件

- `plugins/dashboard_auth/basic/__init__.py` — BasicAuthProvider 实现
- `hermes_cli/dashboard_auth/routes.py` — 登录路由（`/auth/password-login`）
- `hermes_cli/web_server.py` — dashboard 启动入口（`start_server(host, port, ...)`）
- `hermes_cli/dashboard_auth/registry.py` — provider 注册表
