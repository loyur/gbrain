# MEMORY.md — 记忆体系分工

> 长期铁律和约束，L1 常驻。

## 核心原则

**Wiki 是核心记忆载体来源。** Hermes 原生 memory 工具仅承载会话级临时备忘。

## 记忆层级与归属

| 层级 | 载体 | 负责方 | 容量约束 |
|---|---|---|---|
| L1 会话自动注入 | Hermes `memory` 工具写入 / `memory_char_limit` | Hermes 原生 | ≤ 2200 chars |
| L2 用户偏好注入 | Hermes `user_profile` 写入 / `user_char_limit` | Hermes 原生 | ≤ 1375 chars |
| L3 跨会话长期知识 | Wiki（raw → compiled → index）→ Rainevo gbrain 向量召回 | Rainevo | 无上限 |
| L4 结晶结论 / 复盘 / 决策 | Rainevo `crystallize` / `write` → 入 Wiki | Rainevo | 按需 |
| L5 真相源 / 证据 | `AGENTS.md`、`rules/memory.md`、`USER.md`、`hermes.json`、gbrain | — | 不回源不被信 |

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

## 历史决策

- `memory-core` 已禁用（2026-06 主公明确）
- 长期记忆统一走 gbrain / Rainevo
- Hermes 原生 memory 只做会话级临时备忘