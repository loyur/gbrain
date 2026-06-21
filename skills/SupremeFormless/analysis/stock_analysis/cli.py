"""CLI 入口：股票分析报告生成（兼容旧版参数）。"""

import argparse
import sys

from .pipeline import run, run_and_render


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="生成股票分析报告（3 部分析）"
    )
    parser.add_argument("ts_code", type=str, help="股票代码，如 000001.SZ")
    parser.add_argument(
        "--format", choices=["markdown", "html"], default="markdown",
        help="输出格式（默认 markdown）"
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
        help="收件人邮箱（与 --email 配合）"
    )
    return parser


def main(argv: Optional[list] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    report = run(args.ts_code)
    result = run_and_render(args.ts_code, args.format)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(result)
        print(f"报告已写入 {args.output}")
    else:
        print(result)

    if args.email:
        from .mail_sender import send_report  # type: ignore[import-untyped]
        send_report(result, args.to or args.email, args.ts_code)

    return 0


if __name__ == "__main__":
    sys.exit(main())
