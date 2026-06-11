from __future__ import annotations

import importlib.util
import json
import sys
from argparse import Namespace
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    script_path = WORKSPACE_ROOT / "scripts" / "smallcode_local_exec.py"
    spec = importlib.util.spec_from_file_location("smallcode_local_exec_for_test", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_validate_diff_blocks_files_outside_allowlist() -> None:
    smallcode = _load_module()

    errors = smallcode.validate_diff(
        files=["secrets.env"],
        total_diff_lines=1,
        tier=smallcode.TIER_CONFIG["simple"],
        allowed_prefixes=("docs/",),
    )

    assert errors
    assert any("outside allowed prefixes" in error for error in errors)


def test_ensure_smallcode_endpoint_starts_local_llama_when_18085_unhealthy(monkeypatch) -> None:
    smallcode = _load_module()
    calls = []
    health = iter([False, True])

    monkeypatch.setattr(smallcode, "endpoint_healthy", lambda _endpoint: next(health))

    def fake_run_cmd(command, **_kwargs):
        calls.append(command)

    monkeypatch.setattr(smallcode, "run_cmd", fake_run_cmd)

    smallcode.ensure_smallcode_endpoint("http://127.0.0.1:18085/v1")

    assert calls == [
        [
            "/bin/launchctl",
            "bootstrap",
            f"gui/{smallcode.os.getuid()}",
            str(WORKSPACE_ROOT / "config" / "launch_agents" / "com.hermes.localmodel.llama-27b.plist"),
        ],
        [
            "/bin/launchctl",
            "kickstart",
            "-k",
            f"gui/{smallcode.os.getuid()}/com.hermes.localmodel.llama-27b",
        ],
    ]


def test_ensure_smallcode_endpoint_does_not_start_remote_endpoint(monkeypatch) -> None:
    smallcode = _load_module()
    calls = []

    monkeypatch.setattr(smallcode, "endpoint_healthy", lambda _endpoint: False)
    monkeypatch.setattr(smallcode, "run_cmd", lambda command, **_kwargs: calls.append(command))

    try:
        smallcode.ensure_smallcode_endpoint("https://example.invalid/v1")
    except RuntimeError as exc:
        assert "SmallCode endpoint is unavailable" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")

    assert calls == []


def test_start_llama_27b_missing_plist_raises(monkeypatch, tmp_path) -> None:
    smallcode = _load_module()
    monkeypatch.setattr(smallcode, "LLAMA_27B_PLIST", tmp_path / "missing.plist")

    try:
        smallcode.start_llama_27b()
    except RuntimeError as exc:
        assert "launchd plist is missing" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_start_llama_27b_launchctl_failure_surfaces(monkeypatch, tmp_path) -> None:
    smallcode = _load_module()
    plist = tmp_path / "com.hermes.localmodel.llama-27b.plist"
    plist.write_text("<plist/>", encoding="utf-8")
    monkeypatch.setattr(smallcode, "LLAMA_27B_PLIST", plist)

    def fake_run_cmd(*_args, **_kwargs):
        raise RuntimeError("launchctl failed")

    monkeypatch.setattr(smallcode, "run_cmd", fake_run_cmd)

    try:
        smallcode.start_llama_27b()
    except RuntimeError as exc:
        assert "launchctl failed" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_ensure_smallcode_endpoint_times_out_after_start(monkeypatch) -> None:
    smallcode = _load_module()
    monkeypatch.setattr(smallcode, "endpoint_healthy", lambda _endpoint: False)
    monkeypatch.setattr(smallcode, "start_llama_27b", lambda: None)
    monkeypatch.setattr(smallcode, "SMALLCODE_ENDPOINT_START_TIMEOUT", 0)

    try:
        smallcode.ensure_smallcode_endpoint("http://127.0.0.1:18085/v1")
    except RuntimeError as exc:
        assert "SmallCode endpoint is unavailable" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_validate_diff_enforces_simple_limits() -> None:
    smallcode = _load_module()

    errors = smallcode.validate_diff(
        files=["docs/a.md", "docs/b.md", "docs/c.md", "docs/d.md"],
        total_diff_lines=121,
        tier=smallcode.TIER_CONFIG["simple"],
        allowed_prefixes=("docs/",),
    )

    assert any("file count" in error for error in errors)
    assert any("diff lines" in error for error in errors)


def test_validate_diff_enforces_medium_limits() -> None:
    smallcode = _load_module()

    errors = smallcode.validate_diff(
        files=[
            "docs/a.md",
            "docs/b.md",
            "docs/c.md",
            "docs/d.md",
            "docs/e.md",
            "docs/f.md",
            "docs/g.md",
            "docs/h.md",
        ],
        total_diff_lines=351,
        tier=smallcode.TIER_CONFIG["medium"],
        allowed_prefixes=("docs/",),
    )

    assert any("file count" in error for error in errors)
    assert any("diff lines" in error for error in errors)


def test_tier_model_override_cannot_escape_local_model() -> None:
    smallcode = _load_module()
    args = Namespace(
        tier="simple",
        model="minimax/MiniMax-M2.7",
        endpoint=None,
        timeout=None,
        max_files=None,
        max_diff_lines=None,
    )

    try:
        smallcode.resolve_tier_config(args, smallcode.TIER_CONFIG["simple"])
    except RuntimeError as exc:
        assert "fixed to local model hermes-gemma4-12b-sidecar:latest" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_tiers_route_low_end_to_12b_and_medium_to_27b() -> None:
    smallcode = _load_module()

    assert smallcode.TIER_CONFIG["simple"].model == "hermes-gemma4-12b-sidecar:latest"
    assert smallcode.TIER_CONFIG["simple"].endpoint == "http://127.0.0.1:11434/v1"
    assert smallcode.TIER_CONFIG["simple-code"].model == "hermes-gemma4-12b-sidecar:latest"
    assert smallcode.TIER_CONFIG["simple-code"].endpoint == "http://127.0.0.1:11434/v1"
    assert smallcode.TIER_CONFIG["medium"].model == "hermes-smallcode-qwen36-27b-mtp"
    assert smallcode.TIER_CONFIG["medium"].endpoint == "http://127.0.0.1:18085/v1"
    assert smallcode.TIER_CONFIG["simple"].timeout == 300
    assert smallcode.TIER_CONFIG["simple-code"].timeout == 300
    assert smallcode.TIER_CONFIG["medium"].timeout == 900
    assert ".py" in smallcode.TIER_CONFIG["simple-code"].allowed_suffixes


def test_simple_code_tier_blocks_non_code_files() -> None:
    smallcode = _load_module()

    errors = smallcode.validate_diff(
        files=["config.json"],
        total_diff_lines=5,
        tier=smallcode.TIER_CONFIG["simple-code"],
        allowed_prefixes=("",),
    )

    assert any("suffix allowlist" in error for error in errors)


def test_main_rejects_remote_model_override_with_json_error(capsys) -> None:
    smallcode = _load_module()

    code = smallcode.main(
        [
            "--tier",
            "simple",
            "--prompt",
            "noop",
            "--model",
            "minimax/MiniMax-M2.7",
            "--json",
        ]
    )

    assert code == 1
    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is False
    assert output["model"] == "hermes-gemma4-12b-sidecar:latest"
    assert "fixed to local model hermes-gemma4-12b-sidecar:latest" in output["error"]


def test_make_smallcode_env_sets_stable_code_graph_db(tmp_path, monkeypatch) -> None:
    smallcode = _load_module()
    graph_db = tmp_path / "state" / "codegraph" / "graph.db"
    monkeypatch.setattr(smallcode, "DEFAULT_CODE_GRAPH_DB", graph_db)

    env = smallcode.make_smallcode_env("http://127.0.0.1:18084/v1", "hermes-smallcode-qwen36-27b-mtp")

    assert env["CODE_GRAPH_DB"] == str(graph_db)
    assert graph_db.parent.exists()


def test_make_smallcode_env_ignores_code_graph_db_override(tmp_path, monkeypatch) -> None:
    smallcode = _load_module()
    graph_db = tmp_path / "state" / "codegraph" / "graph.db"
    monkeypatch.setattr(smallcode, "DEFAULT_CODE_GRAPH_DB", graph_db)
    monkeypatch.setenv("CODE_GRAPH_DB", str(tmp_path / "outside" / "graph.db"))

    env = smallcode.make_smallcode_env("http://127.0.0.1:18084/v1", "hermes-smallcode-qwen36-27b-mtp")

    assert env["CODE_GRAPH_DB"] == str(graph_db)


def test_make_smallcode_env_rejects_code_graph_parent_symlink(tmp_path, monkeypatch) -> None:
    smallcode = _load_module()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "state-link"
    link.symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(smallcode, "DEFAULT_CODE_GRAPH_DB", link / "graph.db")

    try:
        smallcode.make_smallcode_env("http://127.0.0.1:18084/v1", "hermes-smallcode-qwen36-27b-mtp")
    except RuntimeError as exc:
        assert "parent must not be a symlink" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_make_smallcode_env_rejects_code_graph_db_symlink(tmp_path, monkeypatch) -> None:
    smallcode = _load_module()
    outside = tmp_path / "outside.db"
    outside.write_text("outside\n", encoding="utf-8")
    graph_dir = tmp_path / "state" / "codegraph"
    graph_dir.mkdir(parents=True)
    graph_db = graph_dir / "graph.db"
    graph_db.symlink_to(outside)
    monkeypatch.setattr(smallcode, "DEFAULT_CODE_GRAPH_DB", graph_db)

    try:
        smallcode.make_smallcode_env("http://127.0.0.1:18084/v1", "hermes-smallcode-qwen36-27b-mtp")
    except RuntimeError as exc:
        assert "must not be a symlink" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_cleanup_generated_state_removes_code_graph_dir(tmp_path) -> None:
    smallcode = _load_module()
    worktree = tmp_path / "worktree"
    graph_dir = worktree / ".code-graph"
    graph_dir.mkdir(parents=True)
    (graph_dir / "graph.db").write_text("state\n", encoding="utf-8")

    smallcode.cleanup_generated_state(worktree)

    assert not graph_dir.exists()


def test_apply_requires_confirm_apply(tmp_path) -> None:
    smallcode = _load_module()
    repo = tmp_path / "repo"
    repo.mkdir()
    smallcode.run_cmd(["git", "init"], cwd=repo)

    args = Namespace(apply=True, confirm_apply=False)

    try:
        smallcode.ensure_apply_allowed(args, repo)
    except RuntimeError as exc:
        assert "--confirm-apply" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_apply_rejects_dirty_workspace(tmp_path) -> None:
    smallcode = _load_module()
    repo = tmp_path / "repo"
    repo.mkdir()
    smallcode.run_cmd(["git", "init"], cwd=repo)
    (repo / "dirty.txt").write_text("dirty\n", encoding="utf-8")

    args = Namespace(apply=True, confirm_apply=True)

    try:
        smallcode.ensure_apply_allowed(args, repo)
    except RuntimeError as exc:
        assert "dirty" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
