#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""报告通道输出脚本。"""

from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
import urllib.request
import urllib.error
from email.message import EmailMessage
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKILLS_ROOT = PROJECT_ROOT.parent
WORKSPACE_ROOT = SKILLS_ROOT.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(SKILLS_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILLS_ROOT))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.settings import ensure_project_paths, get_setting, load_project_env
from modules.operations.markdown_email import markdown_to_email_html

ensure_project_paths()


def _build_content(args: argparse.Namespace) -> str:
    if args.content is not None:
        return args.content

    if not args.file:
        raise ValueError('必须提供 --file 或 --content 其中之一')

    report_path = Path(args.file).expanduser().resolve()
    if not report_path.exists():
        raise FileNotFoundError(f'报告文件不存在: {report_path}')
    return report_path.read_text(encoding='utf-8')


def _send_email(subject: str, content: str) -> None:
    load_project_env()

    smtp_host = get_setting('SMTP_HOST').strip()
    smtp_port = int(get_setting('SMTP_PORT', '465').strip() or '465')
    smtp_use_ssl = get_setting('SMTP_USE_SSL', '1').strip() == '1'
    smtp_user = get_setting('SMTP_USER').strip()
    smtp_pass = get_setting('SMTP_PASSWD').strip() or get_setting('SMTP_PASS').strip()
    smtp_from = get_setting('SMTP_FROM').strip() or get_setting('REPORT_EMAIL_FROM').strip() or smtp_user
    smtp_to = get_setting('REPORT_EMAIL_TO').strip()

    missing = [
        name
        for name, value in {
            'SMTP_HOST': smtp_host,
            'SMTP_PORT': str(smtp_port),
            'SMTP_USER': smtp_user,
            'SMTP_PASSWD/SMTP_PASS': smtp_pass,
            'SMTP_FROM/REPORT_EMAIL_FROM': smtp_from,
            'REPORT_EMAIL_TO': smtp_to,
        }.items()
        if not value
    ]
    if missing:
        raise ValueError(f'SMTP 配置缺失: {", ".join(missing)}')

    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = smtp_from
    message['To'] = smtp_to
    message.set_content(content, subtype='plain', charset='utf-8')
    message.add_alternative(
        markdown_to_email_html(content, title=subject),
        subtype='html',
        charset='utf-8',
    )

    smtp_cls = smtplib.SMTP_SSL if smtp_use_ssl else smtplib.SMTP
    with smtp_cls(smtp_host, smtp_port, timeout=30) as server:
        if not smtp_use_ssl:
            server.starttls()
        server.login(smtp_user, smtp_pass)
        server.send_message(message)


def main() -> int:
    parser = argparse.ArgumentParser(description='📮 报告输出工具')
    parser.add_argument('--channel', required=True, choices=['email', 'feishu'], help='输出通道')
    parser.add_argument('--file', help='报告文件路径')
    parser.add_argument('--content', help='报告正文内容；提供后将忽略 --file')
    parser.add_argument('--subject', required=True, help='报告主题')
    args = parser.parse_args()

    try:
        content = _build_content(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f'❌ {exc}')
        return 1

    if args.channel == 'email':
        try:
            _send_email(args.subject, content)
        except Exception as exc:
            print(f'❌ 邮件发送失败: {type(exc).__name__}: {exc}', file=sys.stderr)
            return 1
        print('✅ 邮件发送完成')
        return 0

    load_project_env()
    webhook_url = os.environ.get('FEISHU_WEBHOOK', '').strip()
    if not webhook_url:
        print('❌ 环境变量 FEISHU_WEBHOOK 未设置')
        return 1

    payload = json.dumps({
        'msg_type': 'text',
        'content': {'text': content},
    }, ensure_ascii=False).encode('utf-8')

    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={'Content-Type': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode('utf-8'))
            if body.get('code', 0) != 0:
                print(f'❌ 飞书返回错误: {body.get("msg", "未知错误")}')
                return 1
    except urllib.error.URLError as exc:
        print(f'❌ 飞书发送失败: {exc}')
        return 1

    print('✅ 飞书发送完成')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
