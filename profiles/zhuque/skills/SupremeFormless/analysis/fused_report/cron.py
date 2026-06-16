"""cron.py — cron installation guidance for the 21:00 fused report.

This module provides the cron spec, the shell command line, and a helper
that prints human-readable installation instructions.  It does **not**
automatically modify crontab — the user must install it manually.
"""

from __future__ import annotations

from pathlib import Path

# ── constants ────────────────────────────────────────────────────────────────

CRON_SPEC = "0 21 * * 1-5"

PROJECT_DIR = Path(__file__).resolve().parents[2]  # skills/SupremeFormless

CRON_SHELL_COMMAND = (
    f"cd {PROJECT_DIR} && venv/bin/python -m skills.SupremeFormless.analysis.fused_report.daily_21 --send"
)


def install_cron_instructions() -> str:
    """Return human-readable crontab installation instructions."""
    return _build_instructions()


def _build_instructions() -> str:
    return f"""# ── SupremeFormless 21:00 融合报告 Cron ──────────────────────────────

## Cron 设定

```
{CRON_SPEC} {CRON_SHELL_COMMAND}
```

## 手动安装

在终端执行：

```bash
(crontab -l 2>/dev/null; \\
 echo "{CRON_SPEC} {CRON_SHELL_COMMAND}") | crontab -
```

## 日志

日志会输出到 `{PROJECT_DIR}/logs/cron/` 目录（需确保目录存在）：

```bash
mkdir -p {PROJECT_DIR}/logs/cron
```

如需将 cron 输出定向到日志文件，将 cron entry 改为：

```
{CRON_SPEC} {CRON_SHELL_COMMAND} >> {PROJECT_DIR}/logs/cron/fused_report_21.log 2>&1
```

## 验证

```bash
crontab -l | grep fused_report
```

## 移除

```bash
crontab -l | grep -v fused_report | crontab -
```
"""


if __name__ == "__main__":
    print(install_cron_instructions())
