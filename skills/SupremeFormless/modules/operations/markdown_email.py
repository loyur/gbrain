from __future__ import annotations

from html import escape


EMAIL_HTML_STYLE = """
body {
  margin: 0;
  padding: 24px;
  background: #f6f8fa;
  color: #24292f;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
    "Microsoft YaHei", sans-serif;
  line-height: 1.6;
}
.report {
  max-width: 960px;
  margin: 0 auto;
  padding: 24px;
  background: #ffffff;
  border: 1px solid #d8dee4;
}
h1,
h2,
h3 {
  color: #0f4c81;
  line-height: 1.3;
}
h1 {
  border-bottom: 2px solid #0f4c81;
  padding-bottom: 8px;
}
h2 {
  border-bottom: 1px solid #d8dee4;
  padding-bottom: 6px;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 16px 0;
  font-size: 14px;
}
th,
td {
  border: 1px solid #d0d7de;
  padding: 8px 10px;
  text-align: left;
  vertical-align: top;
}
th {
  background: #eaf3ff;
  color: #0f4c81;
  font-weight: 700;
}
tr:nth-child(even) td {
  background: #f6f8fa;
}
strong {
  color: #111827;
}
ul,
ol {
  padding-left: 24px;
}
blockquote {
  margin: 12px 0;
  padding: 8px 16px;
  color: #57606a;
  border-left: 4px solid #d0d7de;
  background: #f6f8fa;
}
code {
  padding: 2px 4px;
  background: #f6f8fa;
  border-radius: 4px;
  font-family: "SFMono-Regular", Consolas, monospace;
}
pre {
  overflow-x: auto;
  padding: 12px;
  background: #f6f8fa;
  border: 1px solid #d0d7de;
}
a {
  color: #0969da;
}
"""


def markdown_to_email_html(markdown_text: str, title: str = "") -> str:
    """Render Markdown report text into a styled HTML email body."""
    from markdown_it import MarkdownIt

    renderer = MarkdownIt('commonmark', {'html': False}).enable('table')
    rendered_body = renderer.render(markdown_text)
    safe_title = escape(title or 'SupremeFormless Report')

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{safe_title}</title>
<style>
{EMAIL_HTML_STYLE}
</style>
</head>
<body>
<main class="report">
{rendered_body}
</main>
</body>
</html>"""
