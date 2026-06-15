#!/usr/bin/env python3
"""
Migrate legacy jobs.json to split file model (config + runtime).

Usage:
    python3 scripts/cron/migrate_jobs_split.py --home ~/.hermes --dry-run
    python3 scripts/cron/migrate_jobs_split.py --home ~/.hermes --write
    python3 scripts/cron/migrate_jobs_split.py --home ~/.hermes --write --write-merged-view
"""

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


# =============================================================================
# Runtime field names (mirrors cron/jobs.py _RUNTIME_FIELD_NAMES)
# =============================================================================
_RUNTIME_FIELD_NAMES = frozenset({
    "state", "next_run_at", "last_run_at", "last_status",
    "last_error", "last_delivery_error",
    "paused_at", "paused_reason", "updatedAtMs",
})


# =============================================================================
# Helpers
# =============================================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _atomic_write_json(path: Path, data, msg: str = "", ensure_ascii: bool = True):
    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent), suffix=".tmp", prefix=f".{path.stem}_"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=ensure_ascii)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
        if msg:
            print(f"  Wrote {msg}: {path}")
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _split_job_for_storage(merged_job: dict) -> tuple:
    """Mirrors cron/jobs.py _split_job_for_storage."""
    config_job = {}
    runtime_job = {}

    for key, value in merged_job.items():
        if key in _RUNTIME_FIELD_NAMES:
            runtime_job[key] = value
        else:
            config_job[key] = value

    # Handle repeat: {times, completed} -> config {times}, runtime repeat_completed
    repeat = merged_job.get("repeat")
    if isinstance(repeat, dict):
        config_job["repeat"] = {"times": repeat.get("times")}
        runtime_job["repeat_completed"] = repeat.get("completed", 0)

    # Fill missing runtime fields with defaults
    enabled = config_job.get("enabled", True)
    defaults = {
        "state": "scheduled" if enabled else "paused",
        "repeat_completed": 0,
    }
    for field, default in defaults.items():
        if field not in runtime_job:
            runtime_job[field] = default

    return config_job, runtime_job


def _merge_config_runtime(config_job: dict, runtime_job: dict) -> dict:
    """Mirrors cron/jobs.py _merge_config_runtime."""
    merged = dict(config_job)
    if runtime_job:
        for field in _RUNTIME_FIELD_NAMES:
            if field in runtime_job:
                merged[field] = runtime_job[field]

    config_repeat = config_job.get("repeat")
    if isinstance(config_repeat, dict):
        merged["repeat"] = {
            "times": config_repeat.get("times"),
            "completed": runtime_job.get("repeat_completed", 0) if runtime_job else 0,
        }

    return merged


def _jobs_key(merged_job: dict) -> str:
    """Return stable sort key for equivalence comparison."""
    jid = merged_job.get("id", "")
    name = merged_job.get("name", "")
    return f"{jid}:{name}"


def _fields_equivalent(merged_a: dict, merged_b: dict) -> bool:
    """Check that two merged job dicts are equivalent (config + runtime fields)."""
    # Compare all non-jobs.json-specific fields
    keys_a = set(merged_a.keys())
    keys_b = set(merged_b.keys())
    # Allow 'updatedAtMs' to differ (it's per-runtime)
    comparable = keys_a | keys_b - {"updatedAtMs"}
    for key in comparable:
        if merged_a.get(key) != merged_b.get(key):
            return False
    return True


# =============================================================================
# Main migration logic
# =============================================================================

def migrate(hermes_home: Path, dry_run: bool = False, write_merged_view: bool = False):
    """Migrate legacy jobs.json to split files."""

    cron_dir = hermes_home / "cron"
    legacy_path = cron_dir / "jobs.json"
    config_path = cron_dir / "jobs.config.json"
    runtime_path = cron_dir / "jobs.runtime.json"

    # Read legacy
    if not legacy_path.exists():
        print(f"ERROR: {legacy_path} not found")
        sys.exit(1)

    print(f"Reading legacy: {legacy_path}")
    data = _read_json(legacy_path)
    if isinstance(data, dict):
        merged_jobs = data.get("jobs", [])
    elif isinstance(data, list):
        merged_jobs = data
    else:
        print(f"ERROR: unexpected type {type(data).__name__} in jobs.json")
        sys.exit(1)

    print(f"  Legacy jobs count: {len(merged_jobs)}")
    print(f"  Legacy updated_at: {data.get('updated_at', 'N/A') if isinstance(data, dict) else 'bare list'}")

    # Split each job
    config_jobs = []
    runtime_map = {}

    for job in merged_jobs:
        config_job, runtime_job = _split_job_for_storage(job)
        config_jobs.append(config_job)
        jid = config_job.get("id")
        if jid:
            runtime_map[jid] = runtime_job

    print(f"  Config jobs: {len(config_jobs)}")
    print(f"  Runtime entries: {len(runtime_map)}")

    # Report fields
    config_field_counts = {}
    for cj in config_jobs:
        for k in cj:
            config_field_counts[k] = config_field_counts.get(k, 0) + 1
    runtime_field_counts = {}
    for rj in runtime_map.values():
        for k in rj:
            runtime_field_counts[k] = runtime_field_counts.get(k, 0) + 1

    print(f"\n  Config fields ({len(config_field_counts)}):")
    for k, c in sorted(config_field_counts.items(), key=lambda x: -x[1]):
        print(f"    {c:3d}  {k}")

    print(f"\n  Runtime fields ({len(runtime_field_counts)}):")
    for k, c in sorted(runtime_field_counts.items(), key=lambda x: -x[1]):
        print(f"    {c:3d}  {k}")

    # Equivalence check: split + merge == original
    print(f"\n  Equivalence check...")
    equiv_pass = True
    equiv_failures = []

    for i, orig in enumerate(merged_jobs):
        cj = config_jobs[i] if i < len(config_jobs) else None
        jid = orig.get("id", "")
        rj = runtime_map.get(jid, {})
        if cj is None:
            equiv_failures.append(f"    job[{i}] ({jid}): missing config")
            equiv_pass = False
            continue

        merged_back = _merge_config_runtime(cj, rj)

        if not _fields_equivalent(orig, merged_back):
            diff_keys = set()
            all_keys = set(orig.keys()) | set(merged_back.keys())
            for k in all_keys:
                if orig.get(k) != merged_back.get(k) and k != "updatedAtMs":
                    diff_keys.add(k)
            equiv_failures.append(
                f"    job[{i}] ({jid}): diff in keys {sorted(diff_keys)}"
            )
            equiv_pass = False

    if equiv_pass:
        print(f"    PASS — all {len(merged_jobs)} jobs equivalent after split+merge")
    else:
        for line in equiv_failures:
            print(line)

    # Check SHA256 (report only, don't modify)
    sha_mismatches = []
    for j in merged_jobs:
        actual_sha = j.get("payload", {}).get("command_sha256")
        if actual_sha:
            jid = j.get("id", "")
            legacy_sha = j.get("command_sha256")
            if legacy_sha and legacy_sha != actual_sha:
                sha_mismatches.append(
                    f"    job {jid}: top-level command_sha256({legacy_sha}) != "
                    f"payload.command_sha256({actual_sha})"
                )

    if sha_mismatches:
        print(f"\n  SHA mismatches (report only, unchanged):")
        for line in sha_mismatches:
            print(line)
    else:
        print(f"  SHA mismatch check: PASS (no mismatches)")

    if dry_run:
        print(f"\n  DRY RUN — no files written")
        print(f"  Would write:")
        print(f"    {config_path} ({len(config_jobs)} jobs)")
        print(f"    {runtime_path} ({len(runtime_map)} entries)")
        if write_merged_view:
            print(f"    {legacy_path} (generated merged view)")
        return

    # Write split files
    config_data = {
        "version": 1,
        "jobs": config_jobs,
    }
    runtime_data = {
        "version": 1,
        "updated_at": _now_iso(),
        "jobs": runtime_map,
    }

    _atomic_write_json(config_path, config_data, msg="config")
    _atomic_write_json(runtime_path, runtime_data, msg="runtime")

    if write_merged_view:
        merged_data = {
            "jobs": merged_jobs,
            "updated_at": _now_iso(),
        }
        _atomic_write_json(legacy_path, merged_data, msg="merged view")
        print(f"  Merged view written to legacy path (no more dashboard diff noise)")

    print(f"\n  Migration complete:")
    print(f"    Config:  {config_path}")
    print(f"    Runtime: {runtime_path}")
    if write_merged_view:
        print(f"    Merged:  {legacy_path}")
    print(f"    Jobs:    {len(config_jobs)}")


# =============================================================================
# Entry point
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Migrate legacy jobs.json to split file model (config + runtime)"
    )
    parser.add_argument(
        "--home", required=True,
        help="Path to HERMES_HOME (e.g. ~/.hermes)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Perform dry-run: show what would be written, don't write files"
    )
    parser.add_argument(
        "--write", action="store_true",
        help="Write split files"
    )
    parser.add_argument(
        "--write-merged-view", action="store_true",
        help="Also regenerate legacy jobs.json as a merged view"
    )

    args = parser.parse_args()

    if not args.dry_run and not args.write:
        parser.error("Specify --dry-run or --write (optionally --write-merged-view)")

    hermes_home = Path(args.home).expanduser().resolve()
    if not hermes_home.exists():
        parser.error(f"HERMES_HOME does not exist: {hermes_home}")

    migrate(hermes_home, dry_run=args.dry_run, write_merged_view=args.write_merged_view)


if __name__ == "__main__":
    main()
