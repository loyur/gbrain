#!/usr/bin/env python3
"""Remove the retired trailing-stop cron block if it exists."""

from __future__ import annotations

import argparse
import subprocess
import tempfile


BLOCK_BEGIN = "# >>> sf trailing_stop_monitor >>>"
BLOCK_END = "# <<< sf trailing_stop_monitor <<<"


def managed_block() -> list[str]:
    # QMT live trading and its trailing-stop monitor have been retired.
    return []


def read_crontab() -> str:
    result = subprocess.run(
        ["crontab", "-l"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return result.stdout
    stderr = (result.stderr or "").strip().lower()
    if "no crontab" in stderr:
        return ""
    raise RuntimeError(f"Failed to read crontab: {result.stderr.strip()}")


def strip_managed_block(text: str) -> str:
    lines = text.splitlines()
    kept: list[str] = []
    inside = False
    for line in lines:
        if line.strip() == BLOCK_BEGIN:
            inside = True
            continue
        if line.strip() == BLOCK_END:
            inside = False
            continue
        if not inside:
            kept.append(line)
    return "\n".join(kept).strip("\n")


def write_crontab(text: str) -> None:
    payload = text.rstrip() + "\n" if text.strip() else ""
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as handle:
        handle.write(payload)
        temp_path = handle.name
    result = subprocess.run(
        ["crontab", temp_path],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to install crontab: {result.stderr.strip()}")


def print_status(text: str) -> None:
    cleaned = strip_managed_block(text)
    print("Managed cron block: retired")
    print("\nCurrent crontab:")
    print(text.strip() or "(empty)")
    if BLOCK_BEGIN in text and BLOCK_END in text:
        print("\nStatus: stale block still installed")
    else:
        print("\nStatus: no trailing-stop cron block")
    if cleaned:
        print("\nOther cron lines preserved:")
        print(cleaned)


def install() -> int:
    current = read_crontab()
    new_text = strip_managed_block(current)
    write_crontab(new_text)
    print("Trailing-stop cron is retired; removed stale managed block if present.")
    print_status(read_crontab())
    return 0


def uninstall() -> int:
    current = read_crontab()
    new_text = strip_managed_block(current)
    write_crontab(new_text)
    print_status(read_crontab())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Remove retired trailing stop cron entries")
    parser.add_argument("--uninstall", action="store_true", help="Remove managed cron entries")
    args = parser.parse_args()
    return uninstall() if args.uninstall else install()


if __name__ == "__main__":
    raise SystemExit(main())
