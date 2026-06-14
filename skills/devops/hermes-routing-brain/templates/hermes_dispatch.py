#!/usr/bin/env python3
"""Dispatch helper for hermes --profile <p> -z <brief> tasks.

Reads a brief from a file (HERMES_BRIEF_FILE) or a base64 env var
(HERMES_BRIEF_B64), then spawns `hermes --profile <HERMES_PROFILE> --cli --yolo
-z <brief>` and tails the last 200 lines of output to the parent stdout.

Why this exists
---------------
Brief files often contain ``$(...)`` / backtick / ``!`` / unescaped quotes that
bash parses inside double-quoted command substitution. Setting env vars to pass
a base64 blob in the foreground also fails when the caller is a background
``terminal()`` — each background terminal is an independent shell process and
inherited env vars are not visible to it.

This dispatcher isolates the brief from bash entirely:
  * Brief content is read by Python from a file or base64, not by bash.
  * The shell only sees the path / env name, never the brief itself.
  * Output is tailed to keep long-running task logs manageable.

Usage
-----
::

    # 1. write the brief to a file
    write_file(path=/tmp/brief_xuanwu_wiki.md, content=...)

    # 2. spawn the dispatcher in a background terminal
    terminal(command="cd /Users/loyuruan && HERMES_PROFILE=xuanwu "
                    "HERMES_BRIEF_FILE=/tmp/brief_xuanwu_wiki.md "
                    "python3 /tmp/hermes_dispatch.py",
             background=true, notify_on_complete=true, timeout=7200)

Env vars
--------
* ``HERMES_PROFILE`` (required) — target profile name (qinglong, baihu, xuanwu,
  zhuque, qingshe, default).
* ``HERMES_BRIEF_FILE`` (preferred) — absolute path to the brief file.
* ``HERMES_BRIEF_B64`` (fallback) — base64-encoded brief (only works if
  dispatcher is started in the same shell that defines the var).

Changelog
---------
* 2026-06-14 — Created. Replaces ad-hoc ``base64 -i | python3 -c | hermes -z``
  invocations that failed when env vars did not survive into background
  terminals.
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys


def decode_brief() -> str:
    """Pull the brief text from HERMES_BRIEF_FILE or HERMES_BRIEF_B64."""
    path = os.environ.get("HERMES_BRIEF_FILE", "").strip()
    if path:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    b64 = os.environ.get("HERMES_BRIEF_B64", "").strip()
    if b64:
        return base64.b64decode(b64).decode("utf-8")
    sys.stderr.write("HERMES_BRIEF_B64 or HERMES_BRIEF_FILE must be set\n")
    sys.exit(2)


def main() -> int:
    profile = os.environ.get("HERMES_PROFILE", "default")
    brief = decode_brief()
    cmd = [
        "hermes",
        "--profile", profile,
        "--cli",
        "--yolo",
        "-z", brief,
    ]
    # Capture and tail — long-running compile/wiki jobs can produce many
    # thousands of lines; only the last 200 are typically useful for the
    # parent turn.
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = proc.stdout or ""
    tail = "\n".join(out.splitlines()[-200:])
    sys.stdout.write(tail + "\n")
    sys.stdout.write(f"\n--- hermes exit code: {proc.returncode} ---\n")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
