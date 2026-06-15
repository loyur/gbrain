#!/usr/bin/env python3
"""No-agent deterministic job runtime preflight.

Used by no_agent cron wrappers to verify the runtime has the required
dependencies before executing the business script. Emits a clear error
if any required module is missing — instead of letting the business
script fail with a generic ModuleNotFoundError traceback.
"""
from __future__ import annotations
import sys

REQUIRED = ["psycopg", "psycopg2", "numpy", "pandas", "yaml", "requests", "openai", "httpx", "dotenv"]


def main() -> int:
    missing = []
    versions = {}
    for mod in REQUIRED:
        try:
            m = __import__(mod)
            versions[mod] = getattr(m, "__version__", "?")
        except Exception as e:
            missing.append((mod, type(e).__name__, str(e)[:80]))
    if missing:
        print("=== no_agent runtime preflight FAILED ===", file=sys.stderr)
        for mod, exc_type, msg in missing:
            print(f"  - {mod}: {exc_type}: {msg}", file=sys.stderr)
        print(f"Runtime: {sys.executable}", file=sys.stderr)
        print(f"Python:  {sys.version}", file=sys.stderr)
        print("Fix: see ~/.hermes/docs/ops/no_agent_runtime.md", file=sys.stderr)
        return 1
    print("=== no_agent runtime preflight OK ===")
    for mod, ver in versions.items():
        print(f"  + {mod}={ver}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
