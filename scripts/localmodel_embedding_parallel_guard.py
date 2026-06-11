#!/usr/bin/env python3
"""Stop the second embedding lane when the 27B local model is running."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import psycopg


ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path(__file__).resolve().parents[1]))
DEFAULT_DATABASE_URL = "postgresql://loyu@localhost:5432/gbrain"
DOMAIN = f"gui/{os.getuid()}"
LLAMA_27B_LABEL = "com.hermes.localmodel.llama-27b"
PRIMARY_REEMBED_PLIST = ROOT / "config/launch_agents/com.hermes.gbrain.reembed1536.plist"
GUARD_PLIST = ROOT / "config/launch_agents/com.hermes.localmodel.embedding-parallel-guard.plist"
SECOND_LANE_PLISTS = [
    ROOT / "config/launch_agents/com.hermes.gbrain.reembed1536.worker2.plist",
    ROOT / "config/launch_agents/com.hermes.localmodel.llama-embedding-proxy-2.plist",
    ROOT / "config/launch_agents/com.hermes.localmodel.llama-embedding-2.plist",
]
CLEANUP_PLISTS = [
    PRIMARY_REEMBED_PLIST,
    *SECOND_LANE_PLISTS,
]


def service_running(label: str) -> bool:
    result = subprocess.run(
        ["/bin/launchctl", "print", f"{DOMAIN}/{label}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def bootout(plist: Path) -> None:
    subprocess.run(
        ["/bin/launchctl", "bootout", DOMAIN, str(plist)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def missing_embedding_count() -> int | None:
    database_url = os.environ.get("GBRAIN_DATABASE_URL", DEFAULT_DATABASE_URL)
    try:
        with psycopg.connect(database_url, autocommit=True) as conn:
            row = conn.execute("SELECT count(*) FROM content_chunks WHERE embedding IS NULL").fetchone()
    except Exception as exc:
        print(f"embedding cleanup check skipped: {exc}", flush=True)
        return None
    return int(row[0]) if row else None


def main() -> int:
    missing = missing_embedding_count()
    if missing == 0:
        for plist in CLEANUP_PLISTS:
            if plist.exists():
                bootout(plist)
        print("embedding rebuild complete; stopped reembed workers and second embedding lane", flush=True)
        if GUARD_PLIST.exists():
            bootout(GUARD_PLIST)
        return 0

    if not service_running(LLAMA_27B_LABEL):
        return 0

    stopped: list[str] = []
    for plist in SECOND_LANE_PLISTS:
        if plist.exists():
            bootout(plist)
            stopped.append(plist.stem)

    if stopped:
        print(
            f"{LLAMA_27B_LABEL} is running; stopped second embedding lane: "
            + ", ".join(stopped),
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
