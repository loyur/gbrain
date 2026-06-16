# -*- coding: utf-8 -*-
"""个股研报专用 HTML 渲染器。

将 Markdown 研报转换为带有专用样式的 HTML 页面，适用于邮件发送或浏览器预览。
"""

from __future__ import annotations

import re
from html import escape


# ── 个股研报专用 CSS ──────────────────────────────────

STOCK_REPORT_CSS = """
/* ── 基础布局 ── */
body {
  margin: 0;
  padding: 0;
  background: #eef2f6;
  color: #1f2937;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Microsoft YaHei", "Noto Sans SC", sans-serif;
  line-height: 1.72;
  font-size: 15px;
}

.email-preheader {
  display: none;
  max-height: 0;
  overflow: hidden;
  opacity: 0;
  color: transparent;
}

.report-shell {
  width: 100%;
  padding: 28px 12px;
  box-sizing: border-box;
}

.report-container {
  max-width: 920px;
  margin: 0 auto;
  background: #ffffff;
  border: 1px solid #dbe3ea;
  border-radius: 10px;
  box-shadow: 0 10px 30px rgba(15, 23, 42, .08);
  overflow: hidden;
}

/* ── 头部 ── */
.report-header {
  background: #14324a;
  color: #ffffff;
  padding: 30px 38px 26px;
  border-bottom: 4px solid #c9972b;
}
.report-header h1 {
  margin: 0;
  font-size: 25px;
  font-weight: 700;
  color: #fff;
  border: none;
  padding: 0;
  letter-spacing: 0;
}
.header-topline {
  margin: 0 0 10px;
  font-size: 12px;
  color: #cbd5e1;
  letter-spacing: 0;
}
.header-meta {
  margin-top: 18px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.meta-chip {
  display: inline-block;
  padding: 5px 10px;
  border: 1px solid rgba(255, 255, 255, .22);
  border-radius: 999px;
  font-size: 12px;
  color: #e2e8f0;
  background: rgba(255, 255, 255, .08);
}

/* ── 评级标签 ── */
.rating-badge {
  display: inline-block;
  padding: 6px 14px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0;
}
.rating-strong-buy  { background: #dcfce7; color: #14532d; }
.rating-buy         { background: #d1fae5; color: #064e3b; }
.rating-neutral     { background: #fef3c7; color: #78350f; }
.rating-avoid       { background: #fee2e2; color: #7f1d1d; }
.rating-unknown     { background: #e5e7eb; color: #374151; }

/* ── 正文 ── */
.report-body {
  padding: 30px 38px 38px;
}

/* ── 标题 ── */
h1, h2, h3, h4 {
  color: #14324a;
  line-height: 1.4;
  letter-spacing: 0;
}
h1 { font-size: 23px; border-bottom: 3px solid #c9972b; padding-bottom: 10px; margin-top: 34px; }
h2 {
  font-size: 19px;
  border-left: 4px solid #c9972b;
  border-bottom: 1px solid #e5e7eb;
  padding: 4px 0 8px 12px;
  margin-top: 34px;
}
h3 { font-size: 16px; margin-top: 24px; color: #25445c; }
h4 { font-size: 15px; margin-top: 20px; }
p {
  margin: 10px 0;
}

/* ── 表格 ── */
table {
  width: 100%;
  border-collapse: collapse;
  margin: 16px 0;
  font-size: 14px;
  table-layout: auto;
}
th, td {
  border: 1px solid #d8dee6;
  padding: 9px 12px;
  text-align: left;
  vertical-align: top;
  word-break: break-word;
}
th {
  background: #f3f6f8;
  color: #14324a;
  font-weight: 700;
  white-space: nowrap;
}
tr:nth-child(even) td {
  background: #fbfcfd;
}
td strong {
  color: #111827;
}

/* ── 引用块 ── */
blockquote {
  margin: 16px 0;
  padding: 12px 18px;
  color: #4b5563;
  border-left: 4px solid #c9972b;
  background: #fff8e6;
  border-radius: 0 6px 6px 0;
  font-size: 14px;
}
blockquote p {
  margin: 0;
}

/* ── 列表 ── */
ul, ol {
  padding-left: 22px;
  margin-top: 8px;
  margin-bottom: 12px;
}
li {
  margin-bottom: 5px;
}

/* ── 行内元素 ── */
strong {
  color: #111827;
}
code {
  padding: 2px 6px;
  background: #f3f4f6;
  border-radius: 4px;
  font-family: "SFMono-Regular", Consolas, monospace;
  font-size: 13px;
}
pre {
  overflow-x: auto;
  padding: 14px;
  background: #f9fafb;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  font-size: 13px;
}
a {
  color: #0f5f9f;
  text-decoration: none;
}
a:hover {
  text-decoration: underline;
}

/* ── 水平线 ── */
hr {
  border: none;
  border-top: 2px solid #e5e7eb;
  margin: 28px 0;
}

/* ── 情景标签（悲观/基准/乐观）── */
.scenario-label {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 4px;
  font-size: 13px;
  font-weight: 600;
}

/* ── 风险标签 ── */
.risk-high   { color: #dc2626; font-weight: 700; }
.risk-mid    { color: #d97706; font-weight: 600; }
.risk-low    { color: #16a34a; font-weight: 600; }

/* ── 免责声明 ── */
.disclaimer {
  margin-top: 32px;
  padding: 16px 20px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 8px;
  font-size: 13px;
  color: #92400e;
}

/* ── 页脚 ── */
.report-footer {
  padding: 16px 38px 24px;
  font-size: 12px;
  color: #9ca3af;
  text-align: center;
  border-top: 1px solid #e5e7eb;
}

@media only screen and (max-width: 640px) {
  .report-shell {
    padding: 0;
  }
  .report-container {
    border-radius: 0;
    border-left: 0;
    border-right: 0;
  }
  .report-header,
  .report-body,
  .report-footer {
    padding-left: 18px;
    padding-right: 18px;
  }
  .report-header h1 {
    font-size: 21px;
  }
  h2 {
    font-size: 17px;
  }
  table {
    font-size: 13px;
  }
  th, td {
    padding: 8px;
  }
}
"""

_H1_RE = re.compile(r"^\s*#\s+(.+?)\s*$", re.MULTILINE)
_REPORT_DATE_RE = re.compile(r"报告日期\*\*:?\s*([^>\n]+)")
_SCORE_RE = re.compile(r"综合评分\s*([0-9]+)\s*/\s*100")


def _extract_title_from_md(md: str) -> str:
    """从 Markdown 中提取第一个 h1 标题文本。"""
    match = _H1_RE.search(md)
    if match:
        return match.group(1).strip()
    return "个股研究报告"


def _strip_first_h1(md: str) -> str:
    """邮件头部已经渲染标题，正文去掉第一个 H1 避免重复。"""
    return _H1_RE.sub("", md, count=1).lstrip()


def _extract_report_date(md: str) -> str:
    match = _REPORT_DATE_RE.search(md)
    return match.group(1).strip() if match else ""


def _extract_rating_info(md: str) -> tuple[str, str]:
    """从 Markdown 摘要区提取评级文本和综合评分。"""
    for line in md.splitlines():
        if "评级" not in line:
            continue
        rating = ""
        for candidate in ("Strong Buy", "Buy", "Neutral", "Avoid"):
            if candidate in line:
                rating = candidate
                break
        score_match = _SCORE_RE.search(line)
        if rating or score_match:
            return rating, score_match.group(1) if score_match else ""
    return "", ""


def _rating_class(rating: str) -> str:
    value = rating.lower().replace(" ", "-")
    if value in {"strong-buy", "buy", "neutral", "avoid"}:
        return f"rating-{value}"
    return "rating-unknown"


def _render_header(md: str, safe_title: str) -> str:
    report_date = escape(_extract_report_date(md))
    rating, score = _extract_rating_info(md)
    rating_text = escape(f"{rating} · {score}/100" if rating and score else "评级待确认")
    rating_class = _rating_class(rating)
    date_chip = f'<span class="meta-chip">报告日期 {report_date}</span>' if report_date else ""
    source_label = "公开数据 + Finance Wiki" if "Finance Wiki" in md else "公开数据模型"
    return f"""<div class="report-header">
  <p class="header-topline">SupremeFormless 个股研究报告</p>
  <h1>{safe_title}</h1>
  <div class="header-meta">
    <span class="rating-badge {rating_class}">{rating_text}</span>
    {date_chip}
    <span class="meta-chip">{source_label}</span>
  </div>
</div>"""


def markdown_to_stock_html(md: str, title: str | None = None) -> str:
    """将 Markdown 研报渲染为带有专用样式的 HTML。

    Args:
        md: Markdown 格式研报文本。
        title: 可选页面标题，默认从 Markdown 提取。

    Returns:
        完整 HTML 字符串。
    """
    try:
        from markdown_it import MarkdownIt

        renderer = MarkdownIt("commonmark", {"html": False}).enable("table")
        rendered_body = renderer.render(_strip_first_h1(md))
    except ImportError:
        # Fallback: minimal HTML escaping
        rendered_body = "<pre>" + escape(_strip_first_h1(md)) + "</pre>"

    safe_title = escape(title or _extract_title_from_md(md))
    header_html = _render_header(md, safe_title)
    preheader = escape(f"{safe_title} - 个股研究报告")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title>
<style>
{STOCK_REPORT_CSS}
</style>
</head>
<body>
<div class="email-preheader">{preheader}</div>
<div class="report-shell">
<div class="report-container">
{header_html}
<div class="report-body">
{rendered_body}
</div>
</div>
</div>
</body>
</html>"""
