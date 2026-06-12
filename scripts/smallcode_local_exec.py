#!/usr/bin/env python3
"""Route small local execution tasks through SmallCode in an isolated worktree."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_27B_ENDPOINT = "http://127.0.0.1:18085/v1"
DEFAULT_12B_MTP_ENDPOINT = "http://127.0.0.1:18113/v1"
DEFAULT_CODE_GRAPH_DB = Path.home() / ".hermes" / "state" / "smallcode-codegraph" / "graph.db"
GENERATED_STATE_DIRS = (".smallcode", ".memory", ".code-graph")
SMALLCODE_27B_MODEL = "hermes-smallcode-qwen36-27b-mtp"
SMALLCODE_12B_MODEL = "gemma-4-12B-it-Q4_K_M.gguf"
LOCALMODEL_SERIAL_LOCK = WORKSPACE_ROOT / "run" / "locks" / "localmodel-xuanwu-qingshe.lock"
LLAMA_27B_LABEL = "com.hermes.localmodel.llama-27b"
LLAMA_27B_PLIST = WORKSPACE_ROOT / "config" / "launch_agents" / f"{LLAMA_27B_LABEL}.plist"
LAUNCHCTL = Path("/bin/launchctl")
SMALLCODE_ENDPOINT_START_TIMEOUT = 240
DEFAULT_ALLOWED_PREFIXES = (
    "AGENTS.md",
    "TOOLS.md",
    "rules/",
    "docs/",
    "scripts/",
    "skills/localmodel/",
    "tests/",
)


@dataclass(frozen=True)
class TierConfig:
    model: str
    endpoint: str
    timeout: int
    max_files: int
    max_diff_lines: int
    allowed_suffixes: tuple[str, ...] = ()


TIER_CONFIG = {
    "simple": TierConfig(
        model=SMALLCODE_12B_MODEL,
        endpoint=DEFAULT_12B_MTP_ENDPOINT,
        timeout=300,
        max_files=2,
        max_diff_lines=80,
    ),
    "simple-code": TierConfig(
        model=SMALLCODE_12B_MODEL,
        endpoint=DEFAULT_12B_MTP_ENDPOINT,
        timeout=300,
        max_files=2,
        max_diff_lines=80,
        allowed_suffixes=(
            ".c",
            ".cc",
            ".cjs",
            ".cpp",
            ".go",
            ".h",
            ".hpp",
            ".java",
            ".js",
            ".jsx",
            ".kt",
            ".lua",
            ".m",
            ".mjs",
            ".mm",
            ".php",
            ".py",
            ".rb",
            ".rs",
            ".sh",
            ".swift",
            ".ts",
            ".tsx",
        ),
    ),
    "medium": TierConfig(
        model=SMALLCODE_27B_MODEL,
        endpoint=DEFAULT_27B_ENDPOINT,
        timeout=900,
        max_files=7,
        max_diff_lines=350,
    ),
}


@contextlib.contextmanager
def localmodel_serial_lock():
    LOCALMODEL_SERIAL_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCALMODEL_SERIAL_LOCK.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def resolve_tier_config(args: argparse.Namespace, base_tier: TierConfig) -> TierConfig:
    if args.model and args.model != base_tier.model:
        raise RuntimeError(
            f"--tier {args.tier} is fixed to local model {base_tier.model}; "
            "do not override SmallCode restricted execution to remote or fallback models"
        )
    return TierConfig(
        model=base_tier.model,
        endpoint=args.endpoint or base_tier.endpoint,
        timeout=args.timeout or base_tier.timeout,
        max_files=args.max_files or base_tier.max_files,
        max_diff_lines=args.max_diff_lines or base_tier.max_diff_lines,
        allowed_suffixes=base_tier.allowed_suffixes,
    )


def run_cmd(
    command: list[str],
    *,
    cwd: Path,
    timeout: int | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if check and completed.returncode != 0:
        raise RuntimeError(
            f"command failed ({completed.returncode}): {' '.join(command)}\n"
            f"stdout:\n{completed.stdout}\n"
            f"stderr:\n{completed.stderr}"
        )
    return completed


def discover_repo_root() -> Path:
    completed = run_cmd(["git", "rev-parse", "--show-toplevel"], cwd=WORKSPACE_ROOT)
    return Path(completed.stdout.strip()).resolve()


def require_smallcode() -> str:
    binary = shutil.which("smallcode")
    if not binary:
        raise RuntimeError("smallcode is not installed or not on PATH")
    return binary


def maybe_start_llama(start: bool) -> None:
    if not start:
        return
    script = WORKSPACE_ROOT / "scripts" / "localmodel_start_llama.sh"
    run_cmd([str(script), "chat"], cwd=WORKSPACE_ROOT, check=True)


def endpoint_healthy(endpoint: str, timeout: float = 5.0) -> bool:
    try:
        request = urllib.request.Request(f"{endpoint.rstrip('/')}/models", method="GET")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception:
        return False


def ensure_smallcode_endpoint(endpoint: str) -> None:
    if endpoint_healthy(endpoint):
        return

    parsed = urllib.parse.urlparse(endpoint)
    if parsed.hostname in {"127.0.0.1", "localhost"} and parsed.port == 18085:
        start_llama_27b()
        deadline = time.monotonic() + SMALLCODE_ENDPOINT_START_TIMEOUT
        while time.monotonic() < deadline:
            if endpoint_healthy(endpoint):
                return
            time.sleep(2)
    elif parsed.hostname in {"127.0.0.1", "localhost"} and parsed.port == 18113:
        start_gemma12b_mtp()
        deadline = time.monotonic() + SMALLCODE_ENDPOINT_START_TIMEOUT
        while time.monotonic() < deadline:
            if endpoint_healthy(endpoint):
                return
            time.sleep(2)

    raise RuntimeError(f"SmallCode endpoint is unavailable: {endpoint}")


def start_llama_27b() -> None:
    if sys.platform != "darwin":
        raise RuntimeError("SmallCode auto-start is only supported on macOS launchd; start 18085 manually")
    if not LAUNCHCTL.exists() or not os.access(LAUNCHCTL, os.X_OK):
        raise RuntimeError(f"SmallCode auto-start requires executable launchctl: {LAUNCHCTL}")
    if not LLAMA_27B_PLIST.exists():
        raise RuntimeError(f"SmallCode endpoint is unavailable and launchd plist is missing: {LLAMA_27B_PLIST}")
    domain = f"gui/{os.getuid()}"
    run_cmd([str(LAUNCHCTL), "bootstrap", domain, str(LLAMA_27B_PLIST)], cwd=WORKSPACE_ROOT, check=False)
    run_cmd([str(LAUNCHCTL), "kickstart", "-k", f"{domain}/{LLAMA_27B_LABEL}"], cwd=WORKSPACE_ROOT, timeout=30)


def start_gemma12b_mtp() -> None:
    run_cmd(
        [
            sys.executable,
            "-m",
            "skills.localmodel.cli",
            "run",
            "gemma4-12b-sidecar",
            "--mode",
            "chat-smoke",
            "--text",
            "ping",
            "--max-tokens",
            "8",
            "--keep-server",
        ],
        cwd=WORKSPACE_ROOT,
        timeout=360,
        check=True,
    )


def prepare_code_graph_db_path() -> Path:
    if DEFAULT_CODE_GRAPH_DB.parent.exists() and DEFAULT_CODE_GRAPH_DB.parent.is_symlink():
        raise RuntimeError("CODE_GRAPH_DB parent must not be a symlink")
    if DEFAULT_CODE_GRAPH_DB.exists() and DEFAULT_CODE_GRAPH_DB.is_symlink():
        raise RuntimeError("CODE_GRAPH_DB must not be a symlink")
    code_graph_db = DEFAULT_CODE_GRAPH_DB.resolve(strict=False)
    code_graph_db.parent.mkdir(parents=True, exist_ok=True)
    return code_graph_db


def make_smallcode_env(endpoint: str, model: str) -> dict[str, str]:
    env = os.environ.copy()
    code_graph_db = prepare_code_graph_db_path()
    env.update(
        {
            "SMALLCODE_PROVIDER": "openai",
            "SMALLCODE_BASE_URL": endpoint,
            "SMALLCODE_MODEL": model,
            "SMALLCODE_MODEL_DEFAULT": model,
            "SMALLCODE_BASE_URL_DEFAULT": endpoint,
            "SMALLCODE_AUTO_COMMIT": "false",
            "SMALLCODE_ESCALATION_MAX": "0",
            "SMALLCODE_API_KEY": "local",
            "OPENAI_API_KEY": "",
            "ANTHROPIC_API_KEY": "",
            "DEEPSEEK_API_KEY": "",
            "OPENROUTER_API_KEY": "",
            "CODE_GRAPH_DB": str(code_graph_db),
        }
    )
    return env


def create_worktree(repo_root: Path, temp_root: Path) -> Path:
    worktree = temp_root / "worktree"
    run_cmd(["git", "worktree", "add", "--detach", str(worktree), "HEAD"], cwd=repo_root)
    return worktree


def cleanup_generated_state(worktree: Path) -> None:
    for rel in GENERATED_STATE_DIRS:
        path = worktree / rel
        if path.exists():
            shutil.rmtree(path)


def include_untracked_in_diff(worktree: Path) -> None:
    run_cmd(["git", "add", "-N", "--", "."], cwd=worktree, check=False)


def changed_files(worktree: Path) -> list[str]:
    completed = run_cmd(["git", "status", "--porcelain"], cwd=worktree)
    files: list[str] = []
    for line in completed.stdout.splitlines():
        if not line:
            continue
        files.append(line[3:].strip())
    return sorted(files)


def diff_numstat(worktree: Path) -> tuple[int, list[dict[str, Any]]]:
    completed = run_cmd(["git", "diff", "--numstat"], cwd=worktree)
    total = 0
    rows: list[dict[str, Any]] = []
    for line in completed.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added_raw, deleted_raw, path = parts
        added = int(added_raw) if added_raw.isdigit() else 0
        deleted = int(deleted_raw) if deleted_raw.isdigit() else 0
        total += added + deleted
        rows.append({"path": path, "added": added, "deleted": deleted})
    return total, rows


def is_allowed(path: str, prefixes: tuple[str, ...]) -> bool:
    clean = path.strip()
    if not clean or clean.startswith("../") or "/../" in clean:
        return False
    return any(clean == prefix.rstrip("/") or clean.startswith(prefix) for prefix in prefixes)


def validate_diff(
    *,
    files: list[str],
    total_diff_lines: int,
    tier: TierConfig,
    allowed_prefixes: tuple[str, ...],
) -> list[str]:
    errors: list[str] = []
    if len(files) > tier.max_files:
        errors.append(f"changed file count {len(files)} exceeds limit {tier.max_files}")
    if total_diff_lines > tier.max_diff_lines:
        errors.append(f"diff lines {total_diff_lines} exceeds limit {tier.max_diff_lines}")
    if tier.allowed_suffixes:
        blocked_suffixes = [path for path in files if Path(path).suffix not in tier.allowed_suffixes]
        if blocked_suffixes:
            errors.append("changed files outside tier suffix allowlist: " + ", ".join(blocked_suffixes))
    blocked = [path for path in files if not is_allowed(path, allowed_prefixes)]
    if blocked:
        errors.append("changed files outside allowed prefixes: " + ", ".join(blocked))
    return errors


def apply_patch_to_repo(repo_root: Path, patch_text: str) -> None:
    if not patch_text.strip():
        return
    check = subprocess.run(
        ["git", "apply", "--check"],
        cwd=repo_root,
        input=patch_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if check.returncode != 0:
        raise RuntimeError(f"git apply --check failed:\n{check.stderr}")
    apply = subprocess.run(
        ["git", "apply"],
        cwd=repo_root,
        input=patch_text,
        text=True,
        capture_output=True,
        check=False,
    )
    if apply.returncode != 0:
        raise RuntimeError(f"git apply failed:\n{apply.stderr}")


def ensure_apply_allowed(args: argparse.Namespace, repo_root: Path) -> None:
    if not args.apply:
        return
    if not args.confirm_apply:
        raise RuntimeError("--apply requires --confirm-apply after supervising review of the generated diff")
    status = run_cmd(["git", "status", "--porcelain"], cwd=repo_root).stdout.strip()
    if status:
        raise RuntimeError("main workspace is dirty; commit or stash unrelated changes before --apply")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run SmallCode against local llama.cpp models in an isolated git worktree."
    )
    parser.add_argument("--tier", required=True, choices=sorted(TIER_CONFIG))
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--endpoint", help="Override endpoint selected by --tier.")
    parser.add_argument("--model", help="Override model selected by --tier.")
    parser.add_argument("--timeout", type=int, help="Override timeout seconds.")
    parser.add_argument("--allowed-prefix", action="append", dest="allowed_prefixes")
    parser.add_argument("--max-files", type=int)
    parser.add_argument("--max-diff-lines", type=int)
    parser.add_argument("--apply", action="store_true", help="Apply validated diff back to the main workspace.")
    parser.add_argument("--confirm-apply", action="store_true", help="Required with --apply after supervising diff review.")
    parser.add_argument("--start", action="store_true", help="Start local llama.cpp before running SmallCode.")
    parser.add_argument("--keep-worktree", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    base_tier = TIER_CONFIG[args.tier]
    allowed_prefixes = tuple(args.allowed_prefixes or DEFAULT_ALLOWED_PREFIXES)
    worktree: Path | None = None
    temp_root: Path | None = None
    result: dict[str, Any] = {
        "ok": False,
        "tier": args.tier,
        "model": base_tier.model,
        "endpoint": base_tier.endpoint,
        "applied": False,
    }
    try:
        tier = resolve_tier_config(args, base_tier)
        result["model"] = tier.model
        result["endpoint"] = tier.endpoint
        repo_root = discover_repo_root()
        smallcode = require_smallcode()
        temp_root = Path(tempfile.mkdtemp(prefix=f"smallcode-{args.tier}-"))
        result["worktree"] = str(temp_root / "worktree")
        ensure_apply_allowed(args, repo_root)
        maybe_start_llama(bool(args.start))
        ensure_smallcode_endpoint(tier.endpoint)
        worktree = create_worktree(repo_root, temp_root)
        env = make_smallcode_env(tier.endpoint, tier.model)
        command = [
            smallcode,
            "--provider",
            "openai",
            "--endpoint",
            tier.endpoint,
            "--model",
            tier.model,
            "--non-interactive",
            "--prompt",
            args.prompt,
        ]
        with localmodel_serial_lock():
            completed = run_cmd(command, cwd=worktree, timeout=tier.timeout, env=env, check=False)
        cleanup_generated_state(worktree)
        include_untracked_in_diff(worktree)
        files = changed_files(worktree)
        total_diff_lines, numstat = diff_numstat(worktree)
        patch = run_cmd(["git", "diff", "--binary"], cwd=worktree).stdout
        validation_errors = validate_diff(
            files=files,
            total_diff_lines=total_diff_lines,
            tier=tier,
            allowed_prefixes=allowed_prefixes,
        )
        result.update(
            {
                "smallcode_exit_code": completed.returncode,
                "stdout": completed.stdout,
                "stderr": completed.stderr,
                "changed_files": files,
                "numstat": numstat,
                "total_diff_lines": total_diff_lines,
                "validation_errors": validation_errors,
                "patch": patch if not args.apply else "",
            }
        )
        if completed.returncode != 0:
            result["error"] = f"smallcode exited {completed.returncode}"
        elif validation_errors:
            result["error"] = "; ".join(validation_errors)
        else:
            if args.apply and patch.strip():
                apply_patch_to_repo(repo_root, patch)
                result["applied"] = True
            result["ok"] = True
        return 0 if result["ok"] else 1
    except subprocess.TimeoutExpired:
        result["error"] = f"smallcode timed out after {tier.timeout}s"
        return 124
    except Exception as exc:
        result["error"] = str(exc)
        return 1
    finally:
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"ok={result.get('ok')} tier={args.tier} model={result.get('model')}")
            if result.get("changed_files"):
                print("changed_files=" + ", ".join(result["changed_files"]))
            if result.get("error"):
                print("error=" + str(result["error"]), file=sys.stderr)
        if worktree is not None:
            run_cmd(["git", "worktree", "remove", "--force", str(worktree)], cwd=repo_root, check=False)
        if temp_root is not None and not args.keep_worktree:
            shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
