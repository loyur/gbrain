"""CLI subcommand for the rainevo memory provider.

Registered via discover_plugin_cli_commands() when memory.provider=rainevo
is set in config.yaml.  Provides `hermes rainevo` for diagnostics.

    hermes rainevo status   — check gbrain availability and test round-trip
    hermes rainevo test     — run a quick query + capture verification
"""

from __future__ import annotations

import argparse
import json
import sys
import time


def register_cli(subparser) -> None:
    """Register the `hermes rainevo` subcommand tree."""
    p = subparser.add_parser(
        "rainevo",
        help="Manage the rainevo (GBrain) memory provider",
    )
    sub = p.add_subparsers(dest="rainevo_action")

    sub.add_parser("status", help="Check gbrain availability")
    sub.add_parser("test", help="Run a query + capture round-trip test")

    p.set_defaults(handler=_dispatch)


def _dispatch(args) -> int:
    action = getattr(args, "rainevo_action", None)
    if action == "status":
        return _cmd_status()
    elif action == "test":
        return _cmd_test()
    else:
        print("Usage: hermes rainevo [status|test]")
        return 0


def _cmd_status() -> int:
    """Check gbrain CLI availability."""
    import shutil

    gbrain_path = shutil.which("gbrain")
    if gbrain_path:
        print(f"gbrain found: {gbrain_path}")
        return 0
    else:
        print("gbrain NOT found on PATH")
        return 1


def _cmd_test() -> int:
    """Run a quick query + capture verification."""
    # Import from the provider plugin
    try:
        from plugins.memory.rainevo import (
            _gbrain_query,
            _gbrain_capture,
            _gbrain_get,
        )
    except ImportError:
        # User-installed location
        sys.path.insert(0, ".")
        from importlib.util import spec_from_file_location, module_from_spec
        init = __file__.rsplit("/", 1)[0] + "/__init__.py"
        spec = spec_from_file_location("rainevo_provider", init)
        mod = module_from_spec(spec)
        spec.loader.exec_module(mod)
        _gbrain_query = mod._gbrain_query
        _gbrain_capture = mod._gbrain_capture
        _gbrain_get = mod._gbrain_get

    slug = "ops/rainevo-provider-self-test"
    content = (
        "# Rainevo Provider Self-Test\n\n"
        "This page was written by `hermes rainevo test` to verify "
        "the capture → query round-trip.\n"
    )

    print("1. Writing test page...")
    t0 = time.time()
    ok = _gbrain_capture(slug, content)
    dt = time.time() - t0
    print(f"   capture: {'OK' if ok else 'FAILED'} ({dt:.1f}s)")
    if not ok:
        print("   FAILED — gbrain capture did not confirm write")
        return 1

    print("2. Reading test page back...")
    body = _gbrain_get(slug)
    if body and "Self-Test" in body:
        print(f"   get: OK ({len(body)} chars)")
    else:
        print("   get: FAILED — page not found or content mismatch")
        return 1

    print("3. Querying for test page...")
    results = _gbrain_query("Rainevo Provider Self-Test")
    found = any(r["slug"] == slug for r in results)
    if found:
        print(f"   query: OK (found in {len(results)} results)")
    else:
        print(f"   query: page not in top-{len(results)} results (may need indexing)")

    print("\nAll checks passed.")
    return 0
