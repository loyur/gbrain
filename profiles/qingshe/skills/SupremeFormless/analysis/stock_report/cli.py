#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CLI 入口：个股多维分析报告。

用法:
    python cli.py 300724.SZ
    python cli.py 300724                        # 自动补齐后缀
    python cli.py 600519.SH --format html --output /tmp/600519.html
    python cli.py 002600 --email --to user@example.com
    python cli.py 300724 --format markdown --output /tmp/report.md

输出格式: text (默认) / html / markdown
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

# ── 路径引导 ──────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parents[2]
for _p in (PROJECT_ROOT, PROJECT_ROOT.parent, PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="个股多维分析 — 输出结构化研究报告",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
示例:
  python cli.py 300724                        # 输出 Markdown 到 stdout
  python cli.py 600519 --format html --output /tmp/600519.html
  python cli.py 002600 --email --subject "个股研报" --to user@example.com
""",
    )
    parser.add_argument("ts_code", help="股票代码或股票名称，例如 300724.SZ、600519、宁德时代")
    parser.add_argument("--no-color", action="store_true", help="禁用颜色标注（默认自动）")

    # ── 输出控制 ──
    fmt_group = parser.add_argument_group("输出控制")
    fmt_group.add_argument(
        "--format",
        choices=["text", "html", "markdown"],
        default="text",
        help="输出格式: text=Markdown到stdout, html=HTML, markdown=Markdown到文件 (默认: text)",
    )
    fmt_group.add_argument(
        "--output", "-o",
        default=None,
        help="输出文件路径（配合 --format html/markdown 使用）",
    )

    # ── 邮件控制 ──
    email_group = parser.add_argument_group("邮件发送")
    email_group.add_argument(
        "--email",
        action="store_true",
        help="发送邮件（使用 SMTP 配置）",
    )
    email_group.add_argument(
        "--subject",
        default=None,
        help="邮件主题（默认从报告内容提取）",
    )
    email_group.add_argument(
        "--to",
        action="append",
        default=[],
        help="收件人地址（可多次指定，追加到配置收件人）",
    )
    email_group.add_argument(
        "--smtp-config",
        default=None,
        help="SMTP 配置文件路径（默认 ~/.hermes/smtp.json）",
    )

    return parser.parse_args()


def resolve_stock_target(value: str) -> str:
    """Resolve stock name/symbol to ts_code when possible."""
    target = (value or "").strip()
    if not target:
        return target
    upper = target.upper()
    if "." in upper:
        return upper
    if upper.isdigit() and len(upper) == 6:
        return upper

    try:
        import psycopg
        from psycopg.rows import dict_row
        from skills.SupremeFormless.core.settings import get_db_url

        with psycopg.connect(get_db_url(), row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ts_code
                    FROM public.stock_basic
                    WHERE name = %s OR symbol = %s OR ts_code = %s
                    ORDER BY
                        CASE WHEN name = %s THEN 0 ELSE 1 END,
                        ts_code
                    LIMIT 1
                    """,
                    (target, target, upper, target),
                )
                row = cur.fetchone()
                if row and row.get("ts_code"):
                    return str(row["ts_code"])
    except Exception:
        pass
    return target


def main() -> int:
    args = parse_args()
    from analysis.stock_report.reporter import main_analyze

    report_md = main_analyze(resolve_stock_target(args.ts_code))

    # ── 确定输出格式 ──
    output_format = args.format

    if output_format == "html":
        from analysis.stock_report.html_renderer import markdown_to_stock_html
        output_content = markdown_to_stock_html(report_md)
    else:
        # text 和 markdown 都输出 Markdown 原文
        output_content = report_md

    # ── 写入文件或 stdout ──
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output_content, encoding="utf-8")
        print(f"✅ 报告已保存: {output_path} ({len(output_content)} bytes)")
    elif output_format != "text":
        # html/markdown 格式未指定 --output 时也写到 stdout
        print(output_content)
    else:
        # 默认 text 模式打印 Markdown
        print(output_content)

    # ── 发送邮件 ──
    if args.email:
        from analysis.stock_report.mail_sender import send_stock_report_email

        success = send_stock_report_email(
            markdown_report=report_md,
            subject=args.subject,
            to=args.to if args.to else None,
            smtp_config_path=args.smtp_config,
        )
        if success:
            print("✅ 邮件发送成功")
        else:
            print("❌ 邮件发送失败")
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
