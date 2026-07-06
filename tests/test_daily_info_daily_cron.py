import json
import sys
from pathlib import Path

from skills.rainevo.scripts import daily_info_daily_cron as cron


def test_dry_run_skips_compile_when_stage_not_materialized(tmp_path, monkeypatch, capsys):
    state_root = tmp_path / "state"
    page_root = tmp_path / "compiled"
    calls: list[str] = []

    def fake_run_step(name, command, timeout):
        calls.append(name)
        if name == "append_raw":
            return {
                "name": name,
                "ok": True,
                "returncode": 0,
                "stdout_tail": json.dumps({
                    "ok": True,
                    "raw_page_path": str(state_root / "2026-06-04" / "raw_page" / "daily_raw.md"),
                }),
                "stderr_tail": "",
                "command": command,
            }
        return {
            "name": name,
            "ok": True,
            "returncode": 0,
            "stdout_tail": "",
            "stderr_tail": "",
            "command": command,
        }

    monkeypatch.setattr(cron, "STATE_ROOT", state_root)
    monkeypatch.setattr(cron, "PAGE_ROOT", page_root)
    monkeypatch.setattr(cron, "run_step", fake_run_step)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_info_daily_cron.py",
            "--date",
            "2026-06-04",
            "--window",
            "midday",
            "--dry-run",
        ],
    )

    assert cron.main() == 0

    # Full payload is written to local file, stdout now only has the Feishu summary
    summary_path = state_root / "2026-06-04" / "midday.daily_cron_summary.json"
    assert summary_path.exists()
    payload = json.loads(summary_path.read_text(encoding="utf-8"))

    assert calls == ["preprocess", "append_raw"]
    compile_step = payload["steps"][-1]
    assert compile_step["name"] == "compile"
    assert compile_step["skipped"] is True
    assert compile_step["skip_reason"] == "dry_run_raw_stage_not_materialized"
    assert Path(payload["raw_page_path"]).name == "daily_raw.md"
