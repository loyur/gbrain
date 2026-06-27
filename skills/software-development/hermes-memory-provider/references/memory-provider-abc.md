# MemoryProvider ABC Interface Reference

> Source: `agent/memory_provider.py` (Hermes Agent v0.17.0)

## Complete Interface

```python
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

class MemoryProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        """Short identifier (e.g. 'builtin', 'honcho', 'rainevo')."""

    @abstractmethod
    def is_available(self) -> bool:
        """Quick availability check. No network calls. Just config/deps."""

    @abstractmethod
    def initialize(self, session_id: str, **kwargs) -> None:
        """Called once at agent startup.
        kwargs always include:
          - hermes_home (str): Active HERMES_HOME directory
          - platform (str): "cli", "telegram", "discord", "cron"
          - agent_context (str): "primary", "subagent", "cron", "flush"
          - agent_identity (str): Profile name
          - agent_workspace (str): Shared workspace name
          - parent_session_id (str): For subagents
          - user_id (str): Platform user identifier
        """

    def system_prompt_block(self) -> str:
        """Static text for system prompt. Return '' to skip."""

    def prefetch(self, query: str, *, session_id: str = '') -> str:
        """正向RAG: called BEFORE each LLM call.
        Return formatted context text or ''. Must be fast (<3s)."""

    def queue_prefetch(self, query: str, *, session_id: str = '') -> None:
        """Queue background recall for the NEXT turn. Default no-op."""

    def sync_turn(self, user_content: str, assistant_content: str, *,
                  session_id: str = '',
                  messages: Optional[List[Dict[str, Any]]] = None) -> None:
        """反向记录: called AFTER each turn. Non-blocking preferred."""

    @abstractmethod
    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Return OpenAI-format tool schemas or []."""

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any],
                         **kwargs) -> str:
        """Handle custom tool call. Must return JSON string."""

    def shutdown(self) -> None:
        """Clean shutdown — flush queues, close connections."""

    # -- Optional hooks --

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None: ...
    def on_session_end(self, messages: List[Dict[str, Any]]) -> None: ...
    def on_session_switch(self, new_session_id: str, **kwargs) -> None: ...
    def on_pre_compress(self, messages: List[Dict[str, Any]]) -> str: ...
    def on_delegation(self, task: str, result: str, **kwargs) -> None: ...
    def get_config_schema(self) -> List[Dict[str, Any]]: ...
    def save_config(self, values: Dict[str, Any], hermes_home: str) -> None: ...
    def on_memory_write(self, action: str, target: str, content: str, **kwargs) -> None: ...
```

## Lifecycle Flow

```
Session Start:
  → MemoryManager.__init__()
  → provider.initialize(session_id, **kwargs)
  → provider.system_prompt_block() → injected into system prompt

Each Turn:
  → provider.on_turn_start(turn_number, message)
  → context = provider.prefetch(user_message)      ← 正向 RAG
  → LLM call (context injected into prompt)
  → provider.sync_turn(user_msg, assistant_response) ← 反向记录
  → provider.queue_prefetch(user_msg)               ← prefetch 下一轮

Session End (/reset, exit):
  → provider.on_session_end(messages)              ← 会话结晶
  → provider.shutdown()
```

## Manager Constraints

- **Only ONE external provider** at a time (enforced in MemoryManager)
- Provider tools only exposed when `memory` toolset is enabled for the platform
- `inject_memory_provider_tools()` appends provider tool schemas to agent tools

## Config

```yaml
# ~/.hermes/config.yaml
memory:
  provider: "<name>"     # Activates the provider
  memory_enabled: true
  user_profile_enabled: true
```

## Key Design Rules

1. **fail-open**: All hooks must fail silently. Broken provider = empty prefetch, no sync.
2. **no network in is_available()**: Called at agent init; must complete instantly.
3. **prefetch must be fast**: Called synchronously before EVERY LLM call. Keep < 3s.
4. **cron/flush skip**: Provider must detect `agent_context='cron'` and skip writes.
5. **single-provider constraint**: Only one external provider active at a time.
6. **credential isolation**: Non-default profiles need separate credential files.
