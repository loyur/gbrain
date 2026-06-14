import importlib.util
import sys
from argparse import Namespace
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    script_path = WORKSPACE_ROOT / "scripts" / "localmodel_assist.py"
    spec = importlib.util.spec_from_file_location("localmodel_assist_for_test", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _args(**overrides):
    defaults = {
        "task": "log",
        "title": "",
        "text": "",
        "file": None,
        "input_json": None,
        "output": None,
        "max_tokens": None,
        "no_auto_start": False,
        "keep_server": False,
        "dry_run": False,
    }
    defaults.update(overrides)
    return Namespace(**defaults)


def test_routes_log_task_to_qwen27b():
    assist = _load_module()

    command = assist.build_command(_args(task="log", file="/tmp/run.log", dry_run=True))

    assert command[:3] == [
        sys.executable,
        "-m",
        "skills.qwen27b.cli",
    ]
    assert "--mode" in command
    assert "log-summary" in command
    assert "--file" in command
    assert "/tmp/run.log" in command
    assert "--dry-run" in command


def test_routes_crawler_news_to_gemma12b():
    assist = _load_module()

    command = assist.build_command(_args(task="crawler-news", title="标题", text="正文"))

    assert command[:3] == [sys.executable, "-m", "skills.gemma12b.cli"]
    assert "generic" in command
    assert "--title" in command
    assert "标题" in command
    assert "--text" in command
    assert "正文" in command


def test_simple_task_keeps_read_only_preflight_flags():
    assist = _load_module()

    command = assist.build_command(
        _args(task="simple", text="错峰 cron 分钟", no_auto_start=True, max_tokens=300)
    )

    assert "simple-exec" in command
    assert "--no-auto-start" in command
    assert "--max-tokens" in command
    assert "300" in command


def test_routes_wiki_draft_to_simple_draft_mode():
    assist = _load_module()

    command = assist.build_command(_args(task="wiki-draft", title="标题", file="/tmp/raw.md"))

    assert "skills.qwen27b.cli" in command
    assert "--mode" in command
    assert "wiki-simple-draft" in command
    assert "--title" in command
    assert "标题" in command
    assert "--file" in command
    assert "/tmp/raw.md" in command
