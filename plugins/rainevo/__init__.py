"""Rainevo memory provider — GBrain-backed forward RAG + auto capture.

Implements the MemoryProvider ABC to give the agent persistent recall and
automatic knowledge capture through the local gbrain CLI.

Capabilities:
  - Forward RAG  : prefetch() queries the knowledge base before each turn
  - Backward rec  : sync_turn() captures valuable turns (read→merge→write)
  - Crystallize   : on_session_end() writes a session summary

All gbrain interactions use subprocess (no extra pip packages).  Every call
is fail-open: a missing/unreachable gbrain never blocks the conversation.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from agent.memory_provider import MemoryProvider
from tools.registry import tool_error

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

_GBRAIN_TIMEOUT = 10            # subprocess timeout (seconds)
_MAX_CONTEXT_CHARS = 2000       # prefetch context budget
_DEFAULT_QUERY_LIMIT = 5        # number of results to retrieve
_SYNC_MIN_ASSISTANT_LEN = 50    # skip turns with very short assistant output
_SYNC_MAX_CONTENT_LEN = 20_000  # cap per-turn capture (chars)
_MAX_SESSION_SUMMARY_TURNS = 40 # cap turns included in crystallization

# Messages not worth capturing (trivial acknowledgements).
_TRIVIAL_RE = re.compile(
    r"^(ok|okay|thanks|thank you|got it|sure|yes|no|yep|nope|k|ty|thx|np"
    r"|好的|谢谢|嗯|收到|明白|了解|可以)\.?$",
    re.IGNORECASE,
)

# gbrain query output line: [score] slug -- content_snippet
_QUERY_LINE_RE = re.compile(r"^\[([\d.]+)\]\s+(\S+)\s+--\s+(.*)$")

# Context tags injected into the conversation — stripped before re-capture.
_CONTEXT_TAG_RE = re.compile(
    r"<rainevo-context>[\s\S]*?</rainevo-context>\s*", re.DOTALL
)


# ---------------------------------------------------------------------------
# GBrain CLI wrappers (all fail-open)
# ---------------------------------------------------------------------------

def _run_gbrain(
    args: List[str],
    *,
    input_text: Optional[str] = None,
    timeout: int = _GBRAIN_TIMEOUT,
) -> tuple:
    """Run *gbrain* with *args*; return (returncode, stdout, stderr).

    Never raises — returns a sentinel (-1, "", msg) on any failure so callers
    can treat all errors uniformly.
    """
    try:
        r = subprocess.run(
            ["gbrain"] + args,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return -1, "", "gbrain not found"
    except subprocess.TimeoutExpired:
        return -2, "", "timeout"
    except Exception as exc:  # pragma: no cover — defensive
        return -3, "", str(exc)


def _gbrain_query(query: str, *, limit: int = _DEFAULT_QUERY_LIMIT) -> List[Dict]:
    """Semantic search via *gbrain query*; return parsed result list."""
    if not query or not query.strip():
        return []
    code, stdout, _ = _run_gbrain(
        ["query", query, "--limit", str(limit), "--detail", "low"]
    )
    if code != 0:
        return []
    results: List[Dict[str, Any]] = []
    for line in stdout.strip().splitlines():
        m = _QUERY_LINE_RE.match(line)
        if m:
            results.append(
                {
                    "score": float(m.group(1)),
                    "slug": m.group(2),
                    "content": m.group(3),
                }
            )
    return results


def _gbrain_get(slug: str) -> Optional[str]:
    """Read a page by slug; return body (frontmatter stripped) or None."""
    code, stdout, _ = _run_gbrain(["get", slug])
    if code != 0:
        return None
    return _strip_frontmatter(stdout)


def _gbrain_capture(
    slug: str,
    content: str,
    *,
    page_type: str = "hermes-session",
) -> bool:
    """Write or update a page via *gbrain capture --stdin*."""
    code, stdout, _ = _run_gbrain(
        ["capture", "--stdin", "--slug", slug, "--type", page_type, "--json"],
        input_text=content,
    )
    if code != 0:
        return False
    try:
        result = json.loads(stdout)
        return bool(result.get("written", False))
    except Exception:
        return code == 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _strip_frontmatter(text: str) -> str:
    """Remove a leading YAML frontmatter block (``---\\n...\\n---``)."""
    if not text:
        return ""
    text = text.strip()
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[end + 4:].strip()
    return text


def _format_prefetch_context(results: List[Dict]) -> str:
    """Turn parsed query results into a compact context string."""
    if not results:
        return ""
    lines: List[str] = []
    total = 0
    for r in results:
        slug = r.get("slug", "")
        snippet = (r.get("content", "") or "")[:200]
        line = f"- [{slug}] {snippet}".rstrip()
        if total + len(line) > _MAX_CONTEXT_CHARS:
            break
        lines.append(line)
        total += len(line)
    if not lines:
        return ""
    intro = (
        "Background context from the rainevo knowledge base. "
        "Use silently when relevant; do not force it into the conversation."
    )
    body = "\n".join(lines)
    return f"<rainevo-context>\n{intro}\n\n{body}\n</rainevo-context>"


def _is_trivial(text: str) -> bool:
    """Return True for messages not worth capturing."""
    text = (text or "").strip()
    if len(text) < 10:
        return True
    return bool(_TRIVIAL_RE.match(text))


def _clean_for_capture(text: str) -> str:
    """Strip injected context tags from content before writing."""
    return _CONTEXT_TAG_RE.sub("", text or "").strip()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _short_sid(session_id: str) -> str:
    """Return a short, filesystem-safe session id for slug construction."""
    sid = (session_id or "").replace("/", "-").replace(" ", "-")
    return sid[:12] if sid else "default"


def _format_turn_entry(
    turn_num: int, user_content: str, assistant_content: str
) -> str:
    """Format a single turn as markdown for the session page."""
    user_content = _clean_for_capture(user_content)[:_SYNC_MAX_CONTENT_LEN]
    assistant_content = _clean_for_capture(assistant_content)[:_SYNC_MAX_CONTENT_LEN]
    ts = datetime.now().strftime("%H:%M:%S")
    return (
        f"## Turn {turn_num} ({ts})\n\n"
        f"**User:**\n\n{user_content}\n\n"
        f"**Assistant:**\n\n{assistant_content}\n"
    )


def _extract_session_summary(messages: List[Dict[str, Any]]) -> str:
    """Build a heuristic session summary from the full message list (no LLM).

    Extracts user messages (decisions/questions) and the first ~400 chars of
    each assistant response, capped at _MAX_SESSION_SUMMARY_TURNS turns.
    """
    if not messages:
        return "# Session crystallization\n\n(empty session)"

    user_msgs: List[str] = []
    asst_summaries: List[str] = []
    turn = 0

    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if isinstance(content, list):
            # OpenAI multi-part content — join text parts
            content = " ".join(
                p.get("text", "") for p in content if isinstance(p, dict)
            )
        content = _clean_for_capture(str(content))

        if role == "user" and content and not _is_trivial(content):
            turn += 1
            if turn > _MAX_SESSION_SUMMARY_TURNS:
                break
            user_msgs.append(f"- {content[:300]}")
        elif role == "assistant" and content and len(content) > 30:
            asst_summaries.append(f"  > {content[:400]}")

    parts = [
        f"# Session Crystallization {_today_str()}\n",
        f"_Turns captured: {turn}_\n",
    ]
    if user_msgs:
        parts.append("## Key User Messages\n\n" + "\n".join(user_msgs))
    if asst_summaries:
        parts.append(
            "## Assistant Conclusions\n\n" + "\n".join(asst_summaries)
        )
    if not user_msgs and not asst_summaries:
        parts.append("(no substantive content)")
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Tool schemas (exposed to the model)
# ---------------------------------------------------------------------------

RAINEVO_QUERY_SCHEMA = {
    "name": "rainevo_query",
    "description": (
        "Search the rainevo knowledge base (GBrain) by semantic similarity. "
        "Returns relevant pages ranked by relevance."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to search for.",
            },
            "limit": {
                "type": "integer",
                "description": "Max results (default 5, max 20).",
            },
        },
        "required": ["query"],
    },
}

RAINEVO_SAVE_SCHEMA = {
    "name": "rainevo_save",
    "description": (
        "Store important information into the rainevo knowledge base for "
        "future recall. Use for durable facts, decisions, or conclusions."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The content to store (markdown).",
            },
            "slug": {
                "type": "string",
                "description": (
                    "Optional page slug. Auto-generated if omitted."
                ),
            },
        },
        "required": ["content"],
    },
}


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

class RainevoMemoryProvider(MemoryProvider):
    """GBrain-backed memory provider with forward RAG and auto capture."""

    def __init__(self):
        self._session_id: str = ""
        self._hermes_home: str = ""
        self._write_enabled: bool = True

        # Prefetch (background RAG)
        self._prefetch_result: str = ""
        self._prefetch_lock = threading.Lock()
        self._prefetch_thread: Optional[threading.Thread] = None

        # Sync (background capture)
        self._sync_thread: Optional[threading.Thread] = None
        self._sync_lock = threading.Lock()
        self._turn_count: int = 0
        self._session_slug: str = ""

    # -- ABC required --------------------------------------------------------

    @property
    def name(self) -> str:
        return "rainevo"

    def is_available(self) -> bool:
        """Return True when the gbrain CLI is on PATH (no network calls)."""
        return shutil.which("gbrain") is not None

    def initialize(self, session_id: str, **kwargs) -> None:
        self._session_id = session_id
        self._hermes_home = kwargs.get("hermes_home", "")

        # Skip writes for non-primary contexts (cron, flush, subagent).
        agent_context = kwargs.get("agent_context", "primary")
        self._write_enabled = agent_context == "primary"

        # Build a stable per-session slug: hermes-session/<date>/<sid>
        self._session_slug = (
            f"hermes-session/{_today_str()}/{_short_sid(session_id)}"
        )
        self._turn_count = 0
        logger.debug(
            "Rainevo initialized: session=%s slug=%s write=%s",
            session_id, self._session_slug, self._write_enabled,
        )

    # -- System prompt -------------------------------------------------------

    def system_prompt_block(self) -> str:
        return (
            "# Rainevo Memory\n"
            "Active — GBrain knowledge base connected.\n"
            "Use rainevo_query to search the knowledge base.\n"
            "Use rainevo_save to store important facts or decisions."
        )

    # -- Forward RAG ---------------------------------------------------------

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Return cached background-RAG result (set by queue_prefetch)."""
        if self._prefetch_thread and self._prefetch_thread.is_alive():
            self._prefetch_thread.join(timeout=3.0)
        with self._prefetch_lock:
            result = self._prefetch_result
            self._prefetch_result = ""
        return result

    def queue_prefetch(self, query: str, *, session_id: str = "") -> None:
        """Background-query the knowledge base for the next turn."""
        if not query or not query.strip():
            return

        def _run():
            try:
                results = _gbrain_query(query)
                ctx = _format_prefetch_context(results)
                with self._prefetch_lock:
                    self._prefetch_result = ctx
            except Exception as exc:
                logger.debug("Rainevo prefetch failed: %s", exc)

        self._prefetch_thread = threading.Thread(
            target=_run, daemon=True, name="rainevo-prefetch"
        )
        self._prefetch_thread.start()

    # -- Backward capture ----------------------------------------------------

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Persist a valuable turn via read→merge→write (non-blocking)."""
        if not self._write_enabled:
            return

        # Throttle: skip trivial turns or very short assistant output.
        user_content = user_content or ""
        assistant_content = assistant_content or ""
        if _is_trivial(user_content) and len(assistant_content) < _SYNC_MIN_ASSISTANT_LEN:
            return

        # Thread-safe turn counter.
        with self._sync_lock:
            self._turn_count += 1
            turn_num = self._turn_count

        slug = self._session_slug
        user_c = _clean_for_capture(user_content)[:_SYNC_MAX_CONTENT_LEN]
        asst_c = _clean_for_capture(assistant_content)[:_SYNC_MAX_CONTENT_LEN]
        turn_entry = _format_turn_entry(turn_num, user_c, asst_c)

        def _sync():
            try:
                # Read existing session page (fail-open → empty body).
                existing = _gbrain_get(slug)
                body = existing if existing else ""
                # Merge and write back (capture overwrites = last-write-wins).
                merged = (body + "\n\n" + turn_entry) if body else turn_entry
                _gbrain_capture(slug, merged)
            except Exception as exc:
                logger.warning("Rainevo sync_turn failed: %s", exc)

        # Serialize syncs to preserve turn ordering.
        if self._sync_thread and self._sync_thread.is_alive():
            self._sync_thread.join(timeout=5.0)
        self._sync_thread = threading.Thread(
            target=_sync, daemon=True, name="rainevo-sync"
        )
        self._sync_thread.start()

    # -- Session crystallization --------------------------------------------

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """Write a session crystallization summary to the knowledge base."""
        if not self._write_enabled:
            return

        # Flush any pending sync first.
        if self._sync_thread and self._sync_thread.is_alive():
            self._sync_thread.join(timeout=5.0)

        try:
            summary = _extract_session_summary(messages)
            slug = (
                f"hermes-session/{_today_str()}/"
                f"crystallization-{_short_sid(self._session_id)}"
            )
            _gbrain_capture(slug, summary)
            logger.debug("Rainevo crystallized session to %s", slug)
        except Exception as exc:
            logger.warning("Rainevo on_session_end failed: %s", exc)

    # -- Tools exposed to the model -----------------------------------------

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        return [RAINEVO_QUERY_SCHEMA, RAINEVO_SAVE_SCHEMA]

    def handle_tool_call(
        self, tool_name: str, args: Dict[str, Any], **kwargs
    ) -> str:
        if tool_name == "rainevo_query":
            query = args.get("query", "")
            if not query:
                return tool_error("Missing required parameter: query")
            limit = min(int(args.get("limit", _DEFAULT_QUERY_LIMIT)), 20)
            try:
                results = _gbrain_query(query, limit=limit)
                if not results:
                    return json.dumps({"result": "No relevant pages found."})
                items = [
                    {
                        "slug": r["slug"],
                        "score": round(r["score"], 4),
                        "content": r["content"][:500],
                    }
                    for r in results
                ]
                return json.dumps({"results": items, "count": len(items)})
            except Exception as exc:
                return tool_error(f"Search failed: {exc}")

        elif tool_name == "rainevo_save":
            content = args.get("content", "")
            if not content:
                return tool_error("Missing required parameter: content")
            slug = args.get("slug") or (
                f"hermes-session/{_today_str()}/manual-save"
            )
            try:
                ok = _gbrain_capture(slug, content)
                if ok:
                    return json.dumps(
                        {"result": "Saved.", "slug": slug}
                    )
                return tool_error("Capture failed (gbrain returned not-written).")
            except Exception as exc:
                return tool_error(f"Save failed: {exc}")

        return tool_error(f"Unknown tool: {tool_name}")

    # -- Config --------------------------------------------------------------

    def get_config_schema(self) -> List[Dict[str, Any]]:
        """Rainevo works out-of-the-box with gbrain CLI; no required config."""
        return []

    # -- Lifecycle -----------------------------------------------------------

    def shutdown(self) -> None:
        for t in (self._prefetch_thread, self._sync_thread):
            if t and t.is_alive():
                t.join(timeout=5.0)


# ---------------------------------------------------------------------------
# Plugin registration
# ---------------------------------------------------------------------------

def register(ctx) -> None:
    """Register the Rainevo memory provider plugin."""
    ctx.register_memory_provider(RainevoMemoryProvider())
