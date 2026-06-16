# -*- coding: utf-8 -*-
"""个股研报邮件发送模块。

复用 daily_a_share_review.py 的 SMTP 发送逻辑，支持 plain text fallback。
配置来源优先级：参数 > 环境变量 > ~/.hermes/smtp.json。

环境变量：
  SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASSWD / SMTP_FROM
  REPORT_EMAIL_FROM / REPORT_EMAIL_TO
"""

from __future__ import annotations

import json
import logging
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from .html_renderer import markdown_to_stock_html

logger = logging.getLogger(__name__)


# ── 配置加载 ──────────────────────────────────────────

def load_smtp_config(config_path: str | None = None) -> dict[str, Any]:
    """加载 SMTP 配置。

    优先级：显式 config_path > ~/.hermes/smtp.json。
    """
    if config_path:
        p = Path(config_path)
    else:
        p = Path.home() / ".hermes" / "smtp.json"

    if p.exists():
        try:
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"读取 SMTP 配置失败({p}): {e}")

    # Fallback: 从环境变量构建
    cfg: dict[str, Any] = {}
    host = os.environ.get("SMTP_HOST")
    if host:
        cfg["host"] = host
        cfg["port"] = int(os.environ.get("SMTP_PORT", "465"))
        cfg["user"] = os.environ.get("SMTP_USER", "")
        cfg["password"] = os.environ.get("SMTP_PASSWD", os.environ.get("SMTP_PASS", ""))
        cfg["from_addr"] = os.environ.get("SMTP_FROM") or os.environ.get("REPORT_EMAIL_FROM") or cfg["user"]
        to_raw = os.environ.get("REPORT_EMAIL_TO", "")
        cfg["to"] = [addr.strip() for addr in to_raw.split(",") if addr.strip()]
        cfg["use_ssl"] = cfg.get("port", 465) == 465
    return cfg


def _resolve_recipients(cfg: dict[str, Any], extra_to: list[str] | None = None) -> list[str]:
    """合并配置收件人和额外收件人。"""
    base = cfg.get("to") or []
    if isinstance(base, str):
        base = [p.strip() for p in base.split(",") if p.strip()]
    result = list(base)
    if extra_to:
        for addr in extra_to:
            if addr not in result:
                result.append(addr)
    return result


# ── 邮件发送 ──────────────────────────────────────────

def send_stock_report_email(
    markdown_report: str,
    subject: str | None = None,
    to: list[str] | None = None,
    smtp_config_path: str | None = None,
) -> bool:
    """发送个股研报邮件（plain text + HTML alternative）。

    Args:
        markdown_report: Markdown 格式研报。
        subject: 邮件主题，默认从报告内容提取。
        to: 额外收件人列表。
        smtp_config_path: SMTP 配置文件路径。

    Returns:
        True 表示发送成功。
    """
    cfg = load_smtp_config(smtp_config_path)
    if not cfg:
        logger.error("SMTP 配置为空，无法发送邮件")
        return False

    host = cfg.get("host", "")
    port = int(cfg.get("port", 465))
    use_ssl = bool(cfg.get("use_ssl", port == 465))
    smtp_user = cfg.get("user", "")
    smtp_password = cfg.get("password", "")
    from_addr = cfg.get("from_addr") or smtp_user
    from_name = cfg.get("from_name", "SupremeFormless 研报")

    recipients = _resolve_recipients(cfg, to)
    if not recipients:
        logger.error("无收件人配置，无法发送邮件")
        return False

    if not smtp_user or not smtp_password:
        logger.error("SMTP 用户名或密码为空，无法发送邮件")
        return False

    # 提取主题
    if not subject:
        for line in markdown_report.splitlines():
            line_s = line.strip()
            if line_s.startswith("# ") and not line_s.startswith("## "):
                subject = line_s[2:].strip()
                break
        subject = subject or "个股研究报告"

    # 渲染 HTML
    html_body = markdown_to_stock_html(markdown_report)

    # 构建邮件
    sender = f"{from_name} <{from_addr}>"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(markdown_report, subtype="plain", charset="utf-8")
    message.add_alternative(html_body, subtype="html", charset="utf-8")

    # 发送
    try:
        smtp_class = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
        with smtp_class(host, port, timeout=30) as server:
            if not use_ssl:
                server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(message)
        logger.info(f"邮件已发送至 {', '.join(recipients)}")
        return True
    except Exception as e:
        logger.error(f"邮件发送失败: {e}")
        return False
