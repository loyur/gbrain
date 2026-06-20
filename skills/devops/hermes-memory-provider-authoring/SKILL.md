---
name: hermes-memory-provider-authoring
description: Author, deploy, and monitor Hermes MemoryProvider plugins — forward RAG (prefetch), auto capture (sync_turn), session crystallization (on_session_end), and tool exposure. Covers the MemoryProvider ABC, plugin discovery, config wiring, monitoring, and rollback. Uses the rainevo/gbrain provider as a worked reference.
version: 1.0.0
author: Hermes User (大象)
platforms: [linux, macos]
metadata:
  hermes:
    tags: [hermes, memory, plugins, providers, RAG, knowledge-base]
    related_skills: [hermes-multi-role-system, gbrain-embeddings, hermes-routing-brain]
---

# Hermes MemoryProvider 插件开发

> 实现 Hermes 外部 memory provider 插件，实现每轮自动知识库检索（正向 RAG）和自动记录（反向 capture）。

## 架构

```
agents/run_agent.py
  └── agent/memory_manager.py  (MemoryManager)
        └── plugins/memory/<name>/__init__.py  (MemoryProvider 实现)

                    ┌──────────────────┐
                    │  MemoryManager   │
                    │  (单 provider)   │
                    └──────┬───────────┘
          ┌────────────────┼────────────────┐
          ▼                ▼                ▼
    prefetch()        sync_turn()     on_session_end()
    (每轮前)           (每轮后)         (会话结束)
    正向 RAG           反向 capture     结晶归档
```

### 核心原则

1. **单 provider 限制** — 同时只能激活一个外部 memory provider（`memory.provider: <name>`），防止 tool schema 膨胀和冲突
2. **Fail-open** — provider 不可用（gbrain 不可达、credential 缺失）不阻塞对话
3. **后台 prefetch** — `queue_prefetch()` 后台异步预取，`prefetch()` 返回缓存结果，不阻塞 LLM 调用
4. **覆盖语义** — put_page/capture 是 last-write-wins，无 append 无版本历史（需 read→merge→write 模式实现追加）
5. **写即嵌入** — gbrain put/capture 在调用内同步完成分块+嵌入，无需等 cron sync

---

## MemoryProvider ABC 核心 hook

```python
from agent.memory_provider import MemoryProvider

class MyProvider(MemoryProvider):

    @property
    def name(self) -> str:
        return "my-provider"

    def is_available(self) -> bool:
        """仅检查配置/依赖，不做网络调用"""
        return shutil.which("gbrain") is not None

    def get_config_schema(self):
        """hermes memory setup 的配置项定义"""
        return [
            {"key": "api_key", "description": "...", "secret": True, "env_var": "MY_KEY"},
        ]

    def initialize(self, session_id: str, **kwargs) -> None:
        """会话初始化时调用。创建资源、预热。支持 fail-open。"""
        pass

    # --- 正向 RAG ---
    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """每轮对话前调用。返回 context 字符串注入 system prompt，空串=无命中。
        必须快——用后台线程缓存结果，这里只返回缓存。"""
        # 从 queue_prefetch 缓存中取结果
        return self._cached_context  or ""

    def queue_prefetch(self, query: str, *, session_id: str = "") -> None:
        """每轮对话后异步触发，为下一轮 prefetch 准备缓存。
        启动后台线程执行实际查询。"""
        threading.Thread(target=self._do_query, args=(query,), daemon=True).start()

    # --- 反向记录 ---
    def sync_turn(self, user_content: str, assistant_content: str,
                  *, session_id: str = "", messages=None) -> None:
        """每轮对话后调用。将有价值内容写入知识库。
        需要非阻塞——启动后台线程。"""
        if self._is_trivial(assistant_content):
            return  # 跳过闲谈
        threading.Thread(target=self._do_capture,
                         args=(user_content, assistant_content), daemon=True).start()

    # --- 会话结晶 ---
    def on_session_end(self, messages) -> None:
        """会话结束时调用。提取关键决策/结论写入知识库。"""
        summary = self._build_summary(messages)
        self._gbrain_capture(f"crystallization-{session_id}", summary)

    # --- 工具暴露（可选）---
    def get_tool_schemas(self):
        """暴露额外工具给 agent 手动调用"""
        return [QUERY_SCHEMA, SAVE_SCHEMA]  # OpenAI function calling 格式

    def handle_tool_call(self, tool_name: str, args, **kwargs) -> str:
        """处理工具调用"""
        if tool_name == "my_query":
            return json.dumps(self._gbrain_query(args["query"]))
        ...
```

### hook 执行顺序

```
initialize() → [每轮: prefetch() → LLM → sync_turn() → queue_prefetch()] → on_session_end()
```

### 可选 hook

| hook | 触发时机 | 用途 |
|---|---|---|
| `on_turn_start(turn, msg)` | 每轮开始 | 计数、scope 管理 |
| `on_session_switch(new_id)` | session 切换（/resume/branch/reset） | 更新 per-session 状态 |
| `on_pre_compress(messages)` | 上下文压缩前 | 从即将丢弃的消息中提取 insights |
| `on_delegation(task, result)` | 子任务完成 | 父 provider 观察子任务输出 |
| `on_memory_write(action, target, content)` | 内置 memory 写入 | 镜像到后端 |

---

## 部署与激活

### 文件结构

```
$HERMES_HOME/plugins/<name>/
├── __init__.py      # MemoryProvider 主实现（必需）
├── plugin.yaml      # 元数据 name/description/version/type: memory
└── cli.py           # 可选 CLI 子命令（hermes memory setup 调用）
```

### 发现路径

Hermes 按以下顺序扫描，bundled 优先：
1. `plugins/memory/<name>/`（Hermes 源码内置）
2. `$HERMES_HOME/plugins/<name>/`（用户安装）

每个目录的 `__init__.py` 必须包含 `register(collector)` 函数或 `MemoryProvider` 子类。

### 激活

```yaml
# ~/.hermes/config.yaml
memory:
  provider: rainevo  # 设为 provider name
  memory_enabled: true
```

```bash
# 验证加载
hermes memory status    # 显示 active provider

# 重启生效（当前会话不加载 provider）
# 需要 /reset 或新 hermes 进程
```

### 回滚

```bash
# 关闭 provider
hermes config set memory.provider ''
# 或改 config.yaml
sed -i '' 's/provider: rainevo/provider: '"''"'/' config.yaml

# 新会话生效
```

回滚后：MCP 手动查询仍可用，知识库数据不受影响。

---

## 监控

### 内建日志

```python
# __init__.py 中添加统计日志
import json, os, threading
_STATS_PATH = os.path.expanduser("~/.hermes/state/rainevo_provider_stats.jsonl")
_stats_lock = threading.Lock()

def _log_stat(event: dict):
    with _stats_lock:
        with open(_STATS_PATH, "a") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

# prefetch 时记录
_log_stat({
    "ts": datetime.now().isoformat(),
    "event": "prefetch",
    "query_len": len(query),
    "hit_count": len(results),
    "context_chars": len(context_str),
    "elapsed_ms": round((t1 - t0) * 1000),
})

# sync_turn 时记录
_log_stat({
    "ts": datetime.now().isoformat(),
    "event": "sync_turn",
    "captured": True,  # or False (trivial skipped)
    "turn_len": len(assistant_content),
})
```

### 自动节流

```python
# 连续 N 次空命中 → 降低 prefetch 频率
_consecutive_misses = 0
_PREFETCH_EVERY_N = 1  # 初始每轮

def queue_prefetch(self, query, *, session_id=""):
    if _consecutive_misses >= 10:
        _PREFETCH_EVERY_N = 3  # 降频到每 3 轮
    if self._turn_count % _PREFETCH_EVERY_N != 0:
        return
    ...
```

### Cron 健康检查

```
每天早上 09:00 → gbrain query "hermes-session" + gbrain stats → 飞书汇报
```

检查项：
- 是否有 hermes-session 类型页面（证明 sync_turn 在写）
- prefetch 是否有命中痕迹
- 连续 7 天无活动 → 建议关闭

参考：`cron job rainevo-provider-health-check (d9ff8cf23b33)`

---

## 评价标准

| 标准 | 说明 |
|---|---|
| **必要性** | 中等偏高。从"手动查知识库"升级为"系统自动注入"，省去 1 步操作。对需要召回的场景（A 股/持仓/策略问答）提升明显。 |
| **Token 消耗** | 约 50-150 tokens/轮（prefetch context，~200-500 chars）。日均 100 轮 ≈ 5K-15K tokens，可控。sync_turn 不消耗 LLM tokens。 |
| **延迟影响** | 0（后台 prefetch 缓存）。prefetch 返回缓存结果，不阻塞 LLM 调用。 |
| **回滚安全** | 极其简单。改一行 config + /reset 即可彻底关闭，不影响现有知识库和 MCP 工具。 |

---

## 陷阱

### 1. 无 append 语义
put_page/capture 是覆盖（last-write-wins），无版本历史。
sync_turn 若需累积多轮对话 → 必须 read→合并→put。

### 2. capture status 不可靠
带 `--slug` 时偶发返回 `skipped` 但实际已写入。
自动化**切勿**依赖 status 判断写入成功，用 `gbrain get` 或 content_hash 验证。

### 3. write-through 双写
put/capture 同时写 DB + 磁盘 `.md`。清理时须 DB soft-delete + 删除磁盘文件双清，
否则下次 sync 可能从残留文件复活页面。

### 4. provider 在当前会话不生效
memory provider 只在 agent 启动时加载一次。
改了 `memory.provider` 后须 `/reset` 或新进程才生效。

### 5. 批量 sync 不适合单页写入
`gbrain sync` 是 git→brain 的批量通道，单页写绕道 sync 会引入 git pull + 全量 diff 延迟。
低延迟写入走 put/capture。
