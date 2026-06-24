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
import time
from datetime import datetime
from pathlib import Path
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
_SESSION_PAGE_MAX_CHARS = 50_000  # #3: cap per session page
_CAPTURE_CONDENSE_THRESHOLD = 500  # #3: content above this gets condensed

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
    """Turn parsed query results into a compact context string.

    Prioritizes recent (last 24h) session pages when budget allows.
    Session pages live under ai/raw/hermes-session/<date>/<turn>.
    """
    if not results:
        return ""
    # #5: Sort — recent session pages first, then by score descending.
    # Match the session slug prefix used by the writer (see _session_slug).
    _SESSION_PREFIX = "ai/raw/hermes-session/"
    now = datetime.now()
    session_results = [r for r in results
                       if r.get("slug", "").startswith(_SESSION_PREFIX)]
    other_results = [r for r in results
                     if not r.get("slug", "").startswith(_SESSION_PREFIX)]

    def _recency_sort_key(r: Dict) -> float:
        slug = r.get("slug", "")
        try:
            # Date is the segment right after the session prefix; locate it by
            # scanning segments for a YYYY-MM-DD token (robust to prefix depth).
            parts = slug.split("/")
            date_str = next(
                (p for p in parts if len(p) == 10 and p[4] == "-" and p[7] == "-"),
                None,
            )
            if date_str:
                d = datetime.strptime(date_str, "%Y-%m-%d")
                return abs((now - d).total_seconds())
        except (ValueError, IndexError):
            pass
        return 0.0

    session_results.sort(key=_recency_sort_key)
    other_results.sort(key=lambda r: -r.get("score", 0))
    sorted_results = session_results + other_results

    lines: List[str] = []
    total = 0
    for r in sorted_results:
        slug = r.get("slug", "")
        snippet = (r.get("content", "") or "")[:200]
        line = f"- [{slug}] {snippet}".rstrip()
        if total + len(line) > _MAX_CONTEXT_CHARS:
            break
        lines.append(line)
        total += len(line)
    if not lines:
        return ""
    # #7: Include source tag for visibility.
    intro = (
        "📚 知识库命中 — Background context from the rainevo knowledge base. "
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


# #6: Medium-value assistant max length
_SYNC_MEDIUM_ASST_LEN = 1000


def _is_high_value_turn(user_content: str) -> bool:
    """Classify turn by content importance.

    High-value (full capture):
      - user message >200 chars
      - contains decision/analysis/business-critical keywords
      - contains digits (suggesting numbers/data)
    Medium-value (assistant capped at 1000 chars): everything else.
    Low-value turns are already filtered by _is_trivial() in sync_turn.
    """
    text = (user_content or "").strip()
    if len(text) > 200:
        return True
    # Keywords suggesting decisions, analysis, proposals
    keywords = ["建议", "决定", "方案", "决策", "分析", "结论", "总结",
                "recommend", "decide", "decision", "proposal", "summary",
                "analyze", "conclusion", "plan"]
    for kw in keywords:
        if kw in text:
            return True
    # Contains digits -> likely contains numbers/data
    if re.search(r"\d{2,}", text):
        return True
    return False


def _clean_for_capture(text: str) -> str:
    """Strip injected context tags from content before writing."""
    return _CONTEXT_TAG_RE.sub("", text or "").strip()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _short_sid(session_id: str) -> str:
    """Return a short, filesystem-safe session id for slug construction."""
    sid = (session_id or "").replace("/", "-").replace(" ", "-")
    return sid[:12] if sid else "default"


# ---------------------------------------------------------------------------
# Macraw direct-write helpers (bypass gbrain write-through)
#
# Session captures are raw material. Writing them via ``gbrain capture`` makes
# the engine's write-through land the file in the brain repo root (macwiki),
# polluting the compiled-only vault. Instead, write session pages directly to
# macraw/ai/raw/hermes-session/<date>/ as raw material for the standard
# wiki_compile → macwiki → gbrain sync pipeline. Mirrors the conclusion fix
# in fusion_write.py::_write_conclusion_to_macraw (commit 6244014d).
# ---------------------------------------------------------------------------

_SESSION_FRONTMATTER = """\
---
title: {title}
domain: ai
date: {date}
sources: [hermes-session]
type: hermes-session
---

"""


def _macraw_session_root(hermes_home: str) -> Path:
    """Return the macraw hermes-session root, computing it from hermes_home.

    Falls back to discovery relative to this file when hermes_home is unset.
    """
    if hermes_home:
        base = Path(hermes_home).expanduser()
    else:
        base = Path(__file__).resolve().parents[1]  # .../.hermes
    return base / "skills" / "rainevo" / "memory" / "macraw" / "ai" / "raw" / "hermes-session"


def _session_slug_to_macraw_path(slug: str, hermes_home: str) -> Path:
    """Map a relative session slug to an absolute macraw .md path.

    ``slug`` looks like ``ai/raw/hermes-session/<date>/<sid>``. The leading
    ``ai/raw/hermes-session/`` maps onto the macraw session root; the remainder
    becomes ``<date>/<name>.md``.
    """
    prefix = "ai/raw/hermes-session/"
    rest = slug[len(prefix):] if slug.startswith(prefix) else slug
    # rest = "<date>/<name>" or "<date>/<name>"; normalize to a .md file.
    path = _macraw_session_root(hermes_home) / (rest + ".md" if not rest.endswith(".md") else rest)
    return path


def _write_session_file(path: Path, body: str, *, title: str, date_str: str = "") -> None:
    """Write (or overwrite) a session page directly under macraw.

    ``body`` is written verbatim under a YAML frontmatter block. The parent
    directory is created on demand. Uses standard-library file IO only — no
    gbrain subprocess, so no write-through pollution of macwiki.
    """
    date_str = date_str or _today_str()
    path.parent.mkdir(parents=True, exist_ok=True)
    frontmatter = _SESSION_FRONTMATTER.format(
        title=json.dumps(str(title), ensure_ascii=False),
        date=json.dumps(str(date_str), ensure_ascii=False),
    )
    path.write_text(frontmatter + body.rstrip() + "\n", encoding="utf-8")


def _read_session_file(path: Path) -> str:
    """Read an existing session page from macraw; return body without frontmatter.

    Returns "" if the file is absent (fail-open, matching the old _gbrain_get
    semantics so read-merge-write loops start from empty on first turn).
    """
    if not path.exists():
        return ""
    return _strip_frontmatter(path.read_text(encoding="utf-8"))


def _session_file_title(slug: str) -> str:
    """Derive a human-readable page title from a session slug.

    ``ai/raw/hermes-session/<date>/<sid>``      → ``<sid> session``
    ``ai/raw/hermes-session/<date>/crystallization-<sid>`` → ``crystallization <sid>``
    Falls back to the trailing slug segment.
    """
    name = slug.rsplit("/", 1)[-1]
    if name.startswith("crystallization-"):
        return f"crystallization {name[len('crystallization-'):]}"
    if name == "manual-save":
        return "manual save"
    return f"{name} session"


def _condense_for_capture(text: str) -> str:
    """Condense long content to key points (#3 capture granularity).

    Preserves lines containing numbers, decision keywords, or substantial
    content; drops repetitive low-signal filler.
    """
    if len(text) <= _CAPTURE_CONDENSE_THRESHOLD:
        return text
    lines = text.strip().split("\n")
    key_lines: List[str] = []
    _condense_kws = [
        "结论", "决定", "方案", "决策", "分析", "总结", "结果",
        "conclusion", "decision", "result", "summary", "plan",
    ]
    for line in lines:
        s = line.strip()
        if not s:
            continue
        # Keep lines with digits, keywords, or the first few lines.
        if (re.search(r"\d", s)
                or any(kw in s.lower() for kw in _condense_kws)
                or len(key_lines) < 3):
            key_lines.append(s[:200])
        if len(key_lines) >= 10:
            break
    if not key_lines:
        return text[:_CAPTURE_CONDENSE_THRESHOLD]
    return "Key points:\n" + "\n".join(key_lines)


def _merge_session_page(existing: str, new_entry: str) -> str:
    """Merge new entry into existing session page, enforcing page cap (#3).

    When the combined page exceeds _SESSION_PAGE_MAX_CHARS, trims oldest
    content from the front to stay within budget.
    """
    combined = (existing + "\n\n" + new_entry) if existing else new_entry
    if len(combined) <= _SESSION_PAGE_MAX_CHARS:
        return combined
    # Keep the tail (most recent turns); trim oldest from the front.
    keep = combined[-_SESSION_PAGE_MAX_CHARS:]
    # Try to start from a heading boundary for clean markdown.
    boundary = keep.find("\n## ")
    if boundary != -1:
        keep = keep[boundary + 1:]
    return keep.strip()


def _format_turn_entry(
    turn_num: int, user_content: str, assistant_content: str
) -> str:
    """Format a single turn as markdown for the session page.

    Long content is condensed to key points (#3 capture granularity).
    """
    user_content = _condense_for_capture(
        _clean_for_capture(user_content)[:_SYNC_MAX_CONTENT_LEN]
    )
    assistant_content = _condense_for_capture(
        _clean_for_capture(assistant_content)[:_SYNC_MAX_CONTENT_LEN]
    )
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
        "Returns relevant pages ranked by relevance. "
        "Set expand=true to retrieve full page content."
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
            "expand": {
                "type": "boolean",
                "description": (
                    "When true, also return the full page content "
                    "(first 2000 chars) via a separate gbrain get call."
                ),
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
        self._prefetch_skip_counter: int = 0   # #4: empty-result backoff
        self._prefetch_empty_count: int = 0    # #4: empty-result count
        self._prefetch_query_cache: Dict[str, float] = {}  # #4: dedup cache

        # Sync (background capture)
        self._sync_queue: List[tuple] = []        # #1: pending queue
        self._sync_queue_lock = threading.Lock()  # #1: queue lock
        self._sync_worker: Optional[threading.Thread] = None  # #1: single worker
        self._sync_worker_stop = threading.Event()  # #1: graceful shutdown
        self._sync_fail_count: int = 0           # #3: consecutive failure counter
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

        # Build a stable per-session slug: ai/raw/hermes-session/<date>/<sid>
        # Lives under MacClaw/ai/raw/hermes-session/ so session captures flow
        # through the standard wiki compile pipeline (compiled into ai/compiled/).
        self._session_slug = (
            f"ai/raw/hermes-session/{_today_str()}/{_short_sid(session_id)}"
        )
        self._turn_count = 0
        # #1: Reset sync worker state on re-initialize.
        self._sync_fail_count = 0
        self._sync_queue.clear()
        self._sync_worker_stop.clear()
        # #4: Reset prefetch rate-limiting state.
        self._prefetch_empty_count = 0
        self._prefetch_skip_counter = 0
        self._prefetch_query_cache.clear()
        if not self._sync_worker or not self._sync_worker.is_alive():
            self._sync_worker = threading.Thread(
                target=self._sync_worker_loop,
                daemon=True,
                name="rainevo-sync-worker",
            )
            self._sync_worker.start()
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

        # #4b: Skip trivial queries.
        if _is_trivial(query):
            return

        # #4a: Dedup — skip same query within 5-minute window.
        now = time.time()
        cached_ts = self._prefetch_query_cache.get(query)
        if cached_ts and (now - cached_ts) < 300:
            return
        self._prefetch_query_cache[query] = now
        # Evict stale entries (keep cache bounded).
        stale_keys = [k for k, v in self._prefetch_query_cache.items()
                      if (now - v) > 300]
        for k in stale_keys:
            del self._prefetch_query_cache[k]

        # #4c: Empty-result backoff — skip if in cooldown.
        if self._prefetch_skip_counter > 0:
            self._prefetch_skip_counter -= 1
            return
        if self._prefetch_empty_count >= 2:
            self._prefetch_empty_count = 0
            self._prefetch_skip_counter = 5
            return

        def _run():
            try:
                results = _gbrain_query(query)
                # #4c: Track empty results for backoff.
                if not results:
                    self._prefetch_empty_count += 1
                else:
                    self._prefetch_empty_count = 0
                ctx = _format_prefetch_context(results)
                # #8: Prefetch visibility log.
                logger.info(
                    "Rainevo prefetch: %d results, %d chars ctx",
                    len(results), len(ctx),
                )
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
        """Persist a valuable turn via read→merge→write (non-blocking).

        Uses a single worker thread + queue to guarantee turn ordering.
        """
        if not self._write_enabled:
            return

        # Throttle: skip trivial turns or very short assistant output.
        user_content = user_content or ""
        assistant_content = assistant_content or ""
        if _is_trivial(user_content) and len(assistant_content) < _SYNC_MIN_ASSISTANT_LEN:
            return

        # #6: Capture granularity — classify turn value.
        is_high_value = _is_high_value_turn(user_content)

        # Thread-safe turn counter.
        with self._sync_lock:
            self._turn_count += 1
            turn_num = self._turn_count

        user_c = _clean_for_capture(user_content)[:_SYNC_MAX_CONTENT_LEN]
        asst_c = _clean_for_capture(assistant_content)[:_SYNC_MAX_CONTENT_LEN]

        # #6: Truncate assistant content based on value tier.
        if not is_high_value:
            # Medium-value: assistant summary capped at 1000 chars.
            asst_c = asst_c[:_SYNC_MEDIUM_ASST_LEN]

        turn_entry = _format_turn_entry(turn_num, user_c, asst_c)

        # #1: Enqueue for serial processing by single worker.
        with self._sync_queue_lock:
            self._sync_queue.append((self._session_slug, turn_entry))

        # Ensure worker is running.
        if not self._sync_worker or not self._sync_worker.is_alive():
            self._sync_worker = threading.Thread(
                target=self._sync_worker_loop,
                daemon=True,
                name="rainevo-sync-worker",
            )
            self._sync_worker.start()

    def _sync_worker_loop(self) -> None:
        """Background worker: consume sync queue one item at a time."""
        while not self._sync_worker_stop.is_set():
            item: Optional[tuple] = None
            with self._sync_queue_lock:
                if self._sync_queue:
                    item = self._sync_queue.pop(0)
            if item is None:
                # No work — brief sleep to avoid busy-wait.
                self._sync_worker_stop.wait(timeout=1.0)
                continue
            slug, turn_entry = item
            try:
                # Read-merge-write directly to macraw (bypass gbrain
                # write-through that would pollute the macwiki vault).
                path = _session_slug_to_macraw_path(slug, self._hermes_home)
                body = _read_session_file(path)
                merged = _merge_session_page(body, turn_entry)
                _write_session_file(path, merged, title=_session_file_title(slug))
                # #3: Reset failure counter on success.
                self._sync_fail_count = 0
            except Exception as exc:
                self._sync_fail_count += 1
                # #3: Consecutive failure alert.
                if self._sync_fail_count >= 3:
                    logger.error(
                        "Rainevo sync: %d consecutive failures (latest: %s)",
                        self._sync_fail_count, exc,
                    )
                else:
                    logger.warning("Rainevo sync_turn failed: %s", exc)

    def _drain_sync_queue(self, timeout: float = 10.0) -> bool:
        """Process all pending queue items in the calling thread (#1).

        Returns True if the queue was fully drained within *timeout*.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            item: Optional[tuple] = None
            with self._sync_queue_lock:
                if self._sync_queue:
                    item = self._sync_queue.pop(0)
            if item is None:
                return True
            slug, turn_entry = item
            try:
                path = _session_slug_to_macraw_path(slug, self._hermes_home)
                body = _read_session_file(path)
                merged = _merge_session_page(body, turn_entry)
                _write_session_file(path, merged, title=_session_file_title(slug))
                self._sync_fail_count = 0
            except Exception as exc:
                self._sync_fail_count += 1
                if self._sync_fail_count >= 3:
                    logger.error(
                        "Rainevo drain: %d consecutive failures (latest: %s)",
                        self._sync_fail_count, exc,
                    )
                else:
                    logger.warning("Rainevo drain failed: %s", exc)
        return len(self._sync_queue) == 0

    # -- Session crystallization --------------------------------------------

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """Write a session crystallization summary to the knowledge base."""
        if not self._write_enabled:
            return

        # Flush any pending sync first.
        # Wait for sync worker to drain.
        if self._sync_worker and self._sync_worker.is_alive():
            # Give worker a moment to catch up.
            self._sync_worker_stop.set()
            self._sync_worker.join(timeout=5.0)

        try:
            summary = _extract_session_summary(messages)
            slug = (
                f"ai/raw/hermes-session/{_today_str()}/"
                f"crystallization-{_short_sid(self._session_id)}"
            )
            path = _session_slug_to_macraw_path(slug, self._hermes_home)
            # #7: Check if slug already exists — append rather than overwrite.
            existing = _read_session_file(path)
            if existing:
                # Append with a section separator.
                merged = existing.rstrip() + "\n\n---\n\n" + summary
                _write_session_file(path, merged, title=_session_file_title(slug))
                logger.debug(
                    "Rainevo crystallized (appended) to %s", slug
                )
            else:
                _write_session_file(path, summary, title=_session_file_title(slug))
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
            expand = bool(args.get("expand", False))
            try:
                results = _gbrain_query(query, limit=limit)
                if not results:
                    return json.dumps({"result": "No relevant pages found."})
                items = []
                for r in results:
                    item: Dict[str, Any] = {
                        "slug": r["slug"],
                        "score": round(r["score"], 4),
                        "content": r["content"][:500],
                    }
                    # #9: expand=true -> fetch full page content
                    if expand:
                        full = _gbrain_get(r["slug"])
                        item["full_content"] = (full or "")[:2000]
                    items.append(item)
                return json.dumps({"results": items, "count": len(items)})
            except Exception as exc:
                return tool_error(f"Search failed: {exc}")

        elif tool_name == "rainevo_save":
            content = args.get("content", "")
            if not content:
                return tool_error("Missing required parameter: content")
            slug = args.get("slug") or (
                f"ai/raw/hermes-session/{_today_str()}/manual-save"
            )
            try:
                # Write directly to macraw as raw material (bypass gbrain
                # write-through that pollutes the macwiki compiled vault).
                path = _session_slug_to_macraw_path(slug, self._hermes_home)
                body = _read_session_file(path)
                if body:
                    merged = body.rstrip() + "\n\n---\n\n" + content
                else:
                    merged = content
                _write_session_file(path, merged, title=_session_file_title(slug))
                return json.dumps(
                    {"result": "Saved.", "slug": slug}
                )
            except Exception as exc:
                return tool_error(f"Save failed: {exc}")

        return tool_error(f"Unknown tool: {tool_name}")

    # -- Config --------------------------------------------------------------

    def get_config_schema(self) -> List[Dict[str, Any]]:
        """Rainevo works out-of-the-box with gbrain CLI; no required config."""
        return []

    # -- Lifecycle -----------------------------------------------------------

    def shutdown(self) -> None:
        # #1: Signal worker to stop.
        self._sync_worker_stop.set()
        if self._sync_worker and self._sync_worker.is_alive():
            self._sync_worker.join(timeout=5.0)
        # Drain remaining queue items in current thread.
        while True:
            item: Optional[tuple] = None
            with self._sync_queue_lock:
                if self._sync_queue:
                    item = self._sync_queue.pop(0)
            if item is None:
                break
            slug, turn_entry = item
            try:
                path = _session_slug_to_macraw_path(slug, self._hermes_home)
                body = _read_session_file(path)
                merged = _merge_session_page(body, turn_entry)
                _write_session_file(path, merged, title=_session_file_title(slug))
            except Exception as exc:
                logger.warning("Rainevo shutdown drain failed: %s", exc)
                break
        if self._prefetch_thread and self._prefetch_thread.is_alive():
            self._prefetch_thread.join(timeout=5.0)


# ---------------------------------------------------------------------------
# Plugin registration
# ---------------------------------------------------------------------------

def register(ctx) -> None:
    """Register the Rainevo memory provider plugin."""
    ctx.register_memory_provider(RainevoMemoryProvider())
