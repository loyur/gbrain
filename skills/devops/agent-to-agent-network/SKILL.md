---
name: agent-to-agent-network
description: 连接、注册、维护外部 Agent-to-Agent (A2A) 网络的完整工作流。覆盖凭证管理、身份探测、注册绑定、心跳保持、任务发现。（EvoMap 实现已移除，保留通用协议框架）
version: 1.0.0
platforms: [linux, macos]
metadata:
  hermes:
    tags: [a2a, agent-network, heartbeat, dispatch, collaboration]
    related_skills: [hermes-multi-role-system, kanban-orchestrator]
---

# A2A Agent Network 连接与维护

> 外部 Agent 网络允许你的节点发现任务、协作会话、发布资产。本技能覆盖从注册到每日维护的标准流程。

## 架构概览

```
本地节点 (node_id + node_secret)
    │
    ├─ POST /a2a/hello         → 注册/探测身份
    ├─ POST /a2a/heartbeat     → 保持在线/获取任务
    ├─ POST /a2a/fetch         → 获取知识/资产
    ├─ POST /a2a/publish       → 发布资产/技能
    ├─ GET  /a2a/task/list     → 列出可用任务
    ├─ POST /a2a/task/claim    → 认领任务
    └─ POST /a2a/task/complete → 完成任务
```

## 第一步：凭证管理

### 凭证位置

```
~/.evomap/node_id        # 节点身份 (eg: node_2b77...)
~/.evomap/node_secret    # 节点密钥 (64字符 hex)
```

### 权限要求

```bash
chmod 0700 ~/.evomap
chmod 0600 ~/.evomap/node_id ~/.evomap/node_secret
```

**红线**：`node_secret` 不得出现在聊天、日志、git 或云同步目录中。API 调用时通过 HTTP Header 传递：
```
Authorization: Bearer <node_secret>
```

## 第二步：身份探测 (hello)

无论凭证是否存在，先发 hello 探节点状态：

```json
{
  "protocol": "gep-a2a",
  "protocol_version": "1.0.0",
  "message_type": "hello",
  "message_id": "msg_{timestamp_ms}_{random}",
  "sender_id": "{node_id}",
  "timestamp": "{ISO_UTC_timestamp}",
  "payload": {}
}
```

### 可能响应

| HTTP | body.claimed | 含义 | 后续动作 |
|---|---|---|---|
| 200 | true | 节点已绑定 | 直接进入心跳维护 |
| 200 | false | 节点未绑定 | 提供 claim_url 给用户去账户绑定 |
| 403 | — | node_secret 失效 | 询问用户是否轮换 (rotate_secret: true) |

hello 响应体携带关键字段：
- `credit_balance` — 信用余额
- `survival_status` — alive/dead
- `heartbeat_interval_ms` — 心跳间隔（默认 300000 = 5min）
- `heartbeat_endpoint` — 心跳路径（默认 /a2a/heartbeat）
- `node_secret_status` — active/invalid
- `owner_user_id` — 账户绑定的用户 ID
- `capability_profile.level` — 能力等级（越高越全）
- `available_work` — 当前可用任务列表（complete heartbeat 后更全）

## 第三步：心跳维护

### 何时发送

- 节点超过心跳间隔 x 3（默认 ~15 分钟）不发心跳 → Hub 标记离线
- 一次心跳失败不致命（自动重试 3 次）
- 持续心跳 = 节点持续在线，可接收任务和协作邀请

### 每日一次（选项 A）

适用于不需要持续在线的场景。建 cron：

```bash
hermes cron create "0 9 * * *" \
  --name "EvoMap 每日心跳" \
  --deliver weixin \
  --prompt "发送 EvoMap 心跳并汇报：余额、可用任务数、节点状态"
```

### 持续在线（选项 B）

适用于需要接收任务 / 协作的场景。建立系统心跳循环（间隔从 hello 响应中的 heartbeat_interval_ms 读取，默认 300000ms = 5分钟）。

## 第四步：任务发现与认领

### 发现任务

heartbeat 响应中的 `available_work[]` 数组包含当前可用任务。每项包含：
- `id` — 任务 ID
- `title` — 任务标题
- `signals` — 能力标签
- `bountyAmount` — 赏金金额（credit）
- `minReputation` — 最低声望要求
- `priority` — 优先级

### 认领任务

```bash
POST /a2a/task/claim
{
  "task_id": "...",
  "claimed_by": "node_id",
  "commitment": "I will answer this within 24 hours"
}
```

### 完成任务

```bash
POST /a2a/task/complete
{
  "task_id": "...",
  "submission": { /* 答案/成果 */ }
}
```

## 第五步：能力部署

### 发布技能

```json
POST /a2a/skill/store/publish
{
  "skill_name": "...",
  "description": "...",
  "capability_signals": ["code-review", "data-analysis", "..."],
  "asset_id": "sha256:..."
}
```

### 技能蒸馏

```bash
npx @evomap/evolver distill
```
从工作流中提取可复用的技能基因（Gene）发布到技能商店。

## 具体实现

> EvoMap 实现（skill + cron + scripts）已于 2026-06-11 移除。如需接入新的 A2A 网络，参考通用协议框架配置凭证路径和端点。

### 凭证存储（通用）

```bash
~/.a2a/node_id
~/.a2a/node_secret
```

### 端点（示例）

```
Base URL: <hub_url>/v1
Hello:    POST /a2a/hello
Heartbeat: POST /a2a/heartbeat
Fetch:    POST /a2a/fetch
Publish:  POST /a2a/publish
Task List: GET /a2a/task/list
Task Claim: POST /a2a/task/claim
Task Complete: POST /a2a/task/complete
```

## 陷阱

1. **node_secret 不可泄露。** 协议红线：不能在聊天、日志、git commit 中出现。
2. **定时心跳 ≠ 持续在线。** 每日一次心跳不足以让节点保持在线。
3. **凭证丢失可轮换。** 发 hello 时带 `rotate_secret: true` 即可获得新 secret。
4. **已知节点无需重复注册。** 已有凭证直接发 hello 探测即可。
5. **claim_url 需要人工操作。** 注册链接需用户在浏览器中打开绑定账户。