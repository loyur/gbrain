"""股票分析流水线：3 部分析（行业概念 → 基本面 → 技术面）。"""

from typing import Optional, List
from datetime import datetime

from .models import StockReport, PartResult


def run(code: str) -> StockReport:
    """执行完整 3 部分析，返回 StockReport。

    依次执行行业概念、基本面、技术面分析，每个 Part 独立降级。
    """
    from .analyzers import industry_concept, stock_fundamental, technical

    parts: List[PartResult] = []

    for analyzer_name, analyzer_fn, phase_title in [
        ("industry_concept", industry_concept.analyze, "## 一、行业概念分析"),
        ("stock_fundamental", stock_fundamental.analyze, "## 二、基本面分析"),
        ("technical", technical.analyze, "## 三、技术分析"),
    ]:
        try:
            result = analyzer_fn(code)
            if isinstance(result, PartResult):
                parts.append(result)
            elif isinstance(result, str):
                # 兼容旧版 analyzer 返回字符串
                parts.append(PartResult(
                    phase=analyzer_name,
                    title=phase_title,
                    markdown=result,
                ))
            else:
                raise TypeError(f"unexpected result type: {type(result)}")
        except Exception as e:
            parts.append(PartResult(
                phase=analyzer_name,
                title=phase_title,
                markdown=f"> ⚠️ 此部分暂时不可用：{e}",
            ))

    return StockReport(
        code=code,
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        parts=parts,
    )


def run_and_render(code: str, output_format: str = "markdown") -> str:
    """执行并渲染为 Markdown 或 HTML。

    Args:
        code: A 股代码，如 600519.SH
        output_format: "markdown" | "html"
            默认 "markdown" 返回纯 Markdown，可存文件或 stdout。
            "html" 渲染为带样式 HTML 页面。
    """
    report = run(code)

    md = f"# {code} 个股分析报告\n\n*生成时间：{report.created_at}*\n\n"
    for p in report.parts:
        if p.title:
            md += p.title + "\n\n"
        md += p.markdown + "\n\n"
    md += _render_footer(report)

    if output_format == "html":
        from .html_renderer import markdown_to_stock_html
        return markdown_to_stock_html(md)
    return md


def _render_footer(report: StockReport) -> str:
    """渲染页脚免责声明。"""
    return (
        "---\n"
        "*免责声明：本报告由 AI 自动生成，仅供参考，不构成投资建议。*\n"
        f"*股票代码：{report.code} | 生成时间：{report.created_at}*\n"
    )
