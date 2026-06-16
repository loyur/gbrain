#!/usr/bin/env python3
"""Cross-platform notification helper."""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path


WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
LOG_DIR = WORKSPACE_ROOT / "logs"
NOTIFICATION_LOG = LOG_DIR / "notifications.log"


def _setup_logger() -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("sf.notify")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(NOTIFICATION_LOG, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logger.addHandler(handler)
    logger.propagate = False
    return logger


LOGGER = _setup_logger()
PLATFORM_NAME = platform.system().lower()
SKILL_ROOT = Path(__file__).resolve().parents[1]


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _escape_javascript(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
    )


def _run_attempts(
    attempts: list[tuple[str, list[str], dict[str, str] | None]],
    title: str,
    message: str,
) -> bool:
    last_error = ""
    for engine, command, env in attempts:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        if result.returncode == 0:
            LOGGER.info(
                "[notify] sent engine=%s title=%s message=%s",
                engine,
                title,
                message,
            )
            return True
        last_error = f"{engine}: {(result.stderr or result.stdout).strip()}"
    if last_error:
        LOGGER.error(
            "[notify] failed title=%s message=%s detail=%s",
            title,
            message,
            last_error,
        )
    return False


def _send_macos_notification(title: str, message: str, sound: bool) -> bool:
    sound_clause = ' sound name "Glass"' if sound else ""
    applescript = (
        'tell application "System Events" to '
        f'display notification "{_escape_applescript(message)}" '
        f'with title "{_escape_applescript(title)}"{sound_clause}'
    )
    jxa_options = '{withTitle: "' + _escape_javascript(title) + '"'
    if sound:
        jxa_options += ', soundName: "Glass"'
    jxa_options += "}"
    jxa_script = (
        'var app = Application.currentApplication(); '
        'app.includeStandardAdditions = true; '
        f'app.displayNotification("{_escape_javascript(message)}", {jxa_options});'
    )
    attempts = [
        ("AppleScript", ["osascript", "-e", applescript], None),
        ("JXA", ["osascript", "-l", "JavaScript", "-e", jxa_script], None),
    ]
    return _run_attempts(attempts, title, message)


def _send_windows_notification(title: str, message: str) -> bool:
    attempts: list[tuple[str, list[str], dict[str, str] | None]] = []
    env = {**os.environ, "CODEX_NOTIFY_TITLE": title, "CODEX_NOTIFY_MESSAGE": message}

    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if powershell:
        popup_script = (
            "$wshell = New-Object -ComObject WScript.Shell; "
            "$null = $wshell.Popup($env:CODEX_NOTIFY_MESSAGE, 5, $env:CODEX_NOTIFY_TITLE, 64)"
        )
        attempts.append(
            ("PowerShellPopup", [powershell, "-NoProfile", "-Command", popup_script], env)
        )

    msg_exe = shutil.which("msg") or shutil.which("msg.exe")
    if msg_exe:
        attempts.append(
            ("msg.exe", [msg_exe, "*", f"{title}: {message}"], None)
        )

    if not attempts:
        LOGGER.warning(
            "[notify] no Windows notification backend title=%s message=%s",
            title,
            message,
        )
        return False
    return _run_attempts(attempts, title, message)


def send_notification(title: str, message: str, sound: bool = True) -> bool:
    """Send a desktop notification when supported and always append to notifications.log."""
    title = str(title).strip() or "QMT Auto Trade"
    message = str(message).strip() or "No message"
    try:
        LOGGER.info("[notify] request platform=%s title=%s message=%s", PLATFORM_NAME, title, message)
        if PLATFORM_NAME == "darwin":
            return _send_macos_notification(title, message, sound=sound)
        if PLATFORM_NAME == "windows":
            return _send_windows_notification(title, message)
        LOGGER.warning(
            "[notify] unsupported platform=%s title=%s message=%s",
            PLATFORM_NAME,
            title,
            message,
        )
        return False
    except Exception as exc:
        LOGGER.exception(
            "[notify] exception title=%s message=%s error=%s",
            title,
            message,
            exc,
        )
        return False


def _load_feishu_webhook() -> str:
    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    if webhook:
        return webhook

    try:
        from dotenv import load_dotenv

        env_path = SKILL_ROOT / ".env"
        if env_path.exists():
            load_dotenv(env_path)
            webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    except Exception:
        LOGGER.exception("[notify] failed to load FEISHU_WEBHOOK from .env")
    return webhook


def send_feishu_message(message: str, title: str | None = None) -> bool:
    """Send plain-text content to Feishu webhook."""
    webhook = _load_feishu_webhook()
    body_text = str(message or "").strip()
    title_text = str(title or "").strip()
    if title_text:
        body_text = f"{title_text}\n\n{body_text}" if body_text else title_text

    if not webhook or not body_text:
        LOGGER.warning(
            "[notify] feishu skipped webhook=%s has_body=%s",
            bool(webhook),
            bool(body_text),
        )
        return False

    payload = json.dumps(
        {"msg_type": "text", "content": {"text": body_text}},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8") or "{}"
        parsed = json.loads(raw)
        ok = int(parsed.get("code", 0) or 0) == 0
        if ok:
            LOGGER.info("[notify] feishu sent title=%s", title_text)
            return True
        LOGGER.error("[notify] feishu failed title=%s body=%s", title_text, parsed)
        return False
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        LOGGER.exception("[notify] feishu exception title=%s", title_text)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a desktop notification")
    parser.add_argument("title", help="Notification title")
    parser.add_argument("message", help="Notification message")
    parser.add_argument("--no-sound", action="store_true", help="Disable notification sound")
    args = parser.parse_args()

    ok = send_notification(args.title, args.message, sound=not args.no_sound)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
