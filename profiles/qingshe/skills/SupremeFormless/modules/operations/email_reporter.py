from __future__ import annotations

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

try:
    from .markdown_email import markdown_to_email_html
except ImportError:
    from modules.operations.markdown_email import markdown_to_email_html


def send_email(
    subject: str,
    body: str,
    html_body: str | None = None,
    to_addresses: list[str] | None = None,
    from_address: str | None = None,
    smtp_host: str = "smtp.gmail.com",
    smtp_port: int = 587,
    smtp_user: str | None = None,
    smtp_password: str | None = None,
) -> bool:
    """Send an email via SMTP with TLS.

    Credentials are resolved from params > environment variables.
    Environment variables: DAYIN_SMTP_USER, DAYIN_SMTP_PASSWORD, DAYIN_REPORT_EMAIL.
    """
    smtp_user = smtp_user or os.environ.get('DAYIN_SMTP_USER')
    smtp_password = smtp_password or os.environ.get('DAYIN_SMTP_PASSWORD')
    to_addresses = to_addresses or [os.environ.get('DAYIN_REPORT_EMAIL', '')]
    from_address = from_address or smtp_user
    smtp_host = smtp_host or os.environ.get('DAYIN_SMTP_HOST', 'smtp.qq.com')
    smtp_port = smtp_port or int(os.environ.get('DAYIN_SMTP_PORT', '465'))
    smtp_use_ssl = os.environ.get('DAYIN_SMTP_USE_SSL', '1') == '1'

    if not smtp_user or not smtp_password:
        print("❌ SMTP credentials not configured (set DAYIN_SMTP_USER / DAYIN_SMTP_PASSWORD)")
        return False

    if not to_addresses or not to_addresses[0]:
        print("❌ No recipient configured (set DAYIN_REPORT_EMAIL)")
        return False

    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = from_address
        msg['To'] = ', '.join(to_addresses)

        msg.attach(MIMEText(body, 'plain', 'utf-8'))
        html = html_body or markdown_to_email_html(body, title=subject)
        msg.attach(MIMEText(html, 'html', 'utf-8'))

        if smtp_use_ssl:
            with smtplib.SMTP_SSL(smtp_host, smtp_port) as server:
                server.login(smtp_user, smtp_password)
                server.sendmail(from_address, to_addresses, msg.as_string())
        else:
            with smtplib.SMTP(smtp_host, smtp_port) as server:
                server.starttls()
                server.login(smtp_user, smtp_password)
                server.sendmail(from_address, to_addresses, msg.as_string())
        return True
    except Exception as e:
        print(f"❌ Email send failed: {e}")
        return False


def format_report_email(report_text: str, report_date: str = "") -> tuple[str, str]:
    """Format report text as email subject and body.

    Returns (subject, body).
    """
    if not report_date:
        from datetime import datetime
        report_date = datetime.now().strftime('%Y-%m-%d')

    subject = f"SupremeFormless 持仓报告 {report_date}"
    header = f"{'='*50}\nSupremeFormless - 持仓报告 ({report_date})\n{'='*50}\n\n"
    footer = f"\n{'='*50}\n本报告由 SupremeFormless 系统自动生成\n{'='*50}"
    body = header + report_text + footer
    return subject, body


def format_html_report(report_text: str, report_date: str = "") -> str:
    """Convert Markdown report text to styled HTML."""
    if not report_date:
        from datetime import datetime
        report_date = datetime.now().strftime('%Y-%m-%d')

    subject = f"SupremeFormless 持仓报告 {report_date}"
    return markdown_to_email_html(report_text, title=subject)


def send_daily_report(report_text: str, report_date: str = "") -> bool:
    """Convenience: format and send a daily report in one call."""
    subject, body = format_report_email(report_text, report_date)
    html = format_html_report(report_text, report_date)
    return send_email(subject, body, html_body=html)
