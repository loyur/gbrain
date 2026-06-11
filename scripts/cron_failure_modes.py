from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable, TypeVar


_AUXILIARY_OPERATION_PATTERNS = (
    re.compile(r"(?:^|\s)(?:edit|write):\s+`?(?:in|to)\s+.+?`?(?:\s+\([^)]*\))?\s+failed\b", re.I),
    re.compile(r"\b(?:edit|write)\s+(?:operation\s+)?failed\b", re.I),
    re.compile(r"\bfailed to write\b", re.I),
)

_CORE_FAILURE_PATTERNS = (
    re.compile(r"\btraceback\b", re.I),
    re.compile(r"\b(?:syntaxerror|modulenotfounderror|importerror|filenotfounderror)\b", re.I),
    re.compile(r"\b(?:failovererror|runtimeerror|valueerror)\b", re.I),
    re.compile(r"\b(?:cron:\s+job execution timed out|timed out|timeout)\b", re.I),
    re.compile(r"\b(?:exit\s*!=\s*0|exit_code\s*=\s*[1-9]|returncode\s*=\s*[1-9])\b", re.I),
    re.compile(r"\b(?:permission denied|unauthorized|authentication failed|forbidden)\b", re.I),
)


@dataclass(frozen=True)
class FailureMode:
    mode: str
    reason: str
    operation: str | None = None


def classify_failure_text(text: str, status: str | None = None) -> FailureMode:
    """Classify a task failure without treating auxiliary edits as core failures."""
    normalized_status = (status or "").strip().lower()
    body = text or ""
    if not body and normalized_status in {"ok", "success", "succeeded", "done"}:
        return FailureMode("none", "status success")

    has_auxiliary_failure = any(pattern.search(body) for pattern in _AUXILIARY_OPERATION_PATTERNS)
    has_core_failure = any(pattern.search(body) for pattern in _CORE_FAILURE_PATTERNS)
    if has_core_failure:
        return FailureMode("core_failure", "matched core failure pattern")
    if has_auxiliary_failure:
        operation = "write" if re.search(r"\bwrite\b", body, re.I) else "edit"
        return FailureMode("auxiliary_operation_failure", f"matched auxiliary {operation} failure", operation)
    if normalized_status in {"error", "failed", "fail", "failure", "timeout", "model_error"}:
        return FailureMode("core_failure", f"status {normalized_status}")
    return FailureMode("none", "no failure detected")


def classify_cron_event_failure(event: dict[str, Any]) -> FailureMode:
    """Classify a cron run event using summary, error, message, and diagnostics."""
    status = str(event.get("status") or "")
    parts: list[str] = []
    for key in ("error", "message", "summary"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    diagnostics = event.get("diagnostics")
    if isinstance(diagnostics, dict):
        value = diagnostics.get("summary")
        if isinstance(value, str) and value.strip():
            parts.append(value)
        entries = diagnostics.get("entries")
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and isinstance(entry.get("message"), str):
                    parts.append(entry["message"])
    return classify_failure_text("\n".join(parts), status)


_T = TypeVar("_T")


def retry_write_operation(
    operation: Callable[[], _T],
    *,
    attempts: int = 3,
    delay_seconds: float = 5.0,
    on_retry: Callable[[int, BaseException], None] | None = None,
) -> _T:
    """Retry an edit/write-style operation a few times before surfacing failure."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    last_error: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except OSError as exc:
            last_error = exc
            if attempt >= attempts:
                break
            if on_retry:
                on_retry(attempt, exc)
            time.sleep(delay_seconds)
    assert last_error is not None
    raise last_error
