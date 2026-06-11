#!/usr/bin/env python3
"""On-demand Gemma 4 12B local sidecar for low-risk read-only probes."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterator


WORKSPACE_ROOT = Path(os.environ.get("HERMES_WORKSPACE", Path.home() / ".hermes")).expanduser()
DEFAULT_MODEL = "gemma-4-12B-it-Q4_K_M.gguf"
DEFAULT_ENDPOINT = "http://127.0.0.1:18112/v1"
STATE_DIR = WORKSPACE_ROOT / "run" / "localmodel" / "gemma4-12b-sidecar"
PID_FILE = STATE_DIR / "server.pid"
REAPER_PID_FILE = STATE_DIR / "reaper.pid"
ACTIVITY_FILE = STATE_DIR / "activity.json"
OLLAMA_PID_FILE = STATE_DIR / "ollama-server.pid"
OLLAMA_APP_PID_FILE = STATE_DIR / "ollama-app.pid"
OLLAMA_LOG_FILE = STATE_DIR / "ollama-server.log"

PROMPTS: dict[str, str] = {
    "chat-smoke": "你是 Hermes 的 12B 本地健康探针。简短回答用户问题。",
    "json-classify": (
        "你是 Hermes 的低风险分类候选助手。只输出中文 JSON 对象，不要 Markdown 围栏。"
        "字段只能是：risk, agent, reason, confidence。"
        "risk 只能是 low/medium/high；agent 只能是 qingshe/qinglong/zhuque/xuanwu/baihu/main；"
        "confidence 必须是 0 到 1 的数字。"
    ),
    "log-summary": (
        "你是 Hermes 的日志粗读助手。只做只读候选摘要，不执行修复。"
        "只输出中文 JSON 对象，不要 Markdown 围栏。"
        "字段只能是：summary, key_findings, evidence, risks, confidence。"
        "confidence 必须是 0 到 1 的数字。"
    ),
    "simple-exec-candidate": (
        "你是 Hermes 的青蛇本地执行候选判断助手。只判断，不执行。"
        "只输出中文 JSON 对象，不要 Markdown 围栏。"
        "字段只能是：eligible, tier, target_files, forbidden_actions, verification, rationale。"
        "eligible 必须是布尔值；tier 只能是 simple/simple-code/reject；medium 或更高必须 reject 并建议 qinglong；"
        "target_files 和 forbidden_actions 必须是数组。"
    ),
    "generic": "你是 Hermes 的 12B 只读 sidecar。用中文简洁输出候选结论，不能做最终决策，不要 Markdown 围栏。",
}


def _host_port(endpoint: str) -> tuple[str, int]:
    parsed = urllib.parse.urlparse(endpoint)
    if not parsed.hostname or not parsed.port:
        raise ValueError(f"endpoint must include host and port: {endpoint}")
    return parsed.hostname, parsed.port


def _ttl_seconds(model_info: dict[str, Any], default: int = 300) -> int:
    if "ttl_seconds" not in model_info or model_info.get("ttl_seconds") is None:
        return default
    return int(model_info["ttl_seconds"])


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _health(base_url: str, timeout: float = 2.0) -> dict[str, Any]:
    health_url = base_url.removesuffix("/v1") + "/health"
    try:
        with urllib.request.urlopen(health_url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
        parsed = json.loads(body) if body else {}
        return {"ok": parsed.get("status") == "ok" or parsed.get("ok") is True, "body": parsed}
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {"status": exc.code}
        return {"ok": False, "body": body}
    except Exception as exc:
        return {"ok": False, "error": repr(exc)}


def _ollama_base(endpoint: str) -> str:
    return endpoint.rstrip("/").removesuffix("/v1")


def _ollama_env(endpoint: str, model_info: dict[str, Any]) -> dict[str, str]:
    host, port = _host_port(endpoint)
    env = os.environ.copy()
    env["OLLAMA_HOST"] = f"{host}:{port}"
    env["OLLAMA_MODELS"] = str(WORKSPACE_ROOT / "models" / "ollama")
    if model_info.get("context_tokens"):
        env["OLLAMA_CONTEXT_LENGTH"] = str(model_info["context_tokens"])
    env["OLLAMA_FLASH_ATTENTION"] = "1"
    env["OLLAMA_KV_CACHE_TYPE"] = str(model_info.get("kv_cache_type") or "q8_0")
    env["OLLAMA_NUM_PARALLEL"] = str(model_info.get("parallel_slots") or 1)
    env["OLLAMA_MAX_LOADED_MODELS"] = "1"
    env["OLLAMA_KEEP_ALIVE"] = f"{_ttl_seconds(model_info)}s"
    env["OLLAMA_LOAD_TIMEOUT"] = f"{int(model_info.get('startup_timeout_seconds') or 300)}s"
    return env


def _ollama_get(endpoint: str, path: str, timeout: float = 2.0) -> dict[str, Any]:
    with urllib.request.urlopen(f"{_ollama_base(endpoint)}{path}", timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body) if body else {}


def _ollama_healthy(endpoint: str) -> bool:
    try:
        _ollama_get(endpoint, "/api/version")
        return True
    except Exception:
        return False


def _pgrep_exact(*names: str) -> set[int]:
    pids: set[int] = set()
    for name in names:
        completed = subprocess.run(
            ["pgrep", "-x", name],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        )
        for line in completed.stdout.splitlines():
            try:
                pids.add(int(line.strip()))
            except ValueError:
                pass
    return pids


def _wait_ollama(endpoint: str, process: subprocess.Popen[str] | None, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _ollama_healthy(endpoint):
            return
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"ollama serve exited early: {process.returncode}")
        time.sleep(1)
    raise TimeoutError(f"ollama serve did not become healthy within {timeout}s")


def _ensure_ollama_server(endpoint: str, model_info: dict[str, Any], no_auto_start: bool, startup_timeout: int) -> bool:
    if _ollama_healthy(endpoint):
        return False
    if no_auto_start:
        raise RuntimeError(f"Ollama endpoint is not healthy: {endpoint}")

    host, port = _host_port(endpoint)
    if _port_open(host, port):
        raise RuntimeError(f"port is already in use but Ollama is not healthy: {host}:{port}")

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    existing_app_pids = _pgrep_exact("ollama", "Ollama")
    log_file = OLLAMA_LOG_FILE.open("a", encoding="utf-8")
    command = [str(model_info.get("server_binary") or "ollama"), "serve"]
    process = subprocess.Popen(
        command,
        cwd=WORKSPACE_ROOT,
        env=_ollama_env(endpoint, model_info),
        text=True,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    OLLAMA_PID_FILE.write_text(f"{process.pid}\n", encoding="utf-8")
    try:
        _wait_ollama(endpoint, process, startup_timeout)
        new_app_pids = sorted(_pgrep_exact("ollama", "Ollama") - existing_app_pids)
        if new_app_pids:
            OLLAMA_APP_PID_FILE.write_text("\n".join(str(pid) for pid in new_app_pids) + "\n", encoding="utf-8")
    except Exception:
        new_app_pids = sorted(_pgrep_exact("ollama", "Ollama") - existing_app_pids)
        _safe_terminate_pid(process.pid, "ollama serve")
        for pid in new_app_pids:
            _safe_terminate_pid(pid, "ollama")
        for path in (OLLAMA_PID_FILE, OLLAMA_APP_PID_FILE):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        raise
    finally:
        log_file.close()
    return True


def _ollama_model_exists(endpoint: str, model: str) -> bool:
    try:
        tags = _ollama_get(endpoint, "/api/tags", timeout=5)
    except Exception:
        return False
    for item in tags.get("models") or []:
        name = str(item.get("name") or item.get("model") or "")
        if name == model or name.startswith(f"{model}:"):
            return True
    return False


def _ensure_ollama_model(endpoint: str, model: str, model_info: dict[str, Any]) -> None:
    if _ollama_model_exists(endpoint, model):
        return
    model_path = model_info.get("model_path")
    if not model_path:
        raise RuntimeError(f"Ollama model is missing and no model_path is configured: {model}")

    modelfile = "\n".join(
        [
            f"FROM {model_path}",
            f"PARAMETER num_ctx {int(model_info.get('context_tokens') or 4096)}",
            f"PARAMETER temperature {float(model_info.get('temperature', 0))}",
            f"PARAMETER top_p {float(model_info.get('top_p', 0.95))}",
            f"PARAMETER top_k {int(model_info.get('top_k', 64))}",
            "",
        ]
    )
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as handle:
        handle.write(modelfile)
        modelfile_path = handle.name
    try:
        subprocess.run(
            [str(model_info.get("server_binary") or "ollama"), "create", model, "-f", modelfile_path],
            cwd=WORKSPACE_ROOT,
            env=_ollama_env(endpoint, model_info),
            text=True,
            check=True,
            timeout=int(model_info.get("create_timeout_seconds") or 900),
        )
    finally:
        try:
            Path(modelfile_path).unlink()
        except FileNotFoundError:
            pass


def _ollama_stop_model(endpoint: str, model: str, model_info: dict[str, Any]) -> None:
    subprocess.run(
        [str(model_info.get("server_binary") or "ollama"), "stop", model],
        cwd=WORKSPACE_ROOT,
        env=_ollama_env(endpoint, model_info),
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=30,
    )


def _safe_terminate_pid(pid: int, required_substring: str) -> bool:
    try:
        completed = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        )
        command = completed.stdout
    except Exception:
        command = ""
    if required_substring.lower() not in command.lower():
        return False
    try:
        os.kill(pid, 15)
    except OSError:
        return False
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.5)
    if _pid_alive(pid):
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    return True


def _stop_managed_ollama_service() -> None:
    serve_pid = _read_pid(OLLAMA_PID_FILE)
    if serve_pid:
        _safe_terminate_pid(serve_pid, "ollama serve")
    if OLLAMA_APP_PID_FILE.exists():
        for line in OLLAMA_APP_PID_FILE.read_text(encoding="utf-8").splitlines():
            try:
                _safe_terminate_pid(int(line), "ollama")
            except ValueError:
                pass
    for path in (OLLAMA_PID_FILE, OLLAMA_APP_PID_FILE):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _wait_healthy(base_url: str, process: subprocess.Popen[str] | None, timeout: int) -> None:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = _health(base_url)
        if last.get("ok"):
            return
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"gemma4-12b server exited early: {process.returncode}; last_health={last}")
        time.sleep(1)
    raise TimeoutError(f"gemma4-12b server did not become healthy within {timeout}s; last_health={last}")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_pid(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def _touch_activity(endpoint: str, pid: int | None = None) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"endpoint": endpoint, "last_activity": time.time()}
    if pid:
        payload["pid"] = pid
        PID_FILE.write_text(f"{pid}\n", encoding="utf-8")
    ACTIVITY_FILE.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")


def _ensure_reaper(endpoint: str, idle_timeout: int) -> None:
    if idle_timeout <= 0:
        return
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    existing = _read_pid(REAPER_PID_FILE)
    if existing and _pid_alive(existing):
        return
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--reap-idle",
        "--endpoint",
        endpoint,
        "--idle-timeout",
        str(idle_timeout),
    ]
    with (STATE_DIR / "reaper.log").open("a", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=WORKSPACE_ROOT,
            start_new_session=True,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
    REAPER_PID_FILE.write_text(f"{process.pid}\n", encoding="utf-8")


def _clear_managed_state() -> None:
    for path in (PID_FILE, REAPER_PID_FILE):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _safe_terminate_server(pid: int) -> bool:
    try:
        command = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            text=True,
            capture_output=True,
            check=False,
            timeout=5,
        ).stdout
    except Exception:
        command = ""
    if "llama-server" not in command or "gemma-4-12B-it-Q4_K_M.gguf" not in command:
        return False
    os.kill(pid, 15)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.5)
    if _pid_alive(pid):
        os.kill(pid, 9)
    return True


def reaper_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stop the Gemma 4 12B sidecar after idle timeout")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--idle-timeout", type=int, default=300)
    parser.add_argument("--poll-seconds", type=int, default=5)
    args = parser.parse_args(argv)

    while True:
        pid = _read_pid(PID_FILE)
        if not pid or not _pid_alive(pid):
            return 0
        try:
            payload = json.loads(ACTIVITY_FILE.read_text(encoding="utf-8"))
            last_activity = float(payload.get("last_activity") or ACTIVITY_FILE.stat().st_mtime)
        except Exception:
            last_activity = ACTIVITY_FILE.stat().st_mtime if ACTIVITY_FILE.exists() else time.time()
        if time.time() - last_activity >= args.idle_timeout:
            _safe_terminate_server(pid)
            for path in (PID_FILE, REAPER_PID_FILE):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            return 0
        time.sleep(max(1, args.poll_seconds))


@contextlib.contextmanager
def maybe_server(
    model_info: dict[str, Any],
    *,
    endpoint: str,
    keep_server: bool,
    no_auto_start: bool,
    startup_timeout: int,
    idle_timeout: int,
) -> Iterator[None]:
    host, port = _host_port(endpoint)
    if _health(endpoint).get("ok"):
        managed_pid = _read_pid(PID_FILE)
        _touch_activity(endpoint, managed_pid)
        if keep_server:
            _ensure_reaper(endpoint, idle_timeout)
        try:
            yield
        finally:
            if not keep_server and managed_pid:
                if _safe_terminate_server(managed_pid):
                    _clear_managed_state()
        return
    if no_auto_start:
        raise RuntimeError(f"gemma4-12b endpoint is not healthy: {endpoint}")
    if _port_open(host, port):
        raise RuntimeError(f"port is already in use but endpoint is not healthy: {host}:{port}")

    log_path = Path(tempfile.gettempdir()) / f"Hermes-gemma4-12b-{os.getpid()}.log"
    log_file = log_path.open("w", encoding="utf-8")
    command = [
        str(model_info.get("server_binary") or "llama-server"),
        "-m",
        str(model_info["model_path"]),
        "--host",
        host,
        "--port",
        str(port),
        "-ngl",
        str(model_info.get("gpu_layers", 0)),
        "-c",
        str(model_info.get("context_tokens", 4096)),
        "-np",
        str(model_info.get("parallel_slots", 1)),
        "--jinja",
        "--reasoning",
        "off",
        "--reasoning-budget",
        "0",
        "--no-warmup",
        "--no-ui",
        "--sleep-idle-seconds",
        str(idle_timeout),
    ]
    process = subprocess.Popen(
        command,
        cwd=WORKSPACE_ROOT,
        text=True,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_healthy(endpoint, process, startup_timeout)
        _touch_activity(endpoint, process.pid)
        _ensure_reaper(endpoint, idle_timeout)
        yield
    except Exception as exc:
        try:
            tail = "".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines(True)[-80:])
        except Exception:
            tail = ""
        raise RuntimeError(f"{exc}\nserver_log={log_path}\n{tail}") from exc
    finally:
        if keep_server:
            _touch_activity(endpoint, process.pid)
            _ensure_reaper(endpoint, idle_timeout)
        else:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
            _clear_managed_state()
        log_file.close()


def _strip_json_fence(content: str) -> str:
    text = content.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text


def _read_input(args: argparse.Namespace) -> str:
    parts: list[str] = []
    if args.title:
        parts.append(f"TITLE:\n{args.title}")
    if args.text:
        parts.append(f"TEXT:\n{args.text}")
    if args.file:
        parts.append(f"FILE {args.file}:\n{Path(args.file).read_text(encoding='utf-8')}")
    return "\n\n".join(parts).strip()


def _call_chat(
    *,
    base_url: str,
    model: str,
    mode: str,
    user_input: str,
    max_tokens: int,
    json_mode: bool,
    timeout: int,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPTS[mode]},
            {"role": "user", "content": user_input},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    message = body.get("choices", [{}])[0].get("message", {})
    content = str(message.get("content") or "")
    parsed: Any | None = None
    parse_error: str | None = None
    if json_mode:
        try:
            parsed = json.loads(_strip_json_fence(content))
        except Exception as exc:
            parse_error = repr(exc)
    return {
        "ok": True,
        "model": model,
        "mode": mode,
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "content": content,
        "parsed": parsed,
        "parse_error": parse_error,
        "usage": body.get("usage"),
        "timings": body.get("timings"),
    }


def _call_ollama_chat(
    *,
    endpoint: str,
    model: str,
    mode: str,
    user_input: str,
    max_tokens: int,
    json_mode: bool,
    timeout: int,
    model_info: dict[str, Any],
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPTS[mode]},
            {"role": "user", "content": user_input},
        ],
        "think": False,
        "stream": False,
        "keep_alive": f"{_ttl_seconds(model_info)}s",
        "options": {
            "num_predict": max_tokens,
            "temperature": float(model_info.get("temperature", 0)),
            "top_p": float(model_info.get("top_p", 0.95)),
            "top_k": int(model_info.get("top_k", 64)),
        },
    }
    if json_mode:
        payload["format"] = "json"
    req = urllib.request.Request(
        f"{_ollama_base(endpoint)}/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    message = body.get("message") or {}
    content = str(message.get("content") or "")
    parsed: Any | None = None
    parse_error: str | None = None
    if json_mode:
        try:
            parsed = json.loads(_strip_json_fence(content))
        except Exception as exc:
            parse_error = repr(exc)
    return {
        "ok": True,
        "model": model,
        "mode": mode,
        "elapsed_sec": round(time.perf_counter() - started, 3),
        "content": content,
        "thinking": message.get("thinking"),
        "parsed": parsed,
        "parse_error": parse_error,
        "usage": {
            "prompt_tokens": body.get("prompt_eval_count"),
            "completion_tokens": body.get("eval_count"),
            "total_tokens": (body.get("prompt_eval_count") or 0) + (body.get("eval_count") or 0),
        },
        "timings": {
            "total_duration_ns": body.get("total_duration"),
            "load_duration_ns": body.get("load_duration"),
            "prompt_eval_duration_ns": body.get("prompt_eval_duration"),
            "eval_duration_ns": body.get("eval_duration"),
        },
    }


def main(argv: list[str] | None, model_info: dict[str, Any]) -> int:
    parser = argparse.ArgumentParser(description="Run Gemma 4 12B sidecar probes")
    parser.add_argument("--mode", choices=sorted(PROMPTS), default="generic")
    parser.add_argument("--title", default="")
    parser.add_argument("--text", default="")
    parser.add_argument("--file")
    parser.add_argument("--max-tokens", type=int, default=int(model_info.get("max_tokens") or 700))
    parser.add_argument("--endpoint", default=str(model_info.get("endpoint") or DEFAULT_ENDPOINT))
    parser.add_argument("--model", default=str(model_info.get("alias") or DEFAULT_MODEL))
    parser.add_argument("--json", action="store_true", help="Request and parse JSON output")
    parser.add_argument("--no-auto-start", action="store_true")
    parser.add_argument("--keep-server", action="store_true", help="Keep the sidecar warm until the idle reaper stops it")
    parser.add_argument("--no-keep-alive", action="store_true", help="Stop the server immediately after this call")
    parser.add_argument("--idle-timeout", type=int, default=_ttl_seconds(model_info))
    parser.add_argument("--startup-timeout", type=int, default=int(model_info.get("startup_timeout_seconds") or 90))
    parser.add_argument("--request-timeout", type=int, default=int(model_info.get("request_timeout_seconds") or 180))
    parser.add_argument("--output")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    user_input = _read_input(args)
    json_mode = bool(args.json or args.mode in {"json-classify", "log-summary", "simple-exec-candidate"})
    idle_timeout = max(0, int(args.idle_timeout))
    keep_server = (args.keep_server or idle_timeout > 0) and not args.no_keep_alive
    if args.dry_run:
        result = {
            "ok": True,
            "model": args.model,
            "mode": args.mode,
            "endpoint": args.endpoint,
            "input": user_input,
            "json_mode": json_mode,
        }
    else:
        if model_info.get("runtime") == "ollama":
            started_ollama = _ensure_ollama_server(args.endpoint, model_info, args.no_auto_start, args.startup_timeout)
            result: dict[str, Any] | None = None
            try:
                _ensure_ollama_model(args.endpoint, args.model, model_info)
                _touch_activity(args.endpoint, _read_pid(OLLAMA_PID_FILE))
                result = _call_ollama_chat(
                    endpoint=args.endpoint,
                    model=args.model,
                    mode=args.mode,
                    user_input=user_input,
                    max_tokens=args.max_tokens,
                    json_mode=json_mode,
                    timeout=args.request_timeout,
                    model_info=model_info,
                )
            finally:
                if not keep_server:
                    if started_ollama:
                        _ollama_stop_model(args.endpoint, args.model, model_info)
                        _stop_managed_ollama_service()
            if result is None:
                raise RuntimeError("Ollama sidecar returned no result")
            result["endpoint"] = args.endpoint
            result["runtime"] = "ollama"
            result["placement"] = model_info.get("placement")
            result["boundary"] = model_info.get("routing_note")
            result["idle_timeout_seconds"] = idle_timeout
        else:
            with maybe_server(
                model_info,
                endpoint=args.endpoint,
                keep_server=keep_server,
                no_auto_start=args.no_auto_start,
                startup_timeout=args.startup_timeout,
                idle_timeout=idle_timeout,
            ):
                _touch_activity(args.endpoint, _read_pid(PID_FILE))
                result = _call_chat(
                    base_url=args.endpoint,
                    model=args.model,
                    mode=args.mode,
                    user_input=user_input,
                    max_tokens=args.max_tokens,
                    json_mode=json_mode,
                    timeout=args.request_timeout,
                )
                result["endpoint"] = args.endpoint
                result["runtime"] = model_info.get("runtime", "llama.cpp")
                result["placement"] = model_info.get("placement")
                result["boundary"] = model_info.get("routing_note")
                result["idle_timeout_seconds"] = idle_timeout
                _touch_activity(args.endpoint, _read_pid(PID_FILE))

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result.get("ok") and not result.get("parse_error") else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--reap-idle"]:
        raise SystemExit(reaper_main(sys.argv[2:]))
    raise SystemExit(main(sys.argv[1:], {"alias": DEFAULT_MODEL, "endpoint": DEFAULT_ENDPOINT, "ttl_seconds": 300}))
