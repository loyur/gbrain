#!/usr/bin/env python3
"""Hermes background-profile brief dispatcher.

Use this when a派工 brief must be handed to a background ``hermes --profile <p>`` process.
It solves two shell-escape / cross-process pitfalls:

1. **Cross-terminal env var limit** — every ``terminal(background=true)`` call is its
   own shell process. A variable like ``BRIEF_B64=...`` set in a previous
   foreground ``terminal()`` call **does not propagate**. The background dispatcher
   gets an empty environment. Naively inlining ``$(python3 -c "...b64decode('$BRIEF_B64')...")``
   into the background command then fails with "name 'BRIEF_B64' is not defined".

2. **Brief content with shell metacharacters** — any派工 brief that contains
   ``$(...)``, backticks, ``!``, ``$VAR``, or other bash-active characters will
   explode when the brief is passed via ``$(cat /tmp/brief.md)`` in double quotes.
   Reading the brief from a file (no shell parsing of content) sidesteps that
   entirely.

Pass the brief by **path** (``HERMES_BRIEF_FILE``) and the dispatcher reads it
verbatim. As a secondary path it also supports inline base64
(``HERMES_BRIEF_B64``) for callers that already have the encoded payload.

Usage
-----

Write the brief to a file with the regular ``write_file`` tool, ``chmod 600``
it, then launch the dispatcher in a background terminal::

    HERMES_PROFILE=xuanwu HERMES_BRIEF_FILE=/tmp/brief_xuanwu.md \\
        python3 ~/.hermes/skills/devops/hermes-routing-brain/scripts/hermes_dispatch_brief.py

Or from any working directory with the script on PATH::

    HERMES_PROFILE=qingshe HERMES_BRIEF_FILE=/tmp/brief.md \\
        hermes_dispatch_brief

Or with the base64 fallback (less recommended — only if you already have the
encoded payload in scope)::

    HERMES_PROFILE=zhuque HERMES_BRIEF_B64="$(base64 -i /tmp/brief.md | tr -d '\\n')" \\
        python3 hermes_dispatch_brief.py

Always pair with ``background=true, notify_on_complete=true`` and a timeout
matching the task class (≥1h for wiki / heal work, 4h+ for big reorganizations).

Why this lives here
-------------------

Dispatch is the central concern of ``hermes-routing-brain``. Any派工 with a
long or special-character brief + a background process benefits from this
helper. Keeping it co-located with the routing rules means future agents
discover it next to the §15 base64 / shell-escape guidance they should already
be following.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path


# Tweak the tail length to taste. 200 lines is enough to see the result +
# review-gate verdict without flooding the parent's terminal buffer.
TAIL_LINES = 200


def decode_brief() -> str:
    """Read the brief from disk (preferred) or decode from base64 (fallback)."""
    path = os.environ.get("HERMES_BRIEF_FILE", "").strip()
    if path:
        brief_path = Path(path)
        if not brief_path.is_file():
            sys.stderr.write(f"HERMES_BRIEF_FILE not found: {path}\n")
            sys.exit(2)
        return brief_path.read_text(encoding="utf-8")

    b64 = os.environ.get("HERMES_BRIEF_B64", "").strip()
    if b64:
        try:
            return base64.b64decode(b64).decode("utf-8")
        except Exception as exc:
            sys.stderr.write(f"HERMES_BRIEF_B64 decode failed: {exc}\n")
            sys.exit(2)

    sys.stderr.write(
        "HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set "
        "(see header docstring of hermes_dispatch_brief.py)\n"
    )
    sys.exit(2)


def main() -> int:
    profile = os.environ.get("HERMES_PROFILE", "default").strip()
    if not profile:
        sys.stderr.write("HERMES_PROFILE must be set (e.g. xuanwu / qinglong / zhuque)\n")
        sys.exit(2)

    brief = decode_brief()

    # Mirror the flags used in 2026-06 sessions: --cli --yolo -z <brief>.
    # --cli forces non-interactive; --yolo auto-confirms tool approvals so the
    # child hermes can finish without human-in-the-loop.
    cmd = [
        "hermes",
        "--profile", profile,
        "--cli",
        "--yolo",
        "-z", brief,
    ]

    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except FileNotFoundError:
        sys.stderr.write("'hermes' not on PATH. Activate the hermes venv first.\n")
        return 127

    out = proc.stdout or ""
    tail = "\n".join(out.splitlines()[-TAIL_LINES:])
    if tail:
        sys.stdout.write(tail + "\n")
    sys.stdout.write(f"\n--- hermes exit code: {proc.returncode} ---\n")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
