"""SupremeFormless LLM — unified caller with retry + fallback.

Provides call_llm() and call_llm_str() for all SupremeFormless modules.

Default model chain: local 27B first, deepseek/flash fallback.
Env override: LLM_MODEL=localmodel-local/qwen27b,
deepseek/deepseek-v4-flash, or provider/model.

Retry: global rate lease + exponential backoff + jitter (base=1s, max=60s).
Transient errors (HTTP 5xx, timeout, connection reset) are retried.
Rate limit errors (HTTP 429) immediately switch to the backup provider.
Permanent errors (auth, bad request, model-not-found) fail immediately.
When the 60s backoff cap is reached, the provider circuit opens briefly
instead of continuing to consume retry/fallback requests.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
import threading
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, Optional

LOGGER = logging.getLogger("sf.llm")

# ── Default Configuration ─────────────────────────────────────────────────────

_DEFAULT_MODEL = "localmodel-local/qwen27b"
_XUANWU_FALLBACK_MODEL = "deepseek/deepseek-v4-flash"
_DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/coding/paas/v4"
_HERMES_CONFIG_PATH = Path.home() / ".hermes" / "config.yaml"
_ENV_LOADED = False

# ── Retry / Rate Limit Configuration ───────────────────────────────────────

_DEFAULT_MAX_RETRIES = 7                      # enough to reach 60s cap: 1,2,4,8,16,32,60
_RETRY_BASE_DELAY = 1.0                       # base delay in seconds
_RETRY_BACKOFF_FACTOR = 2.0                   # exponential backoff multiplier
_RETRY_MAX_DELAY = 60.0                       # circuit-break threshold for retriable HTTP errors
_RETRY_JITTER_MAX = 0.5                       # max jitter added to each delay (±0.5s)
_PER_CALL_TIMEOUT = 90                        # per-request timeout (seconds)
_DEFAULT_RATE_LIMIT_PER_MINUTE = 120          # global process-level safety lease
_RATE_LIMIT_WINDOW_SECONDS = 60.0
_RATE_LIMIT_LOCK = threading.Lock()
_RATE_LIMIT_LEASES: Deque[float] = deque()
# P1-2：provider 级限流 — 每个 provider 独立 deque
_PROVIDER_RATE_LIMIT_LOCKS: dict[str, threading.Lock] = {}
_PROVIDER_RATE_LIMIT_LEASES: dict[str, Deque[float]] = {}
_PROVIDER_RATE_LIMIT_LOCK = threading.Lock()
_PROVIDER_CIRCUIT_LOCK = threading.Lock()
_PROVIDER_CIRCUIT_OPEN_UNTIL: dict[str, float] = {}
_LOCAL_CONCURRENCY_SEMAPHORE = threading.Semaphore(1)

# HTTP status codes that are retriable on the same provider.
_RATE_LIMIT_HTTP_CODE = 429
_RETRIABLE_HTTP_CODES = {500, 502, 503, 504}

# ── Configuration Loaders ────────────────────────────────────────────────────

def _read_env_int(name: str, default: int, minimum: int = 0) -> int:
    _load_env()
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        LOGGER.warning("environment variable %s=%r is invalid; using default %s", name, raw, default)
        return default
    return max(minimum, value)


def _get_max_retries() -> int:
    return _read_env_int("LLM_MAX_RETRIES", _DEFAULT_MAX_RETRIES, minimum=0)


def _get_rate_limit_per_minute() -> int:
    return _read_env_int("LLM_RATE_LIMIT_PER_MINUTE", _DEFAULT_RATE_LIMIT_PER_MINUTE, minimum=1)


def _get_provider_rate_limit_per_minute(provider: str) -> int | None:
    """P1-2：查询 provider 级限流；返回 None 表示未配置，回退全局。"""
    env_key = f"LLM_RATE_LIMIT_{provider.upper().replace('-', '_')}_PER_MINUTE"
    raw = os.environ.get(env_key, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value >= 1 else None


def _acquire_rate_lease(model: str) -> None:
    """P1-2：优先 provider 级限流，fallback 全局限流。

    每个 provider 独立 deque，避免一个 provider 的 429 阻塞其他。
    未配置 provider 级时回退到全局共享 deque（兼容旧行为）。
    """
    provider, _ = _split_model_endpoint(model)
    provider_limit = _get_provider_rate_limit_per_minute(provider)

    if provider_limit is not None:
        with _PROVIDER_RATE_LIMIT_LOCK:
            if provider not in _PROVIDER_RATE_LIMIT_LOCKS:
                _PROVIDER_RATE_LIMIT_LOCKS[provider] = threading.Lock()
                _PROVIDER_RATE_LIMIT_LEASES[provider] = deque()
            lock = _PROVIDER_RATE_LIMIT_LOCKS[provider]
            leases = _PROVIDER_RATE_LIMIT_LEASES[provider]
        while True:
            now = time.monotonic()
            with lock:
                while leases and now - leases[0] >= _RATE_LIMIT_WINDOW_SECONDS:
                    leases.popleft()
                if len(leases) < provider_limit:
                    leases.append(now)
                    return
                wait_seconds = max(0.1, _RATE_LIMIT_WINDOW_SECONDS - (now - leases[0]))
            LOGGER.info(
                "LLM rate lease exhausted for %s (%s/min); waiting %.2fs before %s",
                provider,
                provider_limit,
                wait_seconds,
                model,
            )
            time.sleep(wait_seconds)

    # Fallback: global shared lease
    limit = _get_rate_limit_per_minute()
    while True:
        now = time.monotonic()
        with _RATE_LIMIT_LOCK:
            while _RATE_LIMIT_LEASES and now - _RATE_LIMIT_LEASES[0] >= _RATE_LIMIT_WINDOW_SECONDS:
                _RATE_LIMIT_LEASES.popleft()
            if len(_RATE_LIMIT_LEASES) < limit:
                _RATE_LIMIT_LEASES.append(now)
                return
            wait_seconds = max(0.1, _RATE_LIMIT_WINDOW_SECONDS - (now - _RATE_LIMIT_LEASES[0]))
        LOGGER.info(
            "LLM rate lease exhausted (%s/min); waiting %.2fs before %s",
            limit,
            wait_seconds,
            model,
        )
        time.sleep(wait_seconds)


def _is_provider_circuit_open(circuit_key: str) -> tuple[bool, float]:
    """Check if a circuit is open. circuit_key is provider-level or model-level."""
    now = time.monotonic()
    with _PROVIDER_CIRCUIT_LOCK:
        open_until = _PROVIDER_CIRCUIT_OPEN_UNTIL.get(circuit_key, 0.0)
        if open_until <= now:
            _PROVIDER_CIRCUIT_OPEN_UNTIL.pop(circuit_key, None)
            return False, 0.0
        return True, open_until - now


def _open_provider_circuit(circuit_key: str, cooldown_seconds: float, reason: str) -> None:
    until = time.monotonic() + cooldown_seconds
    with _PROVIDER_CIRCUIT_LOCK:
        _PROVIDER_CIRCUIT_OPEN_UNTIL[circuit_key] = max(
            until,
            _PROVIDER_CIRCUIT_OPEN_UNTIL.get(circuit_key, 0.0),
        )
    LOGGER.warning(
        "%s circuit opened for %.0fs after backoff cap reached: %s",
        circuit_key,
        cooldown_seconds,
        reason,
    )


def _load_env() -> None:
    """Load SupremeFormless .env into os.environ once."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return

    # skills/SupremeFormless/core/llm/caller.py -> parents[2] = skills/SupremeFormless/
    skill_root = Path(__file__).resolve().parent.parent.parent
    hermes_root = _find_hermes_root(Path(__file__).resolve())
    candidates = [
        skill_root / ".env",
        skill_root.parent / ".env",
        hermes_root / ".env",
    ]
    for env_path in candidates:
        if not env_path.exists():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    _ENV_LOADED = True


def _get_model() -> str:
    _load_env()
    return os.environ.get("LLM_MODEL", _DEFAULT_MODEL)


def _find_hermes_root(start: Path) -> Path:
    """Find the Hermes home root from script or symlink paths."""
    for parent in (start, *start.parents):
        if (parent / "AGENTS.md").exists() and (parent / "skills").exists():
            return parent
    return Path("/Users/loyuruan/.hermes")


def _iter_hermes_config_paths() -> list[Path]:
    """Return likely Hermes config paths without relying only on HOME."""
    candidates: list[Path] = []
    env_path = os.environ.get("HERMES_CONFIG_PATH", "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())
    hermes_root = _find_hermes_root(Path(__file__).resolve())
    candidates.append(hermes_root / "config.yaml")
    candidates.append(_HERMES_CONFIG_PATH)

    unique: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        resolved = path.expanduser()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def _load_hermes_config(path: Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yaml", ".yml"}:
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {}
    loaded = json.loads(text)
    return loaded if isinstance(loaded, dict) else {}


def _read_hermes_provider(provider: str) -> Dict[str, Any]:
    config: Dict[str, Any] = {}
    for config_path in _iter_hermes_config_paths():
        try:
            config = _load_hermes_config(config_path)
            break
        except FileNotFoundError:
            continue
        except Exception as exc:
            LOGGER.debug("failed to read Hermes config %s: %s", config_path, exc)
            continue
    if not config:
        return {}

    providers = config.get("providers")
    if not isinstance(providers, dict):
        models = config.get("models")
        providers = models.get("providers") if isinstance(models, dict) else None
    if not isinstance(providers, dict):
        return {}

    provider_config = providers.get(provider)
    return provider_config if isinstance(provider_config, dict) else {}


def _get_provider_api(provider: str, model_id: str) -> str:
    provider_config = _read_hermes_provider(provider)
    models = provider_config.get("models", {})
    model_config: Any = {}
    if isinstance(models, dict):
        model_config = models.get(model_id, {})
    elif isinstance(models, list):
        for item in models:
            if isinstance(item, dict) and item.get("id") == model_id:
                model_config = item
                break
    if isinstance(model_config, dict):
        api = model_config.get("api") or model_config.get("transport")
        if isinstance(api, str) and api.strip():
            return api.strip()
    api = provider_config.get("transport")
    return api.strip() if isinstance(api, str) else ""


def _get_openai_compatible_api_key(provider: str) -> str:
    _load_env()
    if provider == "ollama":
        return os.environ.get("OLLAMA_API_KEY", "ollama")

    env_keys = [f"{provider.upper().replace('-', '_')}_API_KEY"]
    for env_key in env_keys:
        api_key = os.environ.get(env_key, "").strip()
        if api_key:
            return api_key

    provider_config = _read_hermes_provider(provider)
    key_env = provider_config.get("key_env")
    if isinstance(key_env, str) and os.environ.get(key_env, "").strip():
        return os.environ[key_env].strip()
    for key_name in ("apiKey", "api_key", "key"):
        value = provider_config.get(key_name)
        if isinstance(value, str) and value.strip():
            stripped = value.strip()
            if stripped in os.environ and os.environ[stripped].strip():
                return os.environ[stripped].strip()
            if stripped.isupper() and all(ch.isalnum() or ch == "_" for ch in stripped):
                return ""
            return stripped
    if _is_loopback_base_url(_get_openai_compatible_base_url(provider)):
        return "local"
    return ""


def _get_openai_compatible_base_url(provider: str) -> str:
    _load_env()
    provider_config = _read_hermes_provider(provider)
    for key_name in ("baseUrl", "base_url", "apiBase", "api_base", "api"):
        value = provider_config.get(key_name)
        if isinstance(value, str) and value.strip():
            resolved = value.strip()
            if "$" in resolved:
                resolved = os.path.expandvars(resolved)
            return resolved.rstrip("/")

    env_key = f"{provider.upper().replace('-', '_')}_BASE_URL"
    base_url = os.environ.get(env_key, "").strip()
    if base_url:
        return base_url.rstrip("/")

    if provider == "ollama":
        return "http://127.0.0.1:11434/v1"
    if provider == "zai":
        return _DEFAULT_BASE_URL
    if provider == "deepseek":
        return os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    return ""


def _is_loopback_base_url(base_url: str) -> bool:
    lowered = (base_url or "").lower()
    return lowered.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))


# ── Retry Helpers ───────────────────────────────────────────────────────────

def _is_retriable_error(e: Exception) -> bool:
    """Return True if the error is transient and worth retrying."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in _RETRIABLE_HTTP_CODES
    if isinstance(e, urllib.error.URLError):
        # Connection refused, DNS failure, etc. — transient
        return True
    if isinstance(e, TimeoutError):
        return True
    if isinstance(e, ConnectionResetError):
        return True
    if isinstance(e, ConnectionError):
        return True
    # Generic — assume retriable if it's not a permanent config error
    msg = str(e).lower()
    # Permanent errors: known patterns to skip retry
    if any(token in msg for token in ("auth", "unauthorized", "forbidden", "not found", "invalid api", "api key")):
        return False
    return True


def _retry_delays() -> list[float]:
    """Generate retry delays with exponential backoff, 60s cap, and jitter.

    Base schedule is 1, 2, 4, 8, 16, 32, 60 seconds.  When the
    capped delay is reached the caller opens a short circuit instead of
    sleeping/retrying again.
    """
    delays: list[float] = []
    for attempt in range(1, _get_max_retries() + 1):
        base = min(_RETRY_MAX_DELAY, _RETRY_BASE_DELAY * (_RETRY_BACKOFF_FACTOR ** (attempt - 1)))
        jitter = random.uniform(-_RETRY_JITTER_MAX, _RETRY_JITTER_MAX)
        delays.append(max(0.0, min(_RETRY_MAX_DELAY, base + jitter)))
    return delays


# ── Raw HTTP Call Helpers ──────────────────────────────────────────────────

def _split_model_endpoint(model: str) -> tuple[str, str]:
    """Resolve model to (provider, model_id).

    Unprefixed models are direct Z.AI model IDs for backward
    compatibility. Provider-prefixed models are routed through their provider.
    """
    provider, sep, model_id = model.partition("/")
    if sep:
        return provider, model_id
    return "zai", model


def _call_openai_compatible_llm(
    prompt: str,
    *,
    system_prompt: str,
    max_tokens: int,
    temperature: float,
    model: str,
    response_format: Optional[Dict[str, Any]] = None,
    timeout: int = _PER_CALL_TIMEOUT,
) -> Dict[str, Any]:
    """Call an OpenAI-compatible chat completions endpoint. Low-level, no retry."""
    import sys
    sys.stdout.flush()

    provider, model_id = _split_model_endpoint(model)
    if not model_id:
        return {"ok": False, "content": "", "error": f"invalid model: {model}"}

    api_key = _get_openai_compatible_api_key(provider)
    if not api_key:
        return {"ok": False, "content": "", "error": f"{provider.upper()}_API_KEY not set"}

    base_url = _get_openai_compatible_base_url(provider)
    if not base_url:
        return {"ok": False, "content": "", "error": f"{provider} baseUrl not set"}

    url = f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}", "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model_id,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if provider in {"localmodel-local", "smallcode-local"} or model_id.lower().endswith("qwen27b"):
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        payload["mtp"] = True
    # reasoning 模型关闭 thinking：复用 rainevo 统一配置（单一事实来源），
    # 避免 caller.py 和 llm_config 各自硬编码导致不同步。带 fallback 保证 SF 可独立。
    try:
        from skills.rainevo.core.llm_config import apply_reasoning_payload
        apply_reasoning_payload(payload, model_id)
    except ImportError:
        # fallback: rainevo 不可用时本地判定（与 rainevo 保持同步）
        if "deepseek" in model_id.lower() or "glm-5" in model_id.lower():
            payload["thinking"] = {"type": "disabled"}
    if response_format:
        payload["response_format"] = response_format
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")

    _acquire_rate_lease(model)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    choices = body.get("choices", [])
    if choices:
        msg = choices[0].get("message", {})
        content = msg.get("content", "") or msg.get("reasoning_content", "")
        if content:
            return {"ok": True, "content": content}

    return {
        "ok": False,
        "content": "",
        "error": f"no choices in response: {json.dumps(body)[:200]}",
    }


def _anthropic_messages_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        return f"{base}/messages"
    return f"{base}/v1/messages"


def _extract_anthropic_text(body: Dict[str, Any]) -> str:
    content = body.get("content", [])
    if isinstance(content, str):
        return content
    texts: list[str] = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str) and text:
                    texts.append(text)
            elif isinstance(block, str):
                texts.append(block)
    return "\n".join(texts).strip()


def _call_anthropic_messages_llm(
    prompt: str,
    *,
    system_prompt: str,
    max_tokens: int,
    temperature: float,
    model: str,
    timeout: int = _PER_CALL_TIMEOUT,
) -> Dict[str, Any]:
    provider, model_id = _split_model_endpoint(model)
    if not model_id:
        return {"ok": False, "content": "", "error": f"invalid model: {model}"}

    api_key = _get_openai_compatible_api_key(provider)
    if not api_key:
        return {"ok": False, "content": "", "error": f"{provider.upper()}_API_KEY not set"}

    base_url = _get_openai_compatible_base_url(provider)
    if not base_url:
        return {"ok": False, "content": "", "error": f"{provider} baseUrl not set"}

    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    }
    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}],
        "max_tokens": max(max_tokens, 512),
        "temperature": temperature,
        "thinking": {"type": "disabled"},
    }
    if system_prompt:
        payload["system"] = system_prompt

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(_anthropic_messages_url(base_url), data=data, headers=headers, method="POST")

    _acquire_rate_lease(model)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    content = _extract_anthropic_text(body)
    if content:
        return {"ok": True, "content": content, "usage": body.get("usage", {})}

    return {
        "ok": False,
        "content": "",
        "error": f"no text content in response: {json.dumps(body, ensure_ascii=False)[:200]}",
    }


def _call_llm_single(
    prompt: str,
    *,
    system_prompt: str,
    max_tokens: int,
    temperature: float,
    model: str,
    response_format: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Single call via the configured provider API. For internal use by call_llm()."""
    provider, model_id = _split_model_endpoint(model)
    if _get_provider_api(provider, model_id) == "anthropic-messages":
        return _call_anthropic_messages_llm(
            prompt,
            system_prompt=system_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            model=model,
            timeout=_PER_CALL_TIMEOUT,
        )
    return _call_openai_compatible_llm(
        prompt,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=temperature,
        model=model,
        response_format=response_format,
        timeout=_PER_CALL_TIMEOUT,
    )


def _http_error_code(e: Exception) -> int | None:
    """Extract HTTP status code from an HTTPError, or None."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code
    return None


def _http_error_body(e: Exception) -> str:
    """Extract HTTP response body from an HTTPError, or empty string."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            return e.read().decode("utf-8")[:500]
        except Exception:
            pass
    return ""


# ── Public API ─────────────────────────────────────────────────────────────

def get_llm_config() -> Dict[str, Any]:
    """Return current LLM configuration (api_key is masked).

    P1-3：启动时打印 fallback chain + 每个 provider 的 rate limit。
    """
    model = _get_model()
    provider, _ = _split_model_endpoint(model)
    api_key = _get_openai_compatible_api_key(provider)
    if api_key:
        masked = api_key[:10] + "..." + api_key[-6:] if len(api_key) > 16 else "***"
    else:
        masked = "(not set)"
    chain = _build_fallback_chain(model)
    rate_limits: dict[str, int] = {}
    for m in chain:
        p, _ = _split_model_endpoint(m)
        pl = _get_provider_rate_limit_per_minute(p)
        rate_limits[p] = pl if pl is not None else _get_rate_limit_per_minute()
    LOGGER.info(
        "LLM config: model=%s, fallback_chain=%s, rate_limits=%s",
        model,
        chain,
        rate_limits,
    )
    return {
        "model": model,
        "base_url": _get_openai_compatible_base_url(provider),
        "api_key_masked": masked,
        "fallback_chain": chain,
        "rate_limits": rate_limits,
    }


# P1-2：fallback chain 硬编码默认值，可被环境变量 LLM_FALLBACK_CHAIN 覆盖
_FALLBACK_CHAINS = {
    _DEFAULT_MODEL: [_DEFAULT_MODEL, _XUANWU_FALLBACK_MODEL],
}


def _build_fallback_chain(configured_model: str) -> list[str]:
    """P1-2：优先从环境变量 LLM_FALLBACK_CHAIN 读取 fallback 链。

    格式：逗号分隔的 provider/model 列表，如
    deepseek/deepseek-v4-flash,zai/glm-5-turbo
    未配置时回退硬编码链。
    """
    env_chain = os.environ.get("LLM_FALLBACK_CHAIN", "").strip()
    if env_chain:
        chain = [item.strip() for item in env_chain.split(",") if item.strip()]
        if chain:
            LOGGER.info("LLM fallback chain from env: %s", chain)
            return chain
    return list(_FALLBACK_CHAINS.get(configured_model, [configured_model]))


def _check_auth_insufficient_balance(error_body: str) -> bool:
    """Check if an HTTP error body indicates credits/insufficient balance."""
    body_lower = error_body.lower()
    return any(token in body_lower for token in ("credit", "insufficient balance", "balance", "quota exhausted", "payment required"))


def _try_single_model(
    prompt: str,
    system_prompt: str,
    max_tokens: int,
    temperature: float,
    resolved_model: str,
    response_format: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Try one model with retry, returning on first success or permanent error."""
    provider_label, model_id = _split_model_endpoint(resolved_model)
    is_loopback_provider = _is_loopback_base_url(_get_openai_compatible_base_url(provider_label))
    # circuit keys: 429/5xx/timeout 用 model 级，auth/insufficient balance 用 provider 级
    model_circuit_key = f"{provider_label}/{model_id}"
    provider_circuit_key = provider_label
    circuit_open, remaining = _is_provider_circuit_open(model_circuit_key)
    if not circuit_open:
        # 也检查 provider-level circuit (auth/credits 触发)
        circuit_open, remaining = _is_provider_circuit_open(provider_circuit_key)
    if circuit_open:
        error = f"{model_circuit_key} circuit open; skip call for {remaining:.0f}s"
        LOGGER.warning(error)
        return {
            "ok": False,
            "content": "",
            "error": error,
            "retries": 0,
            "model": resolved_model,
            "rate_limited": True,
            "circuit_open": True,
        }

    delays = _retry_delays()
    max_retries = len(delays)
    last_error = ""
    attempt_count = 0

    for attempt in range(max_retries + 1):
        attempt_count = attempt
        try:
            if is_loopback_provider:
                _LOCAL_CONCURRENCY_SEMAPHORE.acquire()
            try:
                result = _call_llm_single(
                    prompt,
                    system_prompt=system_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    model=resolved_model,
                    response_format=response_format,
                )
            finally:
                if is_loopback_provider:
                    _LOCAL_CONCURRENCY_SEMAPHORE.release()
            if result.get("ok"):
                result["retries"] = attempt
                result["model"] = resolved_model
                return result
            last_error = result.get("error") or "empty response"
            break

        except urllib.error.HTTPError as e:
            code = e.code
            error_body = _http_error_body(e)
            last_error = f"HTTP {code}: {error_body}"
            if code == _RATE_LIMIT_HTTP_CODE:
                # 429: model 级 circuit
                _open_provider_circuit(model_circuit_key, _RETRY_MAX_DELAY, last_error)
                return {
                    "ok": False,
                    "content": "",
                    "error": f"rate limited; falling back: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                    "rate_limited": True,
                    "circuit_open": True,
                }
            if code in (401, 402, 403) and _check_auth_insufficient_balance(error_body):
                # 401/402/403 + credits/insufficient balance: provider 级 circuit
                _open_provider_circuit(provider_circuit_key, _RETRY_MAX_DELAY, last_error)
                return {
                    "ok": False,
                    "content": "",
                    "error": f"auth/balance error; falling back: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                    "rate_limited": True,
                    "circuit_open": True,
                }
            if is_loopback_provider:
                _open_provider_circuit(model_circuit_key, _RETRY_MAX_DELAY, last_error)
                return {
                    "ok": False,
                    "content": "",
                    "error": f"local provider failed; falling back: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                    "rate_limited": True,
                    "circuit_open": True,
                }
            if code not in _RETRIABLE_HTTP_CODES:
                break
            LOGGER.warning("%s transient HTTP %s (attempt %d/%d)",
                           model_circuit_key, code, attempt + 1, max_retries + 1)

        except (urllib.error.URLError, TimeoutError, ConnectionResetError, ConnectionError) as e:
            last_error = f"{type(e).__name__}: {e}"
            if is_loopback_provider:
                _open_provider_circuit(model_circuit_key, _RETRY_MAX_DELAY, last_error)
                return {
                    "ok": False,
                    "content": "",
                    "error": f"local provider failed; falling back: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                    "rate_limited": True,
                    "circuit_open": True,
                }
            LOGGER.warning("%s transient error (attempt %d/%d): %s",
                           model_circuit_key, attempt + 1, max_retries + 1, last_error)

        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            if _is_retriable_error(e):
                LOGGER.warning("%s transient error (attempt %d/%d): %s",
                               model_circuit_key, attempt + 1, max_retries + 1, last_error)
            else:
                break

        if attempt < max_retries:
            delay = delays[attempt]
            reached_backoff_cap = (
                _RETRY_BASE_DELAY * (_RETRY_BACKOFF_FACTOR ** attempt) >= _RETRY_MAX_DELAY
                or delay >= _RETRY_MAX_DELAY
            )
            if reached_backoff_cap:
                _open_provider_circuit(model_circuit_key, _RETRY_MAX_DELAY, last_error)
                return {
                    "ok": False,
                    "content": "",
                    "error": f"circuit opened after backoff cap: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                    "rate_limited": True,
                    "circuit_open": True,
                }
            time.sleep(delay)

    return {"ok": False, "content": "", "error": last_error, "retries": attempt_count, "model": resolved_model}


def call_llm(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    model: Optional[str] = None,
    response_format: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Call LLM with fallback chain and transparent retry.

    Flow:
      1. Try local 27B as the primary provider
      2. If it is rate limited/unavailable, fall back to deepseek/flash
      3. If deepseek/flash also fails, return the error (no further fallback)

    Set model= to override the entire chain with a single model.

    Returns:
        {"ok": True, "content": "...", "model": "provider/model", "retries": N}
        {"ok": False, "content": "", "error": "...", "retries": N}
    """
    configured_model = _get_model()
    if model:
        chain = [model]
    else:
        chain = _build_fallback_chain(configured_model)

    for idx, m in enumerate(chain):
        if idx > 0:
            LOGGER.info("falling back to %s", m)
        result = _try_single_model(
            prompt,
            system_prompt,
            max_tokens,
            temperature,
            m,
            response_format,
        )
        if result.get("ok"):
            return result
        LOGGER.warning("%s failed: %s", m, result.get("error", "unknown"))

    return result  # last failure


def call_llm_str(prompt: str, system_prompt: str = "", **kwargs: Any) -> str:
    """Call LLM and return raw content string (empty string on failure)."""
    result = call_llm(prompt, system_prompt=system_prompt, **kwargs)
    if result.get("ok"):
        return str(result.get("content") or "")
    return ""


# ── Self-Test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    config = get_llm_config()
    print(f"Model:    {config['model']}")
    print(f"Base URL: {config['base_url']}")
    print(f"API Key:  {config['api_key_masked']}")

    print("\n--- Testing call_llm ---")
    result = call_llm("What is 2+2? Reply with just the number.", max_tokens=256)
    print(f"ok:       {result['ok']}")
    if result["ok"]:
        print(f"Content:  {result['content'][:120]}")
        print(f"Retries:  {result.get('retries', 'N/A')}")
    else:
        print(f"Error:    {result['error']}")
        print(f"Retries:  {result.get('retries', 'N/A')}")

    print("\n--- Testing call_llm_str ---")
    s = call_llm_str("Reply with only the word OK.", max_tokens=256)
    print(f"Result:   '{s}'")
