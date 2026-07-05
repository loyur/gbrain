---
title: "QMT xtquant 直连经验"
type: "compiled"
domain: "finance"
category: "交易规则"
sources:
  - "finance_wiki:qmt-xtquant-direct-connection"
provenance: {"compiled_at": "2026-06-23T21:22:03+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "", "latency_ms": 37922.81, "model": "astron-code-latest",
        "ok": true, "provider": "xunfei"}], "llm_provider": "xunfei", "raw_file": "macraw/finance/QMT实盘/qmt-xtquant-direct-connection.md",
  "workflow": "wiki_manager.compile"}
created: "2026-04-10"
updated: "2026-06-23"
status: "published"
confidence: "high"
generated_by: "wiki_manager"
source_memory_id: "finance_wiki:qmt-xtquant-direct-connection"
tags:
  - "QMT"
  - "xtquant"
  - "实盘交易"
  - "连接经验"
  - "排障"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# QMT xtquant 直连经验

## 摘要
xtquant 本地 IPC 模式通过共享内存队列（userdata_mini 目录）与 QMT 客户端通信，不需要监听 18811 端口。核心要点：每次连接必须使用随机 session_id；subscribe 成功与否取决于账户号是否正确；路径格式必须使用完整长路径；connect 失败时禁止调用 xt.stop()，否则可能死锁。

---

## 关键信息

### Session ID 策略
- **结论**：每次连接必须使用随机 session_id（`random.randint(100000, 999999)`），禁止使用固定值。
- **原因**：固定 session_id 容易命中服务器端残留的僵尸会话（实测 999999 和 888888 都是僵尸会话）；同一个 session_id 在 3 秒内重复 connect 会失败；随机 session_id 可大幅降低冲突概率。
- **已废弃旧结论**：~~使用固定 session ID 999999（避免冲突）~~ → 2026-04-21 修正为随机值。
- **代码示例**：
```python
import random
import xtquant.xttrader as xttrader
from xtquant.xttype import StockAccount

session_id = random.randint(100000, 999999)
XTQUANT_PATH = r"C:\国金证券QMT交易端\userdata_mini"
xt = xttrader.XtQuantTrader(XTQUANT_PATH, session_id)
xt.start()
time.sleep(3)
ret = xt.connect()  # 0=成功，-1=失败
```

### Subscribe 与账户号验证
- **结论**：subscribe 成功与否取决于账户号是否正确。
- **实测结果**：
| 账户 | subscribe 返回值 | 状态 |
|------|-----------------|------|
| `8886680330` | 0 | ✅ 可用 |
| `55001882` | -1 | ❌ 不可用（可能已停用或不支持 xtquant） |
- **影响**：subscribe 返回 -1 时，`query_stock_positions` 和 `query_stock_asset` 返回空/None；需确认券商开通的实盘账户号码，旧账户可能已停用。
- **代码示例**：
```python
account = StockAccount('8886680330')
subscribe_result = xt.subscribe(account)
if subscribe_result == 0:
    positions = xt.query_stock_positions(account)
    asset = xt.query_stock_asset(account)
else:
    print("subscribe 失败，账户可能未开通 xtquant 权限")
```

### 路径格式
- **结论**：必须使用完整长路径，不能用 8.3 短路径格式。
- **实测结果**：
| 格式 | 示例 | 是否可用 |
|------|------|---------|
| 完整长路径 | `C:\国金证券QMT交易端\userdata_mini` | ✅ 可用 |
| 短路径 8.3 | `C:\国金证~1\userdata_mini` | ❌ 连接失败 |
- **已废弃旧结论**：~~Windows 短路径 8.3 格式是 xtquant IPC 连接的唯一可用格式~~ → 2026-04-21 修正为完整长路径。

### xt.stop() 死锁风险
- **结论**：connect 失败（ret=-1）时禁止调用 xt.stop()，否则可能死锁。
- **安全场景**：connect 成功 (ret=0) 或 subscribe 失败时调用 stop() 是安全的。
- **解决方案**：使用 `is_connected` 标志位保护，只在 connect 成功时才在 finally 中调 stop()：
```python
is_connected = False
try:
    xt.start()
    time.sleep(3)
    ret = xt.connect()
    if ret == 0:
        is_connected = True
    else:
        print(f"connect 失败，ret={ret}")
finally:
    if is_connected:
        xt.stop()
```

### QMT 极简模式与权限判断
- **结论**：QMT 登录界面必须勾选"极简模式"，否则 XtMiniQmt 不加载 xtquant 接口模块。
- **券商权限判断**：检查 `userdata_mini\up_queue_xtquant` 目录是否存在：存在则已开通 xtquant 权限，不存在则需联系券商开通。

### Session 0 问题
- **结论**：Windows Scheduled Task 默认运行在 Session 0，无法连接 xtquant。
- **根因**：miniQMT 运行在用户桌面 Session（如 Session 3），xtquant IPC 使用命名管道，Session 0 无法跨会话访问。
- **解决方案**：改用 Windows 用户启动项代替 Scheduled Task（`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\`）。
- **验证方法**：`qwinsta` 查看当前 Session ID。

### SSH 远程执行注意事项
- **保持连接活跃**：长时间 SSH 连接需设置防止 NAT 断连：
```bash
ssh -o ServerAliveInterval=10 -o ServerAliveCountMax=3 Administrator@8.163.59.187
```
- **密码传递**：必须使用 `sshpass -e`（SSHPASS 环境变量），不能用 `-p` 明文。
- **管道模式阻塞问题**：subprocess.run 管道模式传递大型脚本时可能阻塞，临时方案是将脚本写入 Windows 临时文件后执行。

### Crontab 调用示例
```bash
15 9 * * 1-5 cd /Users/loyu/.openclaw/workspace && /Users/loyu/.openclaw/venv/bin/python -m modules.qmt.scripts.pre_market_check >> /Users/loyu/.openclaw/logs/qmt_cron.log 2>&1

30 12 * * 1-5 cd /Users/loyu/.openclaw/workspace && /Users/loyu/.openclaw/venv/bin/python -m modules.qmt.scripts.midday_plan >> /Users/loyu/.openclaw/logs/qmt_cron.log 2>&1

40 20 * * 1-5 cd /Users/loyu/.openclaw/workspace && /Users/loyu/.openclaw/venv/bin/python -m modules.qmt.scripts.post_market_review >> /Users/loyu/.openclaw/logs/qmt_cron.log 2>&1
```
- **注意事项**：所有脚本需处理 connect 失败的情况；使用 `is_connected` 标志位保护 stop() 调用；日志输出到指定目录便于排查。

### 完整连接代码模板
```python
import random
import time
import xtquant.xttrader as xttrader
from xtquant.xttype import StockAccount

def connect_qmt():
    """
    连接 QMT xtquant 的完整模板
    返回: (xt_trader, account, is_connected)
    """
    XTQUANT_PATH = r"C:\国金证券QMT交易端\userdata_mini"
    ACCOUNT_ID = '8886680330'
    
    session_id = random.randint(100000, 999999)
    xt = xttrader.XtQuantTrader(XTQUANT_PATH, session_id)
    
    is_connected = False
    try:
        xt.start()
        time.sleep(3)
        ret = xt.connect()
        if ret != 0:
            print(f"[ERROR] connect 失败，ret={ret}")
            return xt, None, False
        
        is_connected = True
        print(f"[INFO] connect 成功，session_id={session_id}")
        
        account = StockAccount(ACCOUNT_ID)
        subscribe_ret = xt.subscribe(account)
        if subscribe_ret != 0:
            print(f"[ERROR] subscribe 失败，ret={subscribe_ret}，请检查账户号是否正确")
            return xt, account, is_connected
        
        print(f"[INFO] subscribe 成功，account={ACCOUNT_ID}")
        positions = xt.query_stock_positions(account)
        asset = xt.query_stock_asset(account)
        print(f"[INFO] 持仓数量: {len(positions) if positions else 0}")
        print(f"[INFO] 总资产: {asset.total_asset if asset else 'N/A'}")
        
        return xt, account, is_connected
        
    except Exception as e:
        print(f"[ERROR] 连接异常: {e}")
        return xt, None, is_connected

def disconnect_qmt(xt, is_connected):
    """
    安全断开连接
    """
    if is_connected and xt:
        xt.stop()
        print("[INFO] 已安全断开连接")
    else:
        print("[INFO] 连接未建立，无需断开")

if __name__ == "__main__":
    xt, account, is_connected = connect_qmt()
    try:
        if is_connected and account:
            pass
    finally:
        disconnect_qmt(xt, is_connected)
```

---

## 来源锚点

- [S1] qmt-xtquant-direct-connection — `macraw/finance/QMT实盘/qmt-xtquant-direct-connection.md` — 原始分类：交易规则

## 板块归类
交易规则

## 时间线

### 自动提取时间线

- 2026-04-01 — > 来源：2026-04-10 排查国金证券 QMT miniQMT Python 接口（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — 2026-04-21 | session_id 从固定 999999 改为随机值 | 实测发现 999999 是僵尸会话，固定值导致频繁连接失败（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — 2026-04-21 | 新增 subscribe 账户验证经验 | 实测发现 55001882 账户已停用，8886680330 可用（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — 2026-04-21 | 新增各 API 行为详细记录 | 实测验证各 API 表现（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — 2026-04-21 | 路径格式明确为完整长路径 | 实测验证短路径 8.3 格式导致连接失败（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — > **状态：已废弃 / 已修正**（2026-04-21）（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — > 更新：2026-04-21 修正 session_id 策略、subscribe 账户验证（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — `55001882` | -1 | ❌ 不可用（可能已停用或不支持 xtquant） | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — `8886680330` | 0 | ✅ 可用 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — connect 失败 (ret=-1) | ❌ 可能死锁 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — connect 成功 (ret=0) | ✅ 安全 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — subscribe 失败 | ✅ 安全 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — ✅ 随机 session_id | `random.randint(100000, 999999)` | 连接成功率高 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — ❌ 固定 session_id | `999999` 或 `888888` | 频繁返回 -1 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — 完整长路径 | `C:\国金证券QMT交易端\userdata_mini` | ✅ 可用 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）
- 2026-04-02 — 短路径 8.3 | `C:\国金证~1\userdata_mini` | ❌ 连接失败 | 2026-04-21 实测（来源：[S1] qmt-xtquant-direct-connection）

## 关联知识

### 自动交叉链接

- 领域索引: [[finance/index|FINANCE 知识库索引]]

## 冲突与待核实

- 正文包含风险词，建议人工核实并记录。
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
