# MEMORY.md — 记忆体系分工

> 长期铁律和约束，L1 常驻。

## 原生 memory 写入失败处置

Hermes 原生 memory 只承载会话级临时备忘。若写入时报 `Memory at ... would exceed the limit`、`Replacement would put memory at ...` 或 `old_text is required for 'replace' action`，禁止继续盲目 add/replace；必须先读取现有 memory，压缩合并重叠条目后用精确 `old_text` replace。同一 turn 连续失败 3 次立即停止 memory 工具重试，改走 Rainevo/gbrain 经验记录或在回传中说明未写入原因。

## 核心原则

**Wiki 是核心记忆载体来源。** Hermes 原生 memory 工具仅承载会话级临时备忘。
本文件只定义记忆载体、写入边界和禁写内容；任务收口何时 crystallize、何时 commit 统一以 `rules/gates.md` 为准。

## 记忆层级与归属

| 层级 | 载体 | 负责方 | 容量约束 |
|---|---|---|---|
| L1 会话自动注入 | Hermes `memory` 工具写入 / `memory_char_limit` | Hermes 原生 | ≤ 2200 chars |
| L2 用户偏好注入 | Hermes `user_profile` 写入 / `user_char_limit` | Hermes 原生 | ≤ 1375 chars |
| L3 跨会话长期知识 | Wiki（raw → compiled → index）→ Rainevo gbrain 向量召回 | Rainevo | 无上限 |
| L4 结晶结论 / 复盘 / 决策 | Rainevo `crystallize` / `write` → 入 Wiki | Rainevo | 按需 |
| L5 真相源 / 证据 | `AGENTS.md`、`rules/memory.md`、profile `config.yaml`、gbrain | — | 不回源不被信 |

## 写入约束

### Hermes `memory` 工具（三段约束）

1. **只写会话级临时备忘**：当前 session 的工作上下文、任务中间状态、临时提醒
2. **禁止写入**：跨会话长期知识、复盘结论、交易决策、结构化 Wiki 内容
3. 上述禁止范围的内容统一走 Rainevo（`python3 -m skills.rainevo.cli crystallize` / `write`）后入 Wiki

### 读取/召回路径

- **L1 即时召回**：Hermes memory 注入（2200 chars 自动携带）
- **L3 深度召回**：`python3 -m skills.rainevo.cli recall "<query>"`
- **L5 真相核实**：grep Wiki compiled 目录 / gbrain 查询 / 直接读原始文档

## Wiki 作为记忆载体说明

Rainevo Wiki 管道是记忆的骨架：

```
原始采集（raw/）→ 编译提炼（compiled/）→ 索引（gbrain 向量/全文索引）→ 召回
```

- `raw/`：外部原始素材（新闻、研报、段子、星球帖子）
- `compiled/`：经过玄武编译的结构化知识条目
- gbrain：向量检索引擎，供 Rainevo recall 查询

**任何需要被长期保留的信息，最终都应进入 Wiki compiled 目录。** Hermes memory 中不应积累超出 2200 chars 的长期知识。

## 查询与召回优先级

- Hermes 查询信息、召回记忆、回答长期事实或复用经验时，必须优先查 Rainevo Wiki 知识库：`compiled/` → gbrain/Rainevo recall → 必要时回溯 `raw/`。
- AI / agent / 模型 / 工具链 / 架构 / 自动化问题优先查 `skills/rainevo/memory/MacClaw/ai/compiled`。
- 金融 / 投资 / 个股 / 行业 / 宏观 / 交易问题优先查 `skills/rainevo/memory/MacClaw/finance/compiled`。
- 阅读笔记、书籍/文章综合、非金融小作文优先查 `skills/rainevo/memory/MacClaw/reading/compiled`。
- Hermes 原生 memory、聊天上下文、日志、临时报告只能作为线索；不能替代 Wiki compiled 作为长期知识来源。

## 日常运行经验结晶

- 系统日常运行中的稳定经验、踩坑、修复模式、调度规则、模型/cron/权限/路径决策，凡是可复用且已验证，都必须结晶到 Rainevo：优先 `crystallize` / `write`，再进入 Wiki raw→compiled→index 路径。
- **目标路径固定**：agent/系统运行经验结晶统一写入 `ai/compiled/08-Agent运行经验/`。
- 任务闭环摘要也属于 L4：凡进入派工/执行闭环的任务，无论成功、失败、阻塞、取消，都必须在收口前至少写入一条 Rainevo crystallize；成功写结果和证据，失败写原因和下一步。
- 经验结晶要包含触发场景、判断依据、验证命令/证据、适用边界和禁止事项；避免只写结论口号。
- 只对临时现象、未验证猜测、一次性日志片段保留会话级记录；不得把长期运行经验滞留在 Hermes 原生 memory。高频 no-op cron 心跳不逐次进入长期结晶，按周期聚合；异常、失败、修复和规则变化不享受聚合豁免。

## 历史决策

- `memory-core` 已禁用（2026-06 主公明确）
- 长期记忆统一走 gbrain / Rainevo
- Hermes 原生 memory 只做会话级临时备忘
