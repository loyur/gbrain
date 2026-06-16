---
name: rainevo-core
description: 当需要处理 rainevo 共享基础设施、LLM 调用、配置或活跃上下文时使用。
---

# Core 共享基础设施

`core` 提供所有 rainevo 模块共享的能力。模块间不得交叉依赖，只依赖 `core`。

## 入口

- LLM 调用：`skills/rainevo/core/llm_config.py` — `call_llm()`, `call_llm_str()`
- 活跃上下文：`skills/rainevo/core/active_context.py`

## 规则

- LLM 统一用 `call_llm()`，不要在模块内散落 API Key 和 fallback 逻辑
- `core` 不依赖 rainevo 内其他模块

## Check

- [ ] 没有模块绕过 core 直接调用 LLM API
- [ ] 新增共享能力已放入 core 而非 scripts/
