# MEMORY.md — 记忆体系分工

> 记忆载体、写入边界和召回路径的唯一规则源。任务收口何时 crystallize、何时 commit，以 `rules/gates.md` 为准。

## 核心原则

- Hermes 原生 memory/user_profile 只承载短上下文和偏好注入，不存长期知识。
- 跨会话知识、复盘结论、运行经验、交易决策、结构化 Wiki 内容统一进入 Rainevo Wiki，再由 gbrain/Rainevo recall 召回。
- gbrain 是索引和召回入口，不替代真相源；关键结论必须回源到规则、compiled 文档、profile `config.yaml` 或原始材料。

## 原生 Memory 写入失败

Hermes 原生 memory 写入时报 `Memory at ... would exceed the limit`、`Replacement would put memory at ...` 或 `old_text is required for 'replace' action` 时：

1. 禁止继续盲目 add/replace。
2. 先读取现有 memory，压缩合并重叠条目。
3. 用精确 `old_text` replace。
4. 同一 turn 连续失败 3 次立即停止 memory 工具重试，改走 Rainevo/gbrain 经验记录，或在回传中说明未写入原因。

## 记忆层级

| 层级 | 载体 | 负责方 | 边界 |
|---|---|---|---|
| L1 会话自动注入 | Hermes `memory` / `memory_char_limit` | Hermes 原生 | ≤2200 chars，只放当前 session 临时备忘 |
| L2 用户偏好注入 | Hermes `user_profile` / `user_char_limit` | Hermes 原生 | ≤1375 chars，只放稳定偏好 |
| L3 跨会话长期知识 | Rainevo Wiki raw → compiled → index | Rainevo/玄武 | 无上限，供 recall |
| L4 结晶结论/复盘/决策 | `python3 -m skills.rainevo.cli crystallize` / `write` | Rainevo/执行角色 | 可复用且已验证的经验 |
| L5 真相源/证据 | `AGENTS.md`、`rules/*.md`、profile `config.yaml`、Wiki compiled、原始文档 | 对应资产 owner | 不回源不被信 |

## Hermes `memory` 工具

只写：

- 当前 session 的工作上下文。
- 任务中间状态。
- 临时提醒。

禁止写：

- 跨会话长期知识。
- 复盘结论和运行经验。
- 交易决策。
- 结构化 Wiki 内容。

上述禁止范围统一走 Rainevo。

## Rainevo Wiki

canonical raw/compiled store：

```text
skills/rainevo/memory/MacClaw/
```

管道：

```text
原始采集 raw/ → 玄武编译 compiled/ → gbrain/Rainevo index → recall → 必要时回源
```

常用路径：

- AI / agent / 模型 / 工具链 / 架构 / 自动化：`skills/rainevo/memory/MacClaw/ai/compiled`
- 金融 / 投资 / 个股 / 行业 / 宏观 / 交易：`skills/rainevo/memory/MacClaw/finance/compiled`
- 阅读 / 摘录 / 主题材料：`skills/rainevo/memory/MacClaw/reading/compiled`

日常运行经验结晶目标路径固定为：

```text
skills/rainevo/memory/MacClaw/ai/compiled/08-Agent运行经验/
```

## 查询与召回优先级

1. 规则、角色、门禁、路径问题：先读 `AGENTS.md` / `rules/*.md` / profile `SOUL.md` / `config.yaml`。
2. 跨会话经验、踩坑、权限、provider、cron、实盘边界：用 Rainevo recall，再回源。
3. Wiki 编译、索引、健康度：派玄武。
4. 信息不确定或影响高后果操作：回源核实后再派工。

## 历史决策

- 长期记忆统一走 Rainevo Wiki/gbrain。
- Hermes 原生 memory 不扩容为长期知识库。
- 不在 Hermes 外另建第二套长期记忆系统。
