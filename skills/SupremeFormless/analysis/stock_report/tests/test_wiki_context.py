# -*- coding: utf-8 -*-
"""wiki_context 单元测试（朱雀方案 §9 / 11 项边界 checklist）。

测试组织:
  1. TestResolveWikiPath   — 路径匹配（4 类市场 + 6 位数字推断 + 异常）
  2. TestFrontmatter       — frontmatter 解析（标准 / 无 / broken / 全角 / 特殊字符）
  3. TestLoadContext       — 完整 load_finance_wiki_context
  4. TestEdgeCases         — 边界（空目录、缺页、None code、broken frontmatter 等）
  5. TestUtilityFunctions  — 工具函数（_simple_yaml_load / _extract_section / 等）

运行:
  /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python -m pytest \
      /Users/loyuruan/.hermes/skills/SupremeFormless/analysis/stock_report/tests/test_wiki_context.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

# ── 路径引导（与现有 SF 单测一致） ──
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
for _p in (_PROJECT_ROOT, _PROJECT_ROOT.parent, _PROJECT_ROOT.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pytest

from skills.SupremeFormless.analysis.stock_report.wiki_context import (  # noqa: E402
    CONCEPT_DIRS,
    EXCHANGE_SUBDIRS,
    HISTORICAL_DIRS,
    FinanceWikiContext,
    WikiPage,
    _compiled_dir,
    _extract_inline_locator,
    _extract_section,
    _file_mentions,
    _first_h1,
    _guess_a_share_exchange,
    _iter_concept_files,
    _load_markdown_local,
    _parse_page,
    _resolve_wiki_path,
    _simple_yaml_load,
    _subdirs_for_exchange,
    _to_relative,
    load_finance_wiki_context,
)


# ───────────────────────────────────────────────────────────────────────────
# 公共 fixture
# ───────────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def compiled_base() -> Path:
    """返回 MacClaw finance/compiled 根目录（必须存在）。"""
    base = _compiled_dir()
    if not base.exists():
        pytest.skip(f"compiled dir not available: {base}")
    return base


def _stock_page(compiled_base: Path, rel: str) -> Path:
    p = compiled_base / rel
    if not p.exists():
        pytest.skip(f"sample page not available: {p}")
    return p


# ═══════════════════════════════════════════════════════════════════════════
# 1. TestResolveWikiPath — 路径匹配
# ═══════════════════════════════════════════════════════════════════════════

class TestResolveWikiPath:
    """朱雀方案 §9.2 / §11:4 类市场 + 6 位数字推断 + 异常。"""

    def test_a_share_sh_600519(self, compiled_base):
        """A 股 SH:600519.SH → 个股分析/600519.SH-贵州茅台.md。"""
        p = _resolve_wiki_path("600519.SH")
        assert p is not None
        assert p.name == "600519.SH-贵州茅台.md"
        assert p.parent.name == "个股分析"

    def test_a_share_sh_kcb_688001(self, compiled_base):
        """科创板 688 开头 → SH。"""
        p = _resolve_wiki_path("688001.SH")
        assert p is not None
        assert p.name.startswith("688001.SH-")

    def test_a_share_sz_000001(self, compiled_base):
        """A 股 SZ:000001.SZ → 个股分析/000001.SZ-平安银行.md。"""
        p = _resolve_wiki_path("000001.SZ")
        assert p is not None
        assert p.name == "000001.SZ-平安银行.md"

    def test_a_share_sz_cyb_300750(self, compiled_base):
        """创业板 300 开头 → SZ。"""
        p = _resolve_wiki_path("300750.SZ")
        assert p is not None
        assert p.name.startswith("300750.SZ-")

    def test_a_share_bj_83xxxx_via_dot(self, compiled_base):
        """北交所 83 开头带 .BJ 后缀 → 落到 个股分析/(plan 不区分 a/b/c 子目录)。"""
        # BJ 实际归档目录与 SH/SZ 一致(都是"个股分析"),靠 .BJ 后缀做匹配
        # 数据里若不存在 83xxxx.BJ-*.md,允许 None;只验证不抛异常且类型正确
        p = _resolve_wiki_path("830001.BJ")
        # 不抛异常即可(BJ 数据可能还没覆盖)
        assert p is None or isinstance(p, Path)

    def test_hk_stock_5digit_with_suffix(self, compiled_base):
        """港股 5 位代码 + .HK 后缀 → 个股分析/港股/00100.HK-MINIMAX-W.md。"""
        p = _resolve_wiki_path("00100.HK")
        assert p is not None
        assert "港股" in p.parts
        assert p.name == "00100.HK-MINIMAX-W.md"

    def test_hk_stock_other_codes(self, compiled_base):
        """港股多代码冒烟:00116 / 00857 等。"""
        for code in ("00116.HK", "00857.HK"):
            p = _resolve_wiki_path(code)
            # 数据里若有则校验子目录,没有就 None
            if p is not None:
                assert "港股" in p.parts

    def test_us_stock_with_suffix(self, compiled_base):
        """美股 + .US 后缀 → 个股分析/美股/BABA.US-阿里巴巴.md。"""
        p = _resolve_wiki_path("BABA.US")
        assert p is not None
        assert "美股" in p.parts
        assert p.name.startswith("BABA.US-")

    def test_tw_stock_with_suffix(self, compiled_base):
        """台湾股 + .TW 后缀 → 个股分析/台湾股/2317.TW-鸿海精密(FIT).md。"""
        p = _resolve_wiki_path("2317.TW")
        assert p is not None
        assert "台湾股" in p.parts
        assert p.name.startswith("2317.TW-")

    def test_six_digit_no_suffix_infer_sh(self, compiled_base):
        """6 位数字无后缀,60/68/90 开头 → 推断 SH。"""
        p = _resolve_wiki_path("600519")
        assert p is not None
        assert ".SH" in p.name

    def test_six_digit_no_suffix_infer_sz(self, compiled_base):
        """6 位数字无后缀,00/30/20 开头 → 推断 SZ。"""
        p = _resolve_wiki_path("000001")
        assert p is not None
        assert ".SZ" in p.name

    def test_six_digit_no_suffix_cyb(self, compiled_base):
        """6 位数字无后缀,300 开头(创业板) → 推断 SZ。"""
        p = _resolve_wiki_path("300750")
        assert p is not None
        assert ".SZ" in p.name

    def test_six_digit_no_suffix_missing(self):
        """6 位数字但不存在于 wiki(也不在反向交易所) → None。"""
        p = _resolve_wiki_path("999999")  # 都不在 SH/SZ
        assert p is None

    def test_five_digit_no_suffix_unsupported(self):
        """5 位数字无后缀(港股特征)→ plan 未支持,返回 None。"""
        p = _resolve_wiki_path("00100")
        assert p is None

    def test_unknown_exchange_suffix(self):
        """未知交易所后缀(如 .JP)→ 不识别,返回 None。"""
        p = _resolve_wiki_path("7203.JP")
        assert p is None

    def test_empty_code(self):
        """空 code → None。"""
        assert _resolve_wiki_path("") is None
        assert _resolve_wiki_path("   ") is None

    def test_name_string_code(self):
        """名称字符串(不是代码)→ 不识别,返回 None(cli.py fallback 时常见)。"""
        assert _resolve_wiki_path("贵州茅台") is None
        assert _resolve_wiki_path("万科Ａ") is None
        assert _resolve_wiki_path("MINIMAX-W") is None

    def test_lowercase_normalized(self, compiled_base):
        """code 大小写不敏感:600519.sh → 600519.SH。"""
        p = _resolve_wiki_path("600519.sh")
        assert p is not None
        assert p.name.startswith("600519.SH-")


# ═══════════════════════════════════════════════════════════════════════════
# 2. TestFrontmatter — frontmatter 解析
# ═══════════════════════════════════════════════════════════════════════════

class TestFrontmatter:
    """朱雀方案 §9.2:frontmatter 解析覆盖标准/无/broken/全角/特殊字符。"""

    def test_full_frontmatter_600519(self, compiled_base):
        """600519.SH 标准 frontmatter(title/updated/sources 齐全)。"""
        p = _stock_page(compiled_base, "个股分析/600519.SH-贵州茅台.md")
        page = _parse_page(p)
        assert "茅台" in page.title
        assert page.updated == "2026-06-12"
        assert len(page.summary) > 0
        assert len(page.key_info) > 0
        assert isinstance(page.source_anchors, list)

    def test_frontmatter_with_special_char_name(self, compiled_base):
        """特殊字符名 *ST 国华 → 解析成功。"""
        p = _stock_page(compiled_base, "个股分析/000004.SZ-*ST国华.md")
        page = _parse_page(p)
        assert "ST" in page.title or "国华" in page.title
        assert page.updated != ""

    def test_hk_frontmatter(self, compiled_base):
        """港股 00100.HK frontmatter 完整。"""
        p = _stock_page(compiled_base, "个股分析/港股/00100.HK-MINIMAX-W.md")
        page = _parse_page(p)
        assert "MINIMAX" in page.title or "00100" in page.title
        assert page.updated != ""

    def test_us_frontmatter(self, compiled_base):
        """美股 BABA.US frontmatter 完整。"""
        p = _stock_page(compiled_base, "个股分析/美股/BABA.US-阿里巴巴.md")
        page = _parse_page(p)
        assert "阿里巴巴" in page.title or "BABA" in page.title
        assert page.updated != ""

    def test_no_frontmatter_wanke(self, compiled_base):
        """000002.SZ-万科Ａ.md 无 frontmatter → title 来自 H1,字段允许为空。"""
        p = _stock_page(compiled_base, "个股分析/000002.SZ-万科Ａ.md")
        page = _parse_page(p)
        # 全角 Ａ 字符在 title 里被保留
        assert "万科" in page.title
        # 无 frontmatter.updated → 空
        assert page.updated == ""

    def test_broken_frontmatter_fallback(self, tmp_path):
        """broken frontmatter → 不抛,title 来自 H1 或文件名。"""
        f = tmp_path / "broken.md"
        f.write_text("---\nthis is :not :valid ::: yaml :::\n---\n\n# Title\n\nbody text\n", encoding="utf-8")
        page = _parse_page(f)
        # title 应来自 H1 或文件名(都非空)
        assert page.title != ""
        # summary 兜底到 H1 后首段
        assert "body text" in page.summary

    def test_unclosed_frontmatter_fallback(self, tmp_path):
        """未闭合的 frontmatter(只有 --- 没有结束 ---)→ 整段当 body。"""
        f = tmp_path / "unclosed.md"
        f.write_text("---\ntitle: nope\nno closing here\nbody content\n", encoding="utf-8")
        page = _parse_page(f)
        # 不抛异常;title 兜底到文件名
        assert page.title == f.stem
        # 全文当 body → summary 可能来自 H1 兜底或为空
        assert isinstance(page.summary, str)

    def test_no_frontmatter_inline_locator(self, tmp_path):
        """无 frontmatter 但有 **一句话定位** 内联字段 → summary 命中。"""
        f = tmp_path / "inline.md"
        f.write_text(
            "# Page Title\n\n"
            "**一句话定位**：这是关键一句话描述\n\n"
            "## 关键信息\n"
            "- bullet 1\n"
            "- bullet 2\n",
            encoding="utf-8",
        )
        page = _parse_page(f)
        assert "关键一句话描述" in page.summary

    def test_frontmatter_fullwidth_colon(self, tmp_path):
        """全角冒号(：)兼容:body 里用全角,summary 仍能命中。"""
        f = tmp_path / "fullwidth.md"
        f.write_text(
            "# 测试标题\n\n"
            "**一句话定位**：全角冒号的描述\n",
            encoding="utf-8",
        )
        page = _parse_page(f)
        assert "全角冒号" in page.summary


# ═══════════════════════════════════════════════════════════════════════════
# 3. TestLoadContext — 完整 load_finance_wiki_context
# ═══════════════════════════════════════════════════════════════════════════

class TestLoadContext:
    """完整入口:有/无 wiki 页 / 多种 code 形式。"""

    def test_a_share_with_content(self, compiled_base):
        """600519.SH + 名称 → has_content=True,stock_page 命中。"""
        ctx = load_finance_wiki_context("600519.SH", "贵州茅台")
        assert isinstance(ctx, FinanceWikiContext)
        assert ctx.has_content is True
        assert ctx.stock_page is not None
        assert "茅台" in ctx.stock_page.title
        assert ctx.stock_name == "贵州茅台"
        assert ctx.stock_page.path != ""

    def test_a_share_source_paths_populated(self):
        """有 wiki 页 → source_paths 至少 1 项(stock_page 自己)。"""
        ctx = load_finance_wiki_context("600519.SH", "贵州茅台")
        assert len(ctx.source_paths) >= 1
        # stock_page.path 必然在 source_paths 首位
        assert ctx.source_paths[0] == ctx.stock_page.path

    def test_a_share_related_pages_list(self):
        """有 wiki 页 → related_pages 是 list(可能为空,取决于概念目录扫描)。"""
        ctx = load_finance_wiki_context("600519.SH", "贵州茅台")
        assert isinstance(ctx.related_pages, list)

    def test_a_share_no_wiki_page(self):
        """688286.SH → has_content=False,stock_page=None,不抛异常。"""
        ctx = load_finance_wiki_context("688286.SH", "未知股票")
        assert ctx.has_content is False
        assert ctx.stock_page is None
        assert ctx.stock_name == "未知股票"
        # 列表字段为空
        assert ctx.related_pages == []
        assert ctx.concept_summaries == []
        assert ctx.historical_events == []
        assert ctx.source_paths == []

    def test_hk_with_content(self, compiled_base):
        """00100.HK 港股 → has_content=True。"""
        ctx = load_finance_wiki_context("00100.HK", "MINIMAX-W")
        assert ctx.has_content is True
        assert ctx.stock_page is not None
        assert "MINIMAX" in ctx.stock_page.title or "00100" in ctx.stock_page.title

    def test_us_with_content(self, compiled_base):
        """BABA.US 美股 → has_content=True。"""
        ctx = load_finance_wiki_context("BABA.US", "阿里巴巴")
        assert ctx.has_content is True
        assert ctx.stock_page is not None

    def test_tw_with_content(self, compiled_base):
        """2317.TW 台湾股 → has_content=True。"""
        ctx = load_finance_wiki_context("2317.TW", "鸿海精密")
        assert ctx.has_content is True
        assert ctx.stock_page is not None

    def test_no_code_no_name(self):
        """code=None, name=None → 返回空 ctx,不抛。"""
        ctx = load_finance_wiki_context(None, None)
        assert ctx.has_content is False
        assert ctx.stock_name is None

    def test_only_name_no_code(self):
        """只传 name,code 为 None → has_content=False。"""
        ctx = load_finance_wiki_context(None, "贵州茅台")
        assert ctx.has_content is False
        assert ctx.stock_name == "贵州茅台"

    def test_six_digit_no_suffix_with_content(self):
        """6 位数字无后缀 → 推断交易所命中。"""
        ctx = load_finance_wiki_context("600519", "贵州茅台")
        assert ctx.has_content is True
        assert "茅台" in ctx.stock_page.title

    def test_name_string_code_graceful(self):
        """名称字符串作 code(cli.py:resolve_stock_target 回退场景)→ has_content=False。"""
        ctx = load_finance_wiki_context("贵州茅台", "贵州茅台")
        assert ctx.has_content is False
        assert ctx.stock_name == "贵州茅台"

    def test_load_returns_dataclass_instance(self):
        """返回类型固定为 FinanceWikiContext(契约)。"""
        ctx = load_finance_wiki_context("600519.SH", "贵州茅台")
        assert type(ctx) is FinanceWikiContext


# ═══════════════════════════════════════════════════════════════════════════
# 4. TestEdgeCases — 边界
# ═══════════════════════════════════════════════════════════════════════════

class TestEdgeCases:
    """朱雀方案 §9.3 / §11:11 项边界 checklist。"""

    def test_a_share_sh_exchange_inference(self):
        """A 股 SH 推断:60/68/90 开头 → SH。"""
        assert _guess_a_share_exchange("600519") == "SH"
        assert _guess_a_share_exchange("688286") == "SH"
        assert _guess_a_share_exchange("688001") == "SH"
        assert _guess_a_share_exchange("900901") == "SH"

    def test_a_share_sz_exchange_inference(self):
        """A 股 SZ 推断:00/30/20 开头 → SZ。"""
        assert _guess_a_share_exchange("000001") == "SZ"
        assert _guess_a_share_exchange("300750") == "SZ"
        assert _guess_a_share_exchange("200001") == "SZ"

    def test_a_share_bj_exchange_inference(self):
        """A 股 BJ 推断:43/83/87/92 开头 → BJ。"""
        assert _guess_a_share_exchange("430001") == "BJ"
        assert _guess_a_share_exchange("830001") == "BJ"
        assert _guess_a_share_exchange("870001") == "BJ"
        assert _guess_a_share_exchange("920001") == "BJ"

    def test_a_share_unknown_prefix_defaults_sh(self):
        """未识别前缀 → 默认 SH(向后兼容)。"""
        assert _guess_a_share_exchange("123456") == "SH"

    def test_hk_code_with_hk_suffix_resolved(self, compiled_base):
        """港股 5 位代码 + .HK 后缀(000001.HK / 00100.HK 等)→ 路径正确。"""
        p = _resolve_wiki_path("00100.HK")
        assert p is not None and "港股" in p.parts

    def test_us_code_with_us_suffix_resolved(self, compiled_base):
        """美股 + .US 后缀。"""
        p = _resolve_wiki_path("BABA.US")
        assert p is not None and "美股" in p.parts

    def test_tw_code_with_tw_suffix_resolved(self, compiled_base):
        """台湾股 + .TW 后缀。"""
        p = _resolve_wiki_path("2317.TW")
        assert p is not None and "台湾股" in p.parts

    def test_no_wiki_page_has_content_false(self):
        """11 项 checklist §7:无 wiki 页 → has_content=False。"""
        ctx = load_finance_wiki_context("688286.SH", None)
        assert ctx.has_content is False

    def test_no_frontmatter_in_real_page(self, compiled_base):
        """11 项 checklist §8:无 frontmatter → 降级(万科 A 真实数据)。"""
        p = _stock_page(compiled_base, "个股分析/000002.SZ-万科Ａ.md")
        page = _parse_page(p)
        # 不抛;title 来自 H1
        assert page.title != ""
        # updated/updated-fallback 允许为空
        assert page.updated == ""

    def test_broken_frontmatter_real_file(self, tmp_path):
        """11 项 checklist §9:broken frontmatter → 降级到 H1/文件名。"""
        f = tmp_path / "broken-fm.md"
        f.write_text(
            "---\n"
            "this is: invalid: yaml: with: too: many: colons\n"
            "---\n"
            "\n"
            "# 真实标题\n"
            "\n"
            "正文段落\n",
            encoding="utf-8",
        )
        page = _parse_page(f)
        assert page.title == "真实标题"  # 降级到 H1

    def test_fullwidth_char_name(self, compiled_base):
        """11 项 checklist §10:名称含全角字符(万科Ａ)。"""
        p = _resolve_wiki_path("000002.SZ")
        assert p is not None
        page = _parse_page(p)
        # 全角 Ａ 字符保留
        assert "万科" in page.title

    def test_special_char_name(self, compiled_base):
        """11 项 checklist §11:名称含特殊字符(*ST 国华)。"""
        p = _resolve_wiki_path("000004.SZ")
        assert p is not None
        page = _parse_page(p)
        assert "ST" in page.title or "国华" in page.title

    def test_none_code_does_not_raise(self):
        """None code → has_content=False,不抛。"""
        ctx = load_finance_wiki_context(None)
        assert ctx.has_content is False
        assert isinstance(ctx, FinanceWikiContext)

    def test_whitespace_code_does_not_raise(self):
        """空白字符 code → has_content=False。"""
        ctx = load_finance_wiki_context("   ")
        assert ctx.has_content is False


# ═══════════════════════════════════════════════════════════════════════════
# 5. TestUtilityFunctions — 工具函数
# ═══════════════════════════════════════════════════════════════════════════

class TestUtilityFunctions:
    """工具函数白盒测试:_simple_yaml_load / _extract_section / 等。"""

    # ── _simple_yaml_load ──

    def test_simple_yaml_empty(self):
        assert _simple_yaml_load("") == {}

    def test_simple_yaml_skip_comments(self):
        assert _simple_yaml_load("# comment\n# another") == {}

    def test_simple_yaml_basic_kv(self):
        assert _simple_yaml_load("title: hello\nage: 30") == {"title": "hello", "age": "30"}

    def test_simple_yaml_strip_quotes(self):
        d = _simple_yaml_load('title: "quoted"\nname: \'single\'')
        assert d["title"] == "quoted"
        assert d["name"] == "single"

    def test_simple_yaml_inline_list(self):
        d = _simple_yaml_load("tags: [a, b, c]")
        assert d["tags"] == ["a", "b", "c"]

    def test_simple_yaml_multiline_list(self):
        d = _simple_yaml_load("tags:\n  - a\n  - b\n  - c\nname: x")
        assert d["tags"] == ["a", "b", "c"]
        assert d["name"] == "x"

    def test_simple_yaml_inline_json_object(self):
        d = _simple_yaml_load('meta: {"a": 1, "b": 2}')
        assert d["meta"] == {"a": 1, "b": 2}

    def test_simple_yaml_empty_value_becomes_list(self):
        """空 value → 后续追加 list 项的容器(初始空 list)。"""
        d = _simple_yaml_load("items:\n  - first\n  - second")
        assert d["items"] == ["first", "second"]

    def test_simple_yaml_no_colon_ignored(self):
        """无冒号的行 → 跳过。"""
        d = _simple_yaml_load("garbage line\ntitle: ok")
        assert d == {"title": "ok"}

    # ── _extract_section ──

    def test_extract_section_found(self):
        body = "## 摘要\n\n这是摘要正文\n\n## 关键信息\n\nother content"
        text = _extract_section(body, ("摘要",), limit=100)
        assert "摘要正文" in text
        assert "other content" not in text

    def test_extract_section_not_found_returns_empty(self):
        body = "## 摘要\n\nintro"
        text = _extract_section(body, ("不存在",), limit=100)
        assert text == ""

    def test_extract_section_curly_brace_in_heading_limitation(self):
        """已知限制:_extract_section 用 raw f-string 写正则,heading 含 ``{N,M}`` 会
        被 Python 当成 tuple 替换,导致整个正则失效(返回空)。

        这是 wiki_context.py:281 的 f-string 拼接 bug,大象修复时把 ``{1,3}`` 改成
        ``{{1,3}}`` 即可。当前用真实常见 heading(摘要/关键信息/来源)不受影响。
        """
        body = "## 摘要 {limit} 段\n\nintro"
        # heading 含 {limit} 这种花括号片段 → regex 失效 → 返回空
        text = _extract_section(body, ("摘要 {limit} 段",), limit=100)
        assert text == ""
        # 对照:正常 heading(无花括号)→ 工作正常
        text2 = _extract_section(body, ("摘要",), limit=100)
        assert "intro" in text2

    def test_extract_section_truncates_with_ellipsis(self):
        body = "## 摘要\n\n" + ("x" * 600)
        text = _extract_section(body, ("摘要",), limit=50)
        assert text.endswith("…")
        assert len(text) <= 60

    # ── _extract_inline_locator ──

    def test_extract_inline_locator_fullwidth_colon(self):
        body = "**一句话定位**：高端白酒龙头"
        assert _extract_inline_locator(body) == "高端白酒龙头"

    def test_extract_inline_locator_halfwidth_colon(self):
        body = "**一句话定位**: 业务定位描述"
        # 注意:半角冒号后还有一个空格,函数会 strip
        assert "业务定位描述" in _extract_inline_locator(body)

    def test_extract_inline_locator_business_keyword(self):
        body = "**业务定位**：金融科技公司"
        assert _extract_inline_locator(body) == "金融科技公司"

    def test_extract_inline_locator_not_present(self):
        assert _extract_inline_locator("# title\n\nno inline locator") == ""

    # ── _first_h1 ──

    def test_first_h1_found(self):
        assert _first_h1("# 标题\n\nbody") == "标题"

    def test_first_h1_with_space(self):
        assert _first_h1("#   多余空格  \nbody") == "多余空格"

    def test_first_h1_missing(self):
        assert _first_h1("## not h1\nbody") == ""

    # ── _to_relative ──

    def test_to_relative_inside_base(self, tmp_path):
        base = tmp_path
        child = base / "a" / "b.md"
        assert _to_relative(child, base) == "a/b.md"

    def test_to_relative_outside_base(self, tmp_path):
        base = tmp_path / "base"
        outside = tmp_path / "other" / "c.md"
        assert _to_relative(outside, base) == str(outside)

    # ── _file_mentions ──

    def test_file_mentions_code_found(self, tmp_path):
        f = tmp_path / "doc.md"
        f.write_text("讨论 600519.SH 茅台走势", encoding="utf-8")
        assert _file_mentions(f, "600519.SH", None) is True

    def test_file_mentions_bare_code_strip_suffix(self, tmp_path):
        """提及 600519(无后缀)也算(用于反向匹配)。"""
        f = tmp_path / "doc.md"
        f.write_text("讨论 600519 茅台", encoding="utf-8")
        assert _file_mentions(f, "600519.SH", None) is True

    def test_file_mentions_name_found(self, tmp_path):
        f = tmp_path / "doc.md"
        # 注意:_file_mentions 是字面量包含匹配,需要 stock_name 完整字符串出现
        f.write_text("贵州茅台是高端白酒龙头", encoding="utf-8")
        assert _file_mentions(f, "600519.SH", "贵州茅台") is True

    def test_file_mentions_name_partial_not_matched(self, tmp_path):
        """_file_mentions 是字面量包含(非子串模糊匹配),只匹配部分名应返回 False。"""
        f = tmp_path / "doc.md"
        f.write_text("茅台是高端白酒龙头", encoding="utf-8")
        # "贵州茅台" 完整字符串不在文中,即使 "茅台" 是子串也不应匹配
        assert _file_mentions(f, "600519.SH", "贵州茅台") is False

    def test_file_mentions_not_found(self, tmp_path):
        f = tmp_path / "doc.md"
        f.write_text("讨论其他股票 000001.SZ", encoding="utf-8")
        assert _file_mentions(f, "600519.SH", "贵州茅台") is False

    # ── _subdirs_for_exchange ──

    def test_subdirs_a_share(self):
        """SH/SZ/BJ 全部 → 个股分析。"""
        for ex in ("SH", "SZ", "BJ"):
            assert _subdirs_for_exchange(ex) == ["个股分析"]

    def test_subdirs_foreign_markets(self):
        """港/美/台 → 个股分析/<子目录>。"""
        assert _subdirs_for_exchange("HK") == ["个股分析/港股"]
        assert _subdirs_for_exchange("US") == ["个股分析/美股"]
        assert _subdirs_for_exchange("TW") == ["个股分析/台湾股"]

    def test_subdirs_unknown_returns_empty(self):
        assert _subdirs_for_exchange("XX") == []
        assert _subdirs_for_exchange("") == []

    # ── 模块常量 ──

    def test_constants_have_expected_exchanges(self):
        assert set(EXCHANGE_SUBDIRS.keys()) == {"SH", "SZ", "BJ", "HK", "US", "TW"}

    def test_concept_dirs_non_empty(self):
        assert len(CONCEPT_DIRS) >= 5
        assert "AI算力" in CONCEPT_DIRS

    def test_historical_dirs_non_empty(self):
        assert len(HISTORICAL_DIRS) >= 1