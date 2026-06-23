---
name: hermes-memory-provider
description: "Develop, integrate, and maintain custom Hermes external memory providers — MemoryProvider ABC, plugin structure, gbrain/rainevo backend patterns, prefetch/sync_turn/on_session_end lifecycle"
version: 1.0.0
author: Hermes Agent (大象)
triggers:
  - "external memory provider"
  - "自定义 memory provider"
  - "hermes 记忆系统"
  - "memory provider 开发"
  - "Rainevo Memory Provider"
  - "prefetch 正向 RAG"
  - "sync_turn 反向记录"
  - "on_session_end"
  - "Hermes memory plugin"
  - "hermes 插件 记忆"
  - "记忆系统 扩展"
tools:
  - terminal
  - file
  - search
  - skills
mutating: true
writes_pages: false
writes_to: []
brain_first: false
---

# Hermes Memory Provider Development

> Develop, integrate, and maintain custom Hermes external memory providers.
> Covers the MemoryProvider ABC, plugin structure, deployment patterns,
> and the gbrain/rainevo backend integration proven in production.

## Architecture

### MemoryProvider ABC

Hermes provides a `MemoryProvider` abstract base class in `agent/memory_provider.py`.
External providers run **alongside** built-in memory (never replacing it).

**Only ONE external provider can be active at a time**, selected via
`memory.provider` in config.yaml. Second registration is rejected.

### Lifecycle (called by MemoryManager, wired in run_agent.py)

```
initialize()            → session start: connect, create resources, warm up
system_prompt_block()   → static text for system prompt
prefetch(query)         → BEFORE each turn: recall relevant context (正向 RAG)
sync_turn(user, asst)   → AFTER each turn: persist completed turn (反向记录)
on_session_end(msgs)    → session boundaries: extract summaries, crystallize
get_tool_schemas()      → extra tools exposed to the model
handle_tool_call()      → dispatch a custom tool call
shutdown()              → clean exit: flush queues, close connections
```

### Optional hooks (override to opt in)

| Hook | When | Use case |
|------|------|----------|
| `on_turn_start(turn, msg)` | Each turn start | Turn counting, scope management |
| `on_session_end(messages)` | Session boundaries | Fact extraction, summarization |
| `on_session_switch(new_id)` | Session ID rotation | /resume, /branch, /reset |
| `on_pre_compress(messages)` | Before context compression | Save insights from about-to-be-discarded messages |
| `on_memory_write(action, target, content)` | Built-in memory write | Mirror built-in writes to backend |
| `on_delegation(task, result)` | Subagent completion | Parent-side observation of delegated work |

### Plugin structure

Memory provider plugins live under `plugins/memory/<name>/`:

```
plugins/memory/<name>/
├── __init__.py      # Required: class extending MemoryProvider + register(ctx)
├── plugin.yaml      # Optional: metadata (description, version, author)
└── cli.py           # Optional: CLI subcommands (register_cli fn)
```

**Discovery** (in `plugins/memory/__init__.py`):
1. **Bundled** providers: `plugins/memory/<name>/` (shipped with hermes-agent)
2. **User-installed**: `$HERMES_HOME/plugins/<name>/` (user plugins dir)

Bundled takes precedence on name collision.

### Module discovery

The `__init__.py` must have either:
- A `register(ctx)` function (plugin-style) that calls `ctx.register_memory_provider(provider)`
- A top-level class extending `MemoryProvider` (auto-instantiated fallback)

### Config integration

```yaml
# In config.yaml
memory:
  provider: rainevo           # Name matching plugins/memory/<name>/ directory

# Config schema for 'hermes memory setup'
# Override get_config_schema() to define setup wizard fields:
#   [{"key": "api_key", "description": "...", "secret": True, "env_var": "..."}]
```

## Implementing a Custom Provider

### Required methods

```python
from agent.memory_provider import MemoryProvider

class MyMemoryProvider(MemoryProvider):
    @property
    def name(self) -> str:
        return "my-provider"

    def is_available(self) -> bool:
        """Quick check — no network calls. Read config, check binaries."""
        return shutil.which("gbrain") is not None

    def initialize(self, session_id: str, **kwargs) -> None:
        """Called once per session. kwargs include:
        - hermes_home (str): Active HERMES_HOME dir path
        - platform (str): "cli", "telegram", "discord", "cron"
        - agent_context (str): "primary", "subagent", "cron", "flush"
        - user_id (str): Platform user identifier
        """
        pass

    def get_tool_schemas(self):
        """Return OpenAI-format tool schemas or empty list."""
        return []

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """正向 RAG: retrieve relevant context before each turn.
        Return formatted text string or "" if nothing found.
        Must be fast — called synchronously before each LLM call.
        """
        return ""

    def sync_turn(self, user_content, assistant_content, *,
                  session_id="", messages=None) -> None:
        """反向记录: persist completed turn after each response.
        Should be non-blocking — queue for background processing."""
        pass

    def shutdown(self) -> None:
        """Clean shutdown."""
        pass
```

### The `is_available()` pattern

Must be lightweight — no network calls. Common patterns:

```python
def is_available(self) -> bool:
    # Check CLI binary exists
    import shutil
    return shutil.which("gbrain") is not None
    # OR check env var
    # return bool(os.getenv("MY_PROVIDER_API_KEY"))
    # OR check config file
    # return Path.home().joinpath(".my-provider/config.json").exists()
```

### Prefetch pattern (正向 RAG)

```python
def prefetch(self, query: str, *, session_id: str = "") -> str:
    try:
        import subprocess, json
        r = subprocess.run(
            ["gbrain", "query", "--query", query, "--limit", "5", "--json"],
            capture_output=True, text=True, timeout=10
        )
        if r.returncode != 0:
            return ""
        results = json.loads(r.stdout)
        # Format as context block: title + score + snippet
        lines = ["[Knowledge Base Recall]", f"Query: {query}", ""]
        for item in results:
            score = item.get("score", 0)
            title = item.get("title", item.get("slug", ""))
            snippet = item.get("snippet", "")[:200]
            lines.append(f"[{score:.2f}] {title}")
            if snippet:
                lines.append(f"  {snippet}")
        return "\n".join(lines)
    except Exception:
        return ""  # fail-open: don't block conversation
```

### Sync turn pattern (反向记录)

```python
def sync_turn(self, user_content, assistant_content, *,
              session_id="", messages=None) -> None:
    """Write important turns to knowledge base."""
    # Filter: only record substantive turns
    if not self._is_valuable_turn(user_content, assistant_content):
        return
    slug = f"hermes-session/{datetime.now().strftime('%Y-%m-%d')}/{self._session_key[:8]}"
    content = self._format_turn(slug, user_content, assistant_content)
    subprocess.run(
        ["gbrain", "capture", "--slug", slug, "--type", "hermes-session"],
        input=content, capture_output=True, text=True, timeout=10
    )
```

### Key: fail-open

Every hook must fail silently. A failing provider must never block the
conversation. Wrap all external calls in try/except with `return ""` or `pass`.

## gbrain / Rainevo as Backend — Proven Pattern

### Write capability (verified in production)

| Property | Verified behavior |
|----------|------------------|
| Write semantics | **Overwrite** (last-write-wins). No append, no version history |
| Embedding timing | **Inline synchronous** — put/capture completes chunk+embed in one call |
| Deduplication | Same content → `skipped, chunks: 0` (content-hash) |
| End-to-end latency | ~1.5s (write + embed + retrieval-ready) |
| Write-through | DB + disk .md file simultaneously |
| Retrieval | `gbrain query` hybrid search, ~1.0s |
| Recovery | Soft-delete (72h window) + `gbrain embed --stale` for stale chunks |

### Important caveats (from verification)

1. **No append/version history** — sync_turn requiring accumulation must read→merge→put
2. **capture status unreliable** — `--slug` mode may return `skipped` despite actual write. Verify with `gbrain get`
3. **Write-through cleanup** — DB soft-delete + disk .md must both be cleaned, or sync may resurrect pages from disk
4. **Use put/capture directly** — `gbrain sync` is for git→brain batch, not single-page low-latency writes
5. **148 pre-existing stale chunks** — can heal with `gbrain embed --stale`

See `references/rainevo-write-capability.md` for full verification report.

## Recurring Tasks

### How to set `memory.provider`

```yaml
# In ~/.hermes/config.yaml
memory:
  provider: rainevo
  memory_enabled: true
  user_profile_enabled: true
```

### Setting up a new provider

1. Create `$HERMES_HOME/plugins/<name>/__init__.py` with MemoryProvider subclass
2. Set `memory.provider: <name>` in config.yaml
3. Run `hermes memory setup` (if provider has `get_config_schema`)
4. Run `hermes memory status` to verify activation
5. Start a new session (`/reset` or restart CLI) to load the provider

### Troubleshooting

| Symptom | Likely cause |
|---------|-------------|
| Provider not loaded | `memory.provider` name mismatch with directory name |
| `is_available()` returns False | Binary/env/config missing at session start |
| prefetch returns empty | gbrain CLI unavailable or query returns no results |
| sync_turn not writing | cron/flush context (provider may skip writes via `agent_context`) |
| Memory tool not visible | `memory` toolset disabled for this platform |
| Cross-profile write blocked | Provider running under wrong profile; files belong to another profile |

## Pitfalls

- **Only ONE external provider at a time.** MemoryManager rejects a second registration. No plugin-style composition.
- **prefetch is synchronous.** Must return < 3s. Use `queue_prefetch` for async background work in the next turn.
- **cron/flush context is skipped.** Provider's `initialize()` receives `agent_context="cron"` or `"flush"`. Typical implementations skip writes to avoid corrupting user memory with system prompts.
- **OAuth credential isolation.** Non-default profiles don't share `~/.hermes/auth/` — manually copy credential files if the provider uses OAuth.
- **Plugin dir vs SDK path.** User plugins go in `$HERMES_HOME/plugins/<name>/`, NOT under `plugins/memory/<name>/` (which is for bundled providers).
- **`__init__.py` must contain the class** or a `register()` function that calls `ctx.register_memory_provider()`. Just having a `MemoryProvider` file somewhere won't work.
