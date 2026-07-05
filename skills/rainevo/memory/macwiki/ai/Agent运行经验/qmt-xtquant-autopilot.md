---
title: "qmt-xtquant-autopilot"
type: "compiled"
domain: "ai"
category: "Agent运行经验"
sources:
  - ".learnings/2026-04-11/qmt-xtquant-autopilot.md"
provenance: {"compiled_at": "2026-06-30T05:34:04+00:00", "final_compile": "llm", "final_compiler_role": "wiki_manager_llm",
  "llm_attempts": [{"error": "local provider failed; falling back: RemoteDisconnected:
          Remote end closed connection without response", "latency_ms": 25157.22,
        "model": "glm-4.7", "ok": false, "provider": "zai"}, {"error": "", "latency_ms": 
          12589.05, "model": "deepseek-v4-flash", "ok": true, "provider": "deepseek"}],
  "llm_provider": "deepseek", "raw_file": "macraw/ai/ai-trends-info/qmt-xtquant-autopilot.md",
  "workflow": "wiki_manager.compile_batch"}
created: "2026-05-02"
updated: "2026-06-30"
status: "draft"
confidence: "medium"
generated_by: "wiki_manager"
date: "2026-04-11"

<!-- AUTO-GENERATED:WIKI-MANAGER START -->
# qmt-xtquant-autopilot

## 摘要
本编译页总结了 Windows 环境下使用迅投 QMT miniQMT 客户端 + xtquant Python API 实现全自动追踪止盈止损部署的核心经验。核心问题在于 Session 0 无法跨会话访问 miniQMT 的 IPC 命名管道，解决方案是改用用户启动项而非 Scheduled Task。xtquant 实时行情的正确用法是 `subscribe_quote()` 配合每 5 秒轮询 `get_full_tick()`。非交易时段需要工作日判断、午休跳过和日终退出逻辑。

## 关键信息

### 1. Session 0 连接问题与解决
**现象**
- `XtQuantTrader.connect()` 在 PowerShell / Task Scheduler 返回 -1（连接失败）
- SSH 交互会话返回 0（连接成功）
**根因**
- miniQMT 运行在用户桌面 Session 3
- xtquant IPC 采用命名管道，Session 0 无法跨会话访问 Session 3 的 miniQMT
**解决**
- 改用 Windows 用户启动项（`%APPDATA%\...\Startup\`）代替 Scheduled Task
- 脚本随用户登录跑在 Session 3，可正常访问 miniQMT IPC
**两者并存策略**
- 启动项：用户登录即触发，随 Session 3 运行
- Task Scheduler：工作日 9:20 强制触发作为兜底（需注意 Session 0 问题）

### 2. xtquant API 正确用法
**实时行情订阅**
`subscribe_quote(code, period='tick', count=0)` → 返回 1 表示成功
- `subscribe_quote()` 仅注册回调，不直接触发推送
- 需配合轮询获取数据
**获取 Tick 数据**
`get_full_tick([code_list])` → 参数必须是 list，返回 dict
- key 是 stock_code，value 含 `lastPrice`、`open`、`high`、`low`、`amount`、`volume`
- 无 `get_tick()` / `get_quote()` 等方法
**推荐轮询频率**
- 每 5 秒调用一次 `get_full_tick()` 性价比最高
- `subscribe_quote` 后需等待首次 tick：`time.sleep(2)`
**常见 API 错误**
- `get_tick()` 不存在 → 用 `get_full_tick(['code'])`
- `get_full_tick('code')` 参数类型错误 → 必须传 list

### 3. Windows 部署架构
**用户启动项**
- 路径：`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\miniQMT_monitor.bat`
- 优点：Session 3，可访问 miniQMT IPC
- 触发：用户登录即运行
**Task Scheduler**
- 名称：`QMTTrailingStop`
- 配置：工作日 9:20 + 登录触发
- 限制：Session 0，非交互式，不适合需要连接 GUI 客户端 IPC 的场景
**踩坑记录**
| 问题 | 原因 | 解决 |
|------|------|------|
| connect 返回 -1 | Session 0 无法访问 Session 3 miniQMT | 改用用户启动项 |
| `get_tick()` 不存在 | API 名错误 | 用 `get_full_tick(['code'])` |
| `get_full_tick()` 参数类型错误 | 需传 list | `xtdata.get_full_tick([code])` |
| PowerShell `-Confirm:\$false` 语法 | 转义错误 | 用单引号包裹整个 command |
| Task 上次结果 267011 | 任务被禁用/残留 | 先 `Unregister`，再重建 |
| 中文路径 `C:\国金证券QMT交易端\` 乱码 | 编码问题 | 用短路径 `C:\国金证~1\userdata_mini` |
| `subscribe_quote` 返回 1 但 tick 全是 0 | count=0 注册后未等待 | `time.sleep(2)` 等待首次 tick |

### 4. 非交易时段处理
**工作日判断**
- `datetime.now().weekday() < 5` → 周一到周五
**午休跳过**
- 11:30 - 13:00 禁止轮询，避免无效请求
**日终退出**
- 15:05 后停止，避免空跑
**关键路径**
- Windows 脚本：`C:\Users\Administrator\Documents\trailing_stop_windows_v2.py`
- 启动项：`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\miniQMT_monitor.bat`
- Task Scheduler：`QMTTrailingStop`
- 日志：`C:\Users\Administrator\qmt_logs\startup.log`

## 来源锚点

- [S1] `macraw/ai/ai-trends-info/qmt-xtquant-autopilot` (qmt-xtquant-autopilot) — `macraw/ai/ai-trends-info/qmt-xtquant-autopilot.md` — 原始分类：Agent运行经验

## 板块归类
learnings

## 时间线

### 自动提取时间线

- 2026-04-01 — `.learnings/2026-04-11/qmt-xtquant-autopilot.md`（来源：[S1] `macraw/ai/ai-trends-info/qmt-xtquant-autopilot` (qmt-xtquant-autopilot)）
- 2026-04-01 — date: 2026-04-11（来源：[S1] `macraw/ai/ai-trends-info/qmt-xtquant-autopilot` (qmt-xtquant-autopilot)）

## 关联知识

### 自动交叉链接

- 领域索引: [[ai/index|AI 知识库索引]]
<!-- AUTO-GENERATED:WIKI-MANAGER END -->

## Manual Notes
