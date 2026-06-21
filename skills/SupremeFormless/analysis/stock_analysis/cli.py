"""CLI 入口：股票分析报告生成（兼容旧版参数）。"""

import argparse
import sys
import logging
from typing import Optional

from .pipeline import run, run_and_render

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="生成股票分析报告（3 部分析）"
    )
    parser.add_argument("ts_code", type=str, help="股票代码，如 000001.SZ")
    parser.add_argument(
        "--format", choices=["markdown", "html", "text"], default="markdown",
        help="输出格式：markdown（纯文本 Markdown）、html（渲染页）、text（stdout 纯文本）"
    )
    parser.add_argument(
        "--output", "-o", type=str, default=None,
        help="输出文件路径（默认 stdout）"
    )
    parser.add_argument(
        "--email", action="store_true",
        help="通过邮件发送报告"
    )
    parser.add_argument(
        "--to", type=str, default=None,
        help="收件人邮箱（与 --email 配合，多人用逗号分隔）"
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="启用详细日志"
    )
    return parser


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    # 决定输出格式
    # text → 直接打印到 stdout（纯文本 Markdown）
    # markdown → 默认，同 text 但语义为可存文件
    # html → 渲染为 HTML
    effective_format = args.format
    if args.format == "text":
        effective_format = "markdown"

    # 执行 pipeline
    try:
        result = run_and_render(args.ts_code, effective_format)
    except Exception as e:
        logger.error(f"分析执行失败: {e}")
        return 1

    # 输出到文件或 stdout
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(result)
        print(f"报告已写入 {args.output}", file=sys.stderr)
    else:
        print(result)

    # 邮件发送
    if args.email:
        to_list = [addr.strip() for addr in args.to.split(",")] if args.to else None
        try:
            from .mail_sender import send_stock_report_email
            # 需要先拿到纯 Markdown 版本用于邮件
            md_result = run_and_render(args.ts_code, "markdown")
            success = send_stock_report_email(
                markdown_report=md_result,
                subject=f"{args.ts_code} 个股分析报告",
                to=to_list,
            )
            if success:
                print("邮件发送成功", file=sys.stderr)
            else:
                print("邮件发送失败，请检查 SMTP 配置", file=sys.stderr)
                return 1
        except Exception as e:
            logger.error(f"邮件发送失败: {e}")
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
