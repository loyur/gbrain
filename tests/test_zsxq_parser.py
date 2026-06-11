"""
回归测试：zsxq_api_crawler 的 _html_to_text / _content_hash / _canonical_text
"""
import hashlib
import re
import html
import sys
import os
import pytest

# ---------------------------------------------------------------------------
# 把项目根目录加入 sys.path，确保能 import 模块
# ---------------------------------------------------------------------------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from skills.SupremeFormless.data.crawlers.zsxq_api_crawler import ZsxqImporter

# ============================= _html_to_text =============================


class TestHtmlToText:
    """_html_to_text 静态方法测试"""

    def test_e_tag_web_title(self):
        """<e type="web" title="#测试话题#"/> → '#测试话题#'"""
        raw = '<e type="web" title="#测试话题#"/>'
        assert ZsxqImporter._html_to_text(raw) == "#测试话题#"

    def test_e_tag_html_entities(self):
        """<e title="中文 &amp; English" /> → '中文 & English'"""
        raw = '<e title="中文 &amp; English" />'
        assert ZsxqImporter._html_to_text(raw) == "中文 & English"

    def test_e_tag_single_quote(self):
        """单引号属性 <e title='单引号' /> → '单引号'"""
        raw = "<e title='单引号' />"
        assert ZsxqImporter._html_to_text(raw) == "单引号"

    def test_plain_html_paragraph(self):
        """普通 HTML <p>正文</p> → '正文'"""
        assert ZsxqImporter._html_to_text("<p>正文</p>") == "正文"

    def test_br_tags_to_newline(self):
        """<br> 系列标签应转为换行"""
        assert ZsxqImporter._html_to_text("a<br>b<br/>c<br />d") == "a\nb\nc\nd"

    def test_mixed_content(self):
        """混合 e 标签 + 普通 HTML"""
        raw = '<e type="web" title="#话题#"/><p>正文内容</p>'
        assert ZsxqImporter._html_to_text(raw) == "#话题#正文内容"

    def test_nbsp_replaced(self):
        """\\xa0（&nbsp; 实体）应替换为空格"""
        raw = "hello\xa0world"
        assert ZsxqImporter._html_to_text(raw) == "hello world"

    def test_empty_string(self):
        assert ZsxqImporter._html_to_text("") == ""


# ============================= _content_hash =============================


class TestContentHash:
    """_content_hash 类方法测试"""

    def _hash(self, title: str, content: str) -> str:
        return ZsxqImporter._content_hash(title, content)

    def test_case_insensitive(self):
        """大小写差异应产生相同 hash"""
        h1 = self._hash("Hello", "World")
        h2 = self._hash("hello", "world")
        assert h1 == h2

    def test_whitespace_insensitive(self):
        """空白差异应产生相同 hash"""
        h1 = self._hash(" Hello ", " World ")
        h2 = self._hash("Hello", "World")
        assert h1 == h2

    def test_same_content_same_hash(self):
        """相同内容必须产生相同 hash"""
        h1 = self._hash("标题", "内容")
        h2 = self._hash("标题", "内容")
        assert h1 == h2

    def test_different_content_different_hash(self):
        """不同内容产生不同 hash"""
        h1 = self._hash("A", "B")
        h2 = self._hash("A", "C")
        assert h1 != h2

    def test_none_values(self):
        """None 输入不应崩溃"""
        h = self._hash(None, None)
        assert isinstance(h, str) and len(h) == 32

    def test_multi_whitespace_normalization(self):
        """多个连续空白应等价于单个空白（在 canonical 里被完全消除）"""
        h1 = self._hash("a  b", "c\nd")
        h2 = self._hash("ab", "cd")
        assert h1 == h2

    def test_tab_newline_equivalence(self):
        """tab 与换行等价于空格消除"""
        h1 = self._hash("a\tb", "c\n\nd")
        h2 = self._hash("ab", "cd")
        assert h1 == h2


# ============================= _canonical_text =============================


class TestCanonicalText:
    """_canonical_text 辅助方法测试"""

    def test_lowercase(self):
        assert ZsxqImporter._canonical_text("AbC") == "abc"

    def test_strip_whitespace(self):
        assert ZsxqImporter._canonical_text(" a b ") == "ab"

    def test_none(self):
        assert ZsxqImporter._canonical_text(None) == ""


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
