#!/usr/bin/env python3
"""
LLM Config — Unified LLM calling interface for rainevo.

Provides call_llm() and call_llm_str() used by wiki_manager and
other rainevo modules.

Default model chain: zai/glm-5-turbo → deepseek/deepseek-v4-flash (serial fallback).

Retry mechanism (v2):
  - call_llm() now includes transparent retry with exponential backoff + jitter.
  - Transient errors (HTTP 5xx, 429, timeout, connection reset) are retried.
  - Permanent errors (auth, bad request, model-not-found) fail immediately.
  - Result dict includes `retries` field for observability.
"""

from __future__ import annotations

import json
import logging
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

LOGGER = logging.getLogger("llm_config")

# ── Default Configuration ─────────────────────────────────────────────────────

_DEFAULT_MODEL = "zai/glm-5-turbo"
_GLM52_MODEL = "zai/glm-5.2"
_OPENROUTER_MODEL = "openrouter/nvidia/nemotron-3-super-120b-a12b:free"
_DEEPSEEK_FALLBACK_MODEL = "deepseek/deepseek-v4-flash"
_BASIC_COMPILE_ROUTE = "basic_compile"
_FINAL_COMPILE_ROUTE = "final_compile"
_SENTIMENT_ROUTE = "sentiment"
_DEFAULT_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
_HERMES_CONFIG_PATH = Path.home() / ".hermes" / "config.yaml"
_ENV_LOADED = False

# ── Reasoning Model Configuration ────────────────────────────────────────────
# GLM-5 系列 / DeepSeek 都是 reasoning 模型，默认会先思考（消耗 reasoning_tokens、
# 显著增加延迟）。编译管道的结构化 JSON 任务不需要思考，统一关闭。
#
# 这是 thinking 配置的**单一事实来源**——caller.py / postcrawl_refine.py / xunfei /
# zhipu_vl / zai_health_check 等所有 LLM 调用点都应复用这里的工具，避免再出现
# "改了 llm_config 漏了 caller" 的分散问题（详见 commit 8f5729a2 修了 8 处的教训）。

# reasoning 模型识别模式（子串匹配，lowercase）。新增 reasoning 模型只需在此添加。
REASONING_MODEL_PATTERNS: tuple[str, ...] = ("deepseek", "glm-5")


def is_reasoning_model(model_id: str) -> bool:
    """判断 model_id 是否是 reasoning 模型（需要关闭 thinking）。

    用子串匹配：deepseek-*, glm-5-turbo, glm-5.2 等都命中。
    glm-4.x 等非 reasoning 模型不命中。
    """
    if not model_id:
        return False
    model_lower = model_id.lower()
    return any(pattern in model_lower for pattern in REASONING_MODEL_PATTERNS)


def apply_reasoning_payload(payload: dict, model_id: str) -> None:
    """对 reasoning 模型原地注入 thinking={type:disabled}。

    幂等：已注入或非 reasoning 模型时不做任何事。
    调用方构造完基础 payload 后调用此函数即可，无需自己判断模型类型。
    """
    if is_reasoning_model(model_id) and "thinking" not in payload:
        payload["thinking"] = {"type": "disabled"}


# ── Retry Configuration ────────────────────────────────────────────────────

_MAX_RETRIES = 3                              # max retries per call
_RETRY_BASE_DELAY = 1.0                       # base delay in seconds
_RETRY_BACKOFF_FACTOR = 3.0                   # exponential backoff multiplier
_RETRY_JITTER_MAX = 0.5                       # max jitter added to each delay (±50%)
_PER_CALL_TIMEOUT = 90                        # per-request timeout (seconds), was 60->30 now 90 to reduce retry overhead

# HTTP status codes that are retriable
_RETRIABLE_HTTP_CODES = {429, 500, 502, 503, 504}

# ── Configuration Loaders ────────────────────────────────────────────────────

def _load_env(force: bool = False) -> None:
    """Load Hermes .env files into os.environ.

    Uses a global flag to skip re-reading on subsequent calls.
    If *force* is True the flag is reset so the files are read again.
    Retries up to 3 times with 0.1 s sleep on I/O errors.
    """
    global _ENV_LOADED
    if _ENV_LOADED and not force:
        return

    hermes_root = _find_hermes_root(Path(__file__).resolve())
    candidates = [
        hermes_root / "skills" / "rainevo" / ".env",
        hermes_root / ".env",
    ]

    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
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
                    if key == "LLM_MODEL":
                        continue
                    if key and key not in os.environ:
                        os.environ[key] = value
            _ENV_LOADED = True  # mark success only after I/O completes
            return  # success — don't retry
        except Exception as exc:
            last_exc = exc
            LOGGER.debug("_load_env attempt %d/3 failed: %s", attempt, exc)
            if attempt < 3:
                time.sleep(0.1)

    LOGGER.warning("_load_env failed after 3 attempts: %s", last_exc)


def _find_hermes_root(start: Path) -> Path:
    """Find the Hermes home root from script or symlink paths."""
    for parent in (start, *start.parents):
        if (parent / "AGENTS.md").exists() and (parent / "skills" / "rainevo").exists():
            return parent
    return Path.home() / ".hermes"


def _get_model() -> str:
    _load_env()
    return os.environ.get("LLM_MODEL", _DEFAULT_MODEL)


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
    if provider == "opencode-go":
        env_keys.append("OPENCODE_API_KEY")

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


def _expand_shell_var(value: str) -> str:
    """Expand ${VAR} shell-variable syntax in config values via os.environ."""
    import re
    m = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", value.strip())
    if m:
        resolved = os.environ.get(m.group(1), "")
        if not resolved:
            LOGGER.warning(
                "_expand_shell_var: ${%s} found but env var is empty/missing",
                m.group(1),
            )
        return resolved
    return value


def _get_openai_compatible_base_url(provider: str) -> str:
    _load_env()
    provider_config = _read_hermes_provider(provider)
    for key_name in ("baseUrl", "base_url", "apiBase", "api_base", "api"):
        value = provider_config.get(key_name)
        if isinstance(value, str) and value.strip():
            expanded = _expand_shell_var(value)
            if expanded:
                return expanded.strip().rstrip("/")

    env_key = f"{provider.upper().replace('-', '_')}_BASE_URL"
    base_url = os.environ.get(env_key, "").strip()
    if base_url:
        return base_url.rstrip("/")

    # Fallback: retry env load once in case the first attempt failed.
    # This self-heals when concurrent cron tasks caused the initial load to miss vars.
    env_key_val = os.environ.get(env_key, "").strip()
    if not env_key_val:
        LOGGER.debug(
            "base_url for %s still unresolved — forcing env reload",
            provider,
        )
        _load_env(force=True)
        env_key_val = os.environ.get(env_key, "").strip()
        if env_key_val:
            return env_key_val.rstrip("/")
        # Retry config-based lookup after reload
        for key_name in ("baseUrl", "base_url", "apiBase", "api_base", "api"):
            value = provider_config.get(key_name)
            if isinstance(value, str) and value.strip():
                expanded = _expand_shell_var(value)
                if expanded:
                    return expanded.strip().rstrip("/")

    if provider == "ollama":
        return "http://127.0.0.1:11434/v1"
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
    """Generate retry delays with exponential backoff and jitter.

    1st retry:  ~0.5-1.5s  (1 * 1.0 + [-0.5, +0.5])
    2nd retry:  ~2.5-3.5s  (1 * 3.0 + [-0.5, +0.5])
    3rd retry:  ~8.5-9.5s  (1 * 9.0 + [-0.5, +0.5])
    """
    delays = []
    for attempt in range(1, _MAX_RETRIES + 1):
        base = _RETRY_BASE_DELAY * (_RETRY_BACKOFF_FACTOR ** (attempt - 1))
        jitter = random.uniform(-_RETRY_JITTER_MAX, _RETRY_JITTER_MAX)
        delays.append(max(0.0, base + jitter))
    return delays


# ── Raw HTTP Call Helpers ──────────────────────────────────────────────────

def _split_model_endpoint(model: str) -> tuple[str, str]:
    """Resolve model to (provider, model_id).

    Unprefixed models are direct deepseek model IDs. Provider-prefixed
    models are routed through their provider, e.g. deepseek or minimax.
    """
    provider, sep, model_id = model.partition("/")
    if sep:
        return provider, model_id
    return "deepseek", model


def _call_openai_compatible_llm(
    prompt: str,
    *,
    system_prompt: str,
    max_tokens: int,
    temperature: float,
    model: str,
    timeout: int = _PER_CALL_TIMEOUT,
    response_format: Optional[Dict[str, Any]] = None,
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
    # reasoning 模型关闭 thinking（统一通过 apply_reasoning_payload，单一事实来源）
    apply_reasoning_payload(payload, model_id)
    if response_format:
        payload["response_format"] = response_format
    if provider in {"localmodel-local", "wiki-local", "smallcode-local"} or model_id.lower().endswith("qwen27b"):
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        payload["mtp"] = True

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")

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
    timeout: int = _PER_CALL_TIMEOUT,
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
            timeout=timeout,
        )
    return _call_openai_compatible_llm(
        prompt,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=temperature,
        model=model,
        timeout=timeout,
        response_format=response_format,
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


def _is_compile_job_timeout(e: Exception) -> bool:
    return "compile job exceeded" in str(e)


# ── Public API ─────────────────────────────────────────────────────────────

def get_llm_config() -> Dict[str, str]:
    """Return current LLM configuration (api_key is masked)."""
    model = _get_model()
    provider, _ = _split_model_endpoint(model)
    api_key = _get_openai_compatible_api_key(provider)
    if api_key:
        masked = api_key[:10] + "..." + api_key[-6:] if len(api_key) > 16 else "***"
    else:
        masked = "(not set)"
    return {
        "model": model,
        "base_url": _get_openai_compatible_base_url(provider),
        "api_key_masked": masked,
    }


def _env_fallback_chain() -> list[str]:
    raw = os.environ.get("_WIKI_COMPILE_MODEL_CHAIN", "") or os.environ.get("WIKI_COMPILE_MODEL_CHAIN", "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def _env_model_chain(*names: str) -> list[str]:
    for name in names:
        raw = os.environ.get(name, "").strip()
        if raw:
            return [item.strip() for item in raw.split(",") if item.strip()]
    return []


def get_llm_route_chain(route: str | None = None) -> list[str]:
    """Return the model chain for a semantic Rainevo LLM route.

    The returned provider/model strings are resolved by the existing Hermes
    provider config, so base URLs and keys stay centralized in the model library.
    """
    normalized = (route or "").strip().lower().replace("-", "_")
    if normalized in {"", "default", "legacy"}:
        return list(_FALLBACK_CHAIN)
    if normalized in {_BASIC_COMPILE_ROUTE, "compile", "wiki_basic_compile"}:
        return _env_model_chain(
            "RAINEVO_BASIC_COMPILE_MODEL_CHAIN",
            "WIKI_BASIC_COMPILE_MODEL_CHAIN",
        ) or [_DEFAULT_MODEL, _GLM52_MODEL, _DEEPSEEK_FALLBACK_MODEL]
    if normalized in {_FINAL_COMPILE_ROUTE, "compile_gate", "finality", "judge", "quality_gate"}:
        return _env_model_chain(
            "RAINEVO_FINAL_COMPILE_MODEL_CHAIN",
            "WIKI_FINAL_COMPILE_MODEL_CHAIN",
        ) or [_DEEPSEEK_FALLBACK_MODEL]
    if normalized in {_SENTIMENT_ROUTE, "emotion", "emotion_analysis", "sentiment_analysis"}:
        return _env_model_chain(
            "RAINEVO_SENTIMENT_MODEL_CHAIN",
            "SENTIMENT_MODEL_CHAIN",
        ) or [_DEEPSEEK_FALLBACK_MODEL]
    LOGGER.warning("unknown LLM route %r; using legacy fallback chain", route)
    return list(_FALLBACK_CHAIN)


# Fallback chain: GLM-5-turbo → GLM-5.2 → DeepSeek (last-resort).
# 普通默认三级链：glm-5-turbo 主、glm-5.2 升级 fallback、deepseek 兜底。
# OpenRouter free models all produce English output — excluded from Chinese wiki compilation.
# Do not include wiki-local here; local 27B is limited to explicit preflight/draft helpers.
_FALLBACK_CHAIN = _env_fallback_chain() or [
    _DEFAULT_MODEL,           # zai/glm-5-turbo (default primary)
    _GLM52_MODEL,             # zai/glm-5.2 (first fallback)
    _DEEPSEEK_FALLBACK_MODEL, # deepseek/deepseek-v4-flash (last resort)
]


def _try_single_model(
    prompt: str,
    system_prompt: str,
    max_tokens: int,
    temperature: float,
    resolved_model: str,
    timeout: int,
    response_format: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Try one model with retry, returning on first success or permanent error."""
    provider_label, _ = _split_model_endpoint(resolved_model)
    is_loopback_provider = _is_loopback_base_url(_get_openai_compatible_base_url(provider_label))
    delays = _retry_delays()
    last_error = ""
    attempt_count = 0

    for attempt in range(_MAX_RETRIES + 1):
        attempt_count = attempt
        try:
            result = _call_llm_single(
                prompt,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                model=resolved_model,
                timeout=timeout,
                response_format=response_format,
            )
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
            if is_loopback_provider:
                return {
                    "ok": False,
                    "content": "",
                    "error": f"local provider failed; falling back: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                }
            if code not in _RETRIABLE_HTTP_CODES:
                break
            LOGGER.warning("%s transient HTTP %s (attempt %d/%d)",
                           provider_label, code, attempt + 1, _MAX_RETRIES + 1)

        except (urllib.error.URLError, TimeoutError, ConnectionResetError, ConnectionError) as e:
            if _is_compile_job_timeout(e):
                raise TimeoutError(str(e)) from e
            last_error = f"{type(e).__name__}: {e}"
            if is_loopback_provider:
                return {
                    "ok": False,
                    "content": "",
                    "error": f"local provider failed; falling back: {last_error}",
                    "retries": attempt_count,
                    "model": resolved_model,
                }
            LOGGER.warning("%s transient error (attempt %d/%d): %s",
                           provider_label, attempt + 1, _MAX_RETRIES + 1, last_error)

        except Exception as e:
            if _is_compile_job_timeout(e):
                raise TimeoutError(str(e)) from e
            last_error = f"{type(e).__name__}: {e}"
            if _is_retriable_error(e):
                LOGGER.warning("%s transient error (attempt %d/%d): %s",
                               provider_label, attempt + 1, _MAX_RETRIES + 1, last_error)
            else:
                break

        if attempt < _MAX_RETRIES:
            time.sleep(delays[attempt])

    return {"ok": False, "content": "", "error": last_error, "retries": attempt_count, "model": resolved_model}


def call_llm(
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 2048,
    temperature: float = 0.3,
    model: Optional[str] = None,
    timeout: Optional[int] = None,
    route: Optional[str] = None,
    response_format: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Call LLM with fallback chain and transparent retry.

    Flow:
      1. Try the configured fallback chain with retry
      2. For Wiki compile subprocesses, _WIKI_COMPILE_MODEL_CHAIN can override the chain
      3. Returns first success, or last error

    Set model= to override entire chain with single model.

    Returns:
        {"ok": True, "content": "...", "model": "provider/model", "retries": N}
        {"ok": False, "content": "", "error": "...", "retries": N}
    """
    chain = [model] if model else get_llm_route_chain(route)
    request_timeout = int(timeout or _PER_CALL_TIMEOUT)

    for idx, m in enumerate(chain):
        if idx > 0:
            LOGGER.info("falling back to %s", m)
        result = _try_single_model(
            prompt, system_prompt, max_tokens, temperature, m,
            request_timeout, response_format=response_format,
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
