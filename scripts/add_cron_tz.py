#!/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path


TARGET = Path("/Users/loyuruan/.hermes/cron/jobs.json")
TZ = "Asia/Shanghai"


def main() -> int:
    if not TARGET.exists():
        print(f"target not found: {TARGET}", file=sys.stderr)
        return 1

    raw = TARGET.read_text(encoding="utf-8")
    data = json.loads(raw)
    jobs = data.get("jobs")
    if not isinstance(jobs, list):
        print("invalid jobs.json: top-level jobs is not a list", file=sys.stderr)
        return 1

    updated = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        schedule = job.get("schedule")
        if not isinstance(schedule, dict):
            continue
        if schedule.get("kind") != "cron":
            continue
        if "tz" in schedule:
            continue
        schedule["tz"] = TZ
        updated.append(job.get("id") or job.get("name") or "<unknown>")

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = TARGET.with_name(f"{TARGET.name}.bak.{timestamp}")
    shutil.copy2(TARGET, backup)

    TARGET.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    json.loads(TARGET.read_text(encoding="utf-8"))

    print(f"backup={backup}")
    print(f"updated_count={len(updated)}")
    for item in updated:
        print(f"updated={item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
