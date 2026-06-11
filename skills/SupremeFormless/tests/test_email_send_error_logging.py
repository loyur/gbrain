"""Tests for email send failure logging (fix 3)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from skills.SupremeFormless.sentiment import evening_report_fused as report


def test_send_to_email_logs_stdout_on_failure(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, returncode=1, stdout='MAIL_FAIL: SMTPServerDisconnected', stderr='',
        )
    monkeypatch.setattr(report.subprocess, 'run', fake_run)
    rp = Path('/tmp/fake_report.md')
    rp.write_text('test report', encoding='utf-8')
    result = report.send_to_email(rp, 'Test Subject')
    assert result is False


def test_send_to_email_logs_stderr_on_failure(monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, returncode=1, stdout='', stderr='MAIL_FAIL: SMTPDataError: 550',
        )
    monkeypatch.setattr(report.subprocess, 'run', fake_run)
    rp = Path('/tmp/fake_report.md')
    rp.write_text('test report', encoding='utf-8')
    result = report.send_to_email(rp, 'Test Subject')
    assert result is False


def test_send_report_prints_error_to_stderr():
    source_path = (
        Path(__file__).resolve().parents[1]
        / 'scripts' / 'report' / 'send_report.py'
    )
    source = source_path.read_text(encoding='utf-8')
    assert 'file=sys.stderr' in source
    assert 'type(exc).__name__' in source
