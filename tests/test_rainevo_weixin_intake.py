"""test_rainevo_weixin_intake.py — weixin_intake 单元测试

覆盖：
    - URL 提取（含公众号链接、普通 http、无 URL 文本）
    - 分类逻辑（finance/ai/reading/general → 各 category）
    - 去重（同 hash 不重复入库）
    - 适配层白名单/开关判断
    - 音频扩展名识别
    - silk 转码 mock（不依赖真实 silk 文件）
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from skills.rainevo.wiki_manager.weixin_intake import (
    _classify_content,
    _content_hash,
    _extract_urls,
    _silk_to_wav,
    _AUDIO_EXTS,
    _DOCX_EXTS,
)
from skills.rainevo.wiki_manager.ingest import _infer_domain


# ---------------------------------------------------------------------------
# URL 提取
# ---------------------------------------------------------------------------


class TestExtractUrls:
    def test_extracts_weixin_mp_link(self) -> None:
        text = "看看这篇 https://mp.weixin.qq.com/s/W6cfdFxCx_SF0tSNm9rYAA 分析得不错"
        urls = _extract_urls(text)
        assert len(urls) == 1
        assert "mp.weixin.qq.com" in urls[0]

    def test_extracts_multiple_urls(self) -> None:
        text = "https://example.com/a 和 http://test.org/b 都要看"
        urls = _extract_urls(text)
        assert len(urls) == 2

    def test_strips_trailing_punctuation(self) -> None:
        text = "看这个链接：https://example.com/page。"
        urls = _extract_urls(text)
        # 中文句号会被 strip（在 _INGESTIBLE_EXTS 之外的尾部标点）
        assert urls[0] == "https://example.com/page"

    def test_no_url_in_plain_text(self) -> None:
        text = "今天大盘涨了，半导体板块很强"
        assert _extract_urls(text) == []

    def test_empty_text(self) -> None:
        assert _extract_urls("") == []

    def test_dedup_same_url(self) -> None:
        text = "https://example.com/x https://example.com/x"
        urls = _extract_urls(text)
        assert len(urls) == 1


# ---------------------------------------------------------------------------
# 分类逻辑
# ---------------------------------------------------------------------------


class TestClassifyContent:
    def test_finance_stock_analysis(self) -> None:
        content = "300308 中际旭创光模块板块涨停，市盈率35，营收增长40%，毛利率提升"
        stock_info = {"stock_code": "300308", "stock_name": "中际旭创"}
        domain, category = _classify_content(content, "300308-中际旭创.pdf", stock_info)
        assert domain == "finance"
        assert category == "个股分析"

    def test_finance_macro(self) -> None:
        content = "央行公布LPR利率维持不变，CPI同比上涨2.1%，GDP增速5.2%，货币政策保持稳健"
        domain, category = _classify_content(content, "", {})
        assert domain == "finance"
        assert category == "宏观研究"

    def test_finance_market_hotspot(self) -> None:
        content = "今日盘面市场热点集中在半导体板块，涨停个股超过20只，市场情绪高涨"
        domain, category = _classify_content(content, "", {})
        assert domain == "finance"
        assert category == "散户情绪"

    def test_finance_ai_compute(self) -> None:
        # 含明确财经特征（营收/出货）的技术内容 → finance/AI算力
        content = "光模块板块营收大增，GPU出货量同比翻倍，市盈率回落，液冷数据中心渗透率提升"
        domain, category = _classify_content(content, "", {})
        assert domain == "finance"
        assert category == "AI算力"

    def test_pure_ai_content_goes_to_ai_domain(self) -> None:
        # 纯技术内容（无财经词）→ ai domain
        content = "AI算力需求爆发，光模块和GPU出货量大增，数据中心液冷渗透率提升，芯片国产替代加速"
        domain, category = _classify_content(content, "", {})
        assert domain == "ai"

    def test_ai_domain(self) -> None:
        content = "大模型LLM推理性能优化，Transformer架构改进，GPU训练效率提升，Embedding向量检索"
        domain, category = _classify_content(content, "", {})
        assert domain == "ai"
        # ai 域兜底必须是 macwiki allow-list 内的合法分类
        assert category in {"AI技术与模型", "AI基础设施", "AI产品与应用", "Agent运行经验",
                            "记忆系统", "AI工程与工具链", "AI热点与信息"}, f"非法 ai category: {category}"

    def test_general_falls_back_to_finance(self) -> None:
        content = "这是一段没有明显领域特征的普通文字内容，讨论天气和心情"
        domain, category = _classify_content(content, "", {})
        assert domain == "finance"
        assert category == "每日信息汇总"

    def test_reading_domain(self) -> None:
        content = "这本书的读后感，作者从人文历史角度探讨了哲学问题，书评很有深度"
        domain, category = _classify_content(content, "", {})
        assert domain == "reading"
        # reading 域兜底必须是 macwiki allow-list 内的合法分类
        assert category in {"科技前沿", "人文历史", "投资理财", "商业管理", "个人成长"}, f"非法 reading category: {category}"


# ---------------------------------------------------------------------------
# domain 推断（复用 ingest._infer_domain）
# ---------------------------------------------------------------------------


class TestInferDomain:
    def test_finance_keywords(self) -> None:
        assert _infer_domain("股票涨停，市盈率50，A股大涨", "") == "finance"

    def test_ai_keywords(self) -> None:
        assert _infer_domain("GPT大模型训练，GPU算力", "") == "ai"

    def test_general_when_no_match(self) -> None:
        assert _infer_domain("今天天气不错", "") == "general"


# ---------------------------------------------------------------------------
# 内容 hash & 去重
# ---------------------------------------------------------------------------


class TestContentHash:
    def test_hash_stable(self) -> None:
        assert _content_hash("abc") == _content_hash("abc")

    def test_hash_differs(self) -> None:
        assert _content_hash("abc") != _content_hash("abd")

    def test_hash_length(self) -> None:
        assert len(_content_hash("test")) == 16


# ---------------------------------------------------------------------------
# 音频扩展名识别
# ---------------------------------------------------------------------------


class TestAudioExts:
    def test_mp3_is_audio(self) -> None:
        assert ".mp3" in _AUDIO_EXTS

    def test_silk_is_audio(self) -> None:
        assert ".silk" in _AUDIO_EXTS

    def test_wav_is_audio(self) -> None:
        assert ".wav" in _AUDIO_EXTS

    def test_m4a_is_audio(self) -> None:
        assert ".m4a" in _AUDIO_EXTS

    def test_docx_not_audio(self) -> None:
        assert ".docx" not in _AUDIO_EXTS


# ---------------------------------------------------------------------------
# silk 转码（mock，不依赖真实 silk 文件/ffmpeg）
# ---------------------------------------------------------------------------


class TestSilkToWav:
    def test_returns_false_without_ffmpeg(self, tmp_path) -> None:
        silk = tmp_path / "test.silk"
        silk.write_bytes(b"fake silk")
        wav = tmp_path / "out.wav"
        with patch("skills.rainevo.wiki_manager.weixin_intake._FFMPEG_BIN", ""):
            assert _silk_to_wav(silk, wav) is False

    def test_handles_nonexistent_input(self, tmp_path) -> None:
        silk = tmp_path / "missing.silk"
        wav = tmp_path / "out.wav"
        # 即使有 ffmpeg，输入不存在也会失败
        with patch(
            "skills.rainevo.wiki_manager.weixin_intake._FFMPEG_BIN",
            "/opt/homebrew/bin/ffmpeg",
        ):
            # ffmpeg 对不存在文件会非零退出
            result = _silk_to_wav(silk, wav)
            assert result is False


# ---------------------------------------------------------------------------
# 适配层
# ---------------------------------------------------------------------------


class TestAdapterWhitelist:
    def test_intake_disabled(self, monkeypatch) -> None:
        monkeypatch.setenv("WEIXIN_INTAKE_ENABLED", "0")
        # 重新 import 触发模块级变量更新
        import asyncio
        import importlib

        from skills.rainevo import weixin_intake_adapter

        importlib.reload(weixin_intake_adapter)

        result = asyncio.run(
            weixin_intake_adapter.maybe_ingest(
                text="https://example.com",
                media_paths=[],
                media_types=[],
                sender_id="u1",
                chat_id="c1",
            )
        )
        assert result is None

    def test_not_approved_skipped(self, monkeypatch) -> None:
        import asyncio
        import importlib

        from skills.rainevo import weixin_intake_adapter

        monkeypatch.setenv("WEIXIN_INTAKE_ENABLED", "1")
        monkeypatch.setenv("WEIXIN_INTAKE_WHITELIST_ONLY", "1")
        importlib.reload(weixin_intake_adapter)

        # 白名单文件里没有 "unknown-chat"
        result = asyncio.run(
            weixin_intake_adapter.maybe_ingest(
                text="https://example.com",
                media_paths=[],
                media_types=[],
                sender_id="unknown-sender",
                chat_id="unknown-chat",
            )
        )
        assert result is None

    def test_no_ingestible_content_skipped(self, monkeypatch) -> None:
        import asyncio
        import importlib

        from skills.rainevo import weixin_intake_adapter

        # 白名单关闭，纯文本无 URL 无附件 → 应跳过
        monkeypatch.setenv("WEIXIN_INTAKE_ENABLED", "1")
        monkeypatch.setenv("WEIXIN_INTAKE_WHITELIST_ONLY", "0")
        importlib.reload(weixin_intake_adapter)

        result = asyncio.run(
            weixin_intake_adapter.maybe_ingest(
                text="今天大盘不错",
                media_paths=[],
                media_types=[],
                sender_id="u1",
                chat_id="c1",
            )
        )
        assert result is None


# ---------------------------------------------------------------------------
# 端到端入库（mock 掉网络抓取和编译，验证写 raw 流程）
# ---------------------------------------------------------------------------


class TestEndToEndIngest:
    def test_url_ingest_writes_raw(self, monkeypatch, tmp_path) -> None:
        """验证 URL 入库会写出 raw 文件（mock 掉抓取和编译）。"""
        from skills.rainevo.wiki_manager import weixin_intake

        # mock URL 抓取返回固定内容
        monkeypatch.setattr(weixin_intake, "_fetch_url_content", lambda url: (
            "中际旭创(300308)光模块板块涨停，市盈率35，营收增长40%，"
            "毛利率提升，AI算力需求带动光模块出货量大增。本文分析其投资价值。"
        ))
        # mock 编译为 no-op
        monkeypatch.setattr(weixin_intake, "_trigger_compile", lambda *a, **kw: {"status": "skipped"})
        # mock 去重检查返回 None（不重复）
        monkeypatch.setattr(weixin_intake, "_find_existing_raw", lambda domain, chash: None)

        result = weixin_intake.ingest_weixin_payload(
            text="看看这篇 https://mp.weixin.qq.com/s/test123",
            media_paths=[],
            media_types=[],
            sender_id="test_sender",
            chat_id="test_chat",
        )

        assert result.ok_count == 1
        assert len(result.items) == 1
        item = result.items[0]
        assert item["status"] == "ok"
        assert item["kind"] == "url"
        assert item["domain"] == "finance"
        # raw 文件应该真的写出来了
        from pathlib import Path

        raw = Path(item["raw_path"])
        assert raw.exists(), f"raw 文件未写出: {raw}"
        # frontmatter 应含 wechat_inbound 标记
        content = raw.read_text(encoding="utf-8")
        assert "source: \"wechat_inbound\"" in content
        assert "content_hash:" in content
        # 去重验证：写出的文件必须能被 _find_existing_raw 找到（防 content_hash
        # 引号格式不匹配导致去重失效的真实 bug 回归）。绕过上面的 monkeypatch mock，
        # 直接用原始实现检查 marker 格式是否匹配 dump_markdown 的带引号输出。
        chash = item["content_hash"]
        marker = f'content_hash: "{chash}"'
        raw_text = raw.read_text(encoding="utf-8")
        assert marker in raw_text[:2000], (
            f"去重 marker 格式不匹配: 文件里有 {raw_text[:500]!r} 但找的是 {marker!r}"
        )
        # 清理
        raw.unlink()

    def test_duplicate_skipped(self, monkeypatch) -> None:
        """同 hash 内容不重复入库。"""
        from pathlib import Path

        from skills.rainevo.wiki_manager import weixin_intake

        fixed_content = "中际旭创(300308)光模块涨停，市盈率35，营收大增。"
        monkeypatch.setattr(weixin_intake, "_fetch_url_content", lambda url: fixed_content)
        monkeypatch.setattr(weixin_intake, "_trigger_compile", lambda *a, **kw: {"status": "skipped"})

        # 第一次：不重复
        monkeypatch.setattr(weixin_intake, "_find_existing_raw", lambda domain, chash: None)
        r1 = weixin_intake.ingest_weixin_payload(
            text="https://example.com/a", media_paths=[], media_types=[]
        )
        assert r1.ok_count == 1
        raw1 = Path(r1.items[0]["raw_path"])
        assert raw1.exists()

        # 第二次：模拟已存在（_find_existing_raw 返回路径）
        monkeypatch.setattr(weixin_intake, "_find_existing_raw", lambda domain, chash: raw1)
        r2 = weixin_intake.ingest_weixin_payload(
            text="https://example.com/a", media_paths=[], media_types=[]
        )
        assert r2.ok_count == 0
        assert r2.items[0]["status"] == "skip"
        assert r2.items[0]["reason"] == "duplicate"

        # 清理
        raw1.unlink()
