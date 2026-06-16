from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover
    yaml = None


_ENV_PREFIX = "WIKI_COMPILE_"
_CONFIG_PATH_ENV = f"{_ENV_PREFIX}CONFIG"


def _discover_workspace_root(start: Path | None = None) -> Path:
    current = (start or Path(__file__)).resolve()
    if current.is_file():
        current = current.parent
    for candidate in [current, *current.parents]:
        if (candidate / ".git").exists() and (candidate / "AGENTS.md").exists():
            return candidate
    return Path.cwd()


def _default_config_path() -> Path:
    return _discover_workspace_root() / "config" / "wiki_compile.json"


def _simple_yaml_load(text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        data[key.strip()] = _coerce_scalar(value.strip())
    return data


def _coerce_scalar(value: str) -> Any:
    cleaned = value.strip().strip('"').strip("'")
    if cleaned.lower() in {"true", "false"}:
        return cleaned.lower() == "true"
    try:
        return int(cleaned)
    except ValueError:
        pass
    try:
        return float(cleaned)
    except ValueError:
        return cleaned


def _load_mapping(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    if suffix == ".json":
        payload = json.loads(text)
    elif suffix in {".yaml", ".yml"}:
        if yaml is not None:
            payload = yaml.safe_load(text) or {}
        else:
            payload = _simple_yaml_load(text)
    else:
        raise ValueError(f"unsupported compile config format: {path.suffix}")
    if not isinstance(payload, dict):
        raise ValueError(f"compile config must be an object: {path}")
    return payload


@dataclass(frozen=True)
class CompileConfig:
    workers: int = 3
    peak_workers: int = 1
    batch_size: int = 4
    peak_start_hour: int = 22
    peak_end_hour: int = 23
    normal_delay: float = 0.5
    peak_delay: float = 5.0
    max_attempts: int = 3
    per_job_timeout_seconds: int = 600
    compiled_max_bytes: int = 500 * 1024
    compiled_size_strategy: str = "passthrough"

    def __post_init__(self) -> None:
        int_constraints = {
            "workers": self.workers,
            "peak_workers": self.peak_workers,
            "batch_size": self.batch_size,
            "max_attempts": self.max_attempts,
        }
        for name, value in int_constraints.items():
            if int(value) < 1:
                raise ValueError(f"{name} must be >= 1")
            object.__setattr__(self, name, int(value))

        for name in ("peak_start_hour", "peak_end_hour"):
            value = int(getattr(self, name))
            if value < 0 or value > 23:
                raise ValueError(f"{name} must be between 0 and 23")
            object.__setattr__(self, name, value)

        for name in ("normal_delay", "peak_delay"):
            value = float(getattr(self, name))
            if value < 0:
                raise ValueError(f"{name} must be >= 0")
            object.__setattr__(self, name, value)

        timeout = int(self.per_job_timeout_seconds)
        if timeout < 0:
            raise ValueError("per_job_timeout_seconds must be >= 0")
        object.__setattr__(self, "per_job_timeout_seconds", timeout)

        compiled_max = int(self.compiled_max_bytes)
        if compiled_max <= 2048:
            raise ValueError("compiled_max_bytes must be > 2048")
        object.__setattr__(self, "compiled_max_bytes", compiled_max)

        strategy = str(self.compiled_size_strategy or "passthrough").strip().lower()
        if strategy not in {"reject", "passthrough"}:
            raise ValueError("compiled_size_strategy must be passthrough or reject")
        object.__setattr__(self, "compiled_size_strategy", strategy)

    @classmethod
    def from_file(cls, path: Path) -> "CompileConfig":
        """Load compile configuration from a YAML or JSON file."""
        payload = _load_mapping(path)
        allowed = {field.name for field in fields(cls)}
        values = {key: value for key, value in payload.items() if key in allowed}
        return cls(**values)

    @classmethod
    def from_env(cls) -> "CompileConfig":
        """Load compile configuration overrides from environment variables."""
        return cls(**cls._env_overrides())

    @classmethod
    def load(cls, config_path: Path | None = None) -> "CompileConfig":
        """Load configuration with precedence: environment > file > defaults."""
        env_path = os.environ.get(_CONFIG_PATH_ENV, "").strip()
        resolved_path = Path(env_path).expanduser() if env_path else config_path
        if resolved_path is None:
            resolved_path = _default_config_path()

        config = cls()
        if resolved_path.exists():
            config = cls.from_file(resolved_path)
        overrides = cls._env_overrides()
        return replace(config, **overrides) if overrides else config

    @classmethod
    def _env_overrides(cls) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for field in fields(cls):
            env_name = f"{_ENV_PREFIX}{field.name.upper()}"
            if env_name in os.environ and os.environ[env_name].strip() != "":
                result[field.name] = _coerce_scalar(os.environ[env_name])
        return result

    def with_overrides(
        self,
        *,
        workers: int | None = None,
        batch_size: int | None = None,
    ) -> "CompileConfig":
        values: dict[str, Any] = {}
        if workers is not None:
            values["workers"] = workers
        if batch_size is not None:
            values["batch_size"] = batch_size
        return replace(self, **values) if values else self

    @property
    def is_peak_hour(self) -> bool:
        """Return whether the current local hour is inside the peak window."""
        current_hour = datetime.now(timezone.utc).astimezone().hour
        start = self.peak_start_hour
        end = self.peak_end_hour
        if start == end:
            return False
        if start < end:
            return start <= current_hour < end
        return current_hour >= start or current_hour < end

    @property
    def active_workers(self) -> int:
        return self.peak_workers if self.is_peak_hour else self.workers

    @property
    def active_delay(self) -> float:
        return self.peak_delay if self.is_peak_hour else self.normal_delay
