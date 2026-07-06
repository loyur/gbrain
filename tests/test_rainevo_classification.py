import os
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from skills.rainevo.wiki_manager._shared import get_domain_config, infer_category
from skills.rainevo.wiki_manager.classification import ClassificationRules
from skills.rainevo.wiki_manager.collect_ai_wiki_sources import AIWikiCollector
from skills.rainevo.wiki_manager.collect_finance_wiki_sources import FinanceWikiCollector
from skills.rainevo.wiki_manager.normalizers import (
    _compiled_target_dir,
    _compiled_target_path,
    _finance_category_is_pending,
    _finance_raw_parent_category,
    _infer_subcategory,
    _resolve_category,
)


def test_classification_rules_classify_sector_and_category() -> None:
    rules = ClassificationRules()

    sector, category = rules.classify("GPU 算力与芯片公司个股分析")

    assert sector == "AI半导体"
    assert category == "个股分析"


def test_classification_rules_hot_reload(tmp_path: Path) -> None:
    rules_path = tmp_path / "wiki_classification.yaml"
    rules_path.write_text(
        "sectors:\n  旧行业: [旧词]\n"
        "categories:\n  旧分类: [旧词]\n"
        "fallback_sector: 其他\n",
        encoding="utf-8",
    )
    rules = ClassificationRules(rules_path)

    assert rules.classify("旧词") == ("旧行业", "旧分类")

    rules_path.write_text(
        "sectors:\n  新行业: [新词]\n"
        "categories:\n  新分类: [新词]\n"
        "fallback_sector: 其他\n",
        encoding="utf-8",
    )
    future = time.time() + 2
    os.utime(rules_path, (future, future))

    assert rules.classify("新词") == ("新行业", "新分类")


def test_infer_category_uses_yaml_keyword_rules() -> None:
    category = infer_category(
        "finance",
        Path("raw/example.md"),
        "资金热点与板块轮动",
        "今日热点题材和资金流向明显。",
    )

    # 6月重构后"市场热点"分类已废弃；资金/热点综述归入每日信息汇总
    assert category == "每日信息汇总"


def test_finance_parent_alias_and_subcategory_from_yaml_rules() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "新能源板块" / "光伏" / "memo.md"

    resolved = _resolve_category(config, raw_path, raw_root, "memo", {}, "", None)

    assert resolved == "新能源"
    assert _finance_raw_parent_category(raw_path, raw_root, "memo", "", config) == "新能源"
    assert _infer_subcategory(raw_path, resolved) == "光伏"


def test_finance_compile_target_uses_inferred_subcategory() -> None:
    raw_path = Path("/tmp/wiki/finance/raw/宏观研究/ima-券商策略研报.md")
    compiled_root = Path("/tmp/wiki/finance")

    subcategory = _infer_subcategory(raw_path, "宏观研究", "券商策略研报", "行业专题研究。")
    target_dir = _compiled_target_dir(compiled_root, "finance", "宏观研究")
    target_path = _compiled_target_path(compiled_root, "finance", "宏观研究", raw_path, subcategory)

    assert subcategory == "券商研报"
    assert target_dir == Path("/tmp/wiki/finance/宏观研究")
    assert target_path == Path("/tmp/wiki/finance/宏观研究/券商研报.md")


def test_finance_xiaozuowen_compile_target_uses_daily_page() -> None:
    raw_path = Path("/tmp/wiki/finance/raw/小作文/wechat-inbound.md")
    compiled_root = Path("/tmp/wiki/finance")
    day = datetime.now().date().isoformat()

    # v1.11.0: 小作文/散户情绪归入每日信息汇总统一编译 (不再单独小作文目录)
    assert _compiled_target_path(compiled_root, "finance", "小作文", raw_path) == (
        Path(f"/tmp/wiki/finance/每日信息汇总/{day}.md")
    )


def test_stock_merge_accepts_hk_code_and_market_subdir(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager.stock_merge import _canonical_stock_by_code, _validate_stock_code

    compiled_root = tmp_path / "compiled"
    hk_dir = compiled_root / "个股分析" / "港股"
    hk_dir.mkdir(parents=True)
    (hk_dir / "09988.HK-阿里巴巴.md").write_text(
        """---
title: 阿里巴巴
domain: finance
category: 个股分析
page_kind: canonical_stock
stock_code: 09988.HK
stock_name: 阿里巴巴
---
# 阿里巴巴
""",
        encoding="utf-8",
    )

    assert _validate_stock_code("09988.HK") == "09988.HK"
    canonical = _canonical_stock_by_code(compiled_root, "09988.HK")
    assert canonical is not None
    assert canonical[2] == hk_dir / "09988.HK-阿里巴巴.md"


def test_finance_external_concept_map_resolves_tushare_alias() -> None:
    rules = ClassificationRules()

    assert rules.finance_concept_for_external("tushare", "液冷服务器") == {
        "category": "AI算力",
        "concept": "液冷",
    }


def test_non_finance_compile_target_stays_category_root() -> None:
    target_dir = _compiled_target_dir(Path("/tmp/wiki/ai/compiled"), "ai", "记忆系统")

    assert target_dir == Path("/tmp/wiki/ai/compiled/记忆系统")


def test_finance_subcategory_returns_none_when_no_safe_match() -> None:
    raw_path = Path("/tmp/wiki/finance/raw/市场热点/unknown.md")

    assert _infer_subcategory(raw_path, "市场热点", "unknown", "暂无线索") is None


def test_finance_ai_application_raw_under_stock_parent_routes_to_concept() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "个股分析" / "ima-2026-05-20-AI应用行业报告.md"

    category = _resolve_category(config, raw_path, raw_root, "AI应用行业报告", {}, "企业级AI应用落地。", None)
    subcategory = _infer_subcategory(raw_path, category, "AI应用行业报告", "企业级AI应用落地。")

    # 6月重构后"行业基本面研究"已废弃; AI应用类内容路由到 AI算力/AI产业
    assert category == "AI算力"
    assert subcategory == "AI产业"
    assert _compiled_target_path(Path("/tmp/wiki/finance"), "finance", category, raw_path, subcategory) == (
        Path("/tmp/wiki/finance/AI算力/AI产业.md")
    )


def test_finance_ai_application_with_split_phrase_prefers_ai_industry() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "个股分析" / "ima-2026-05-20-AI规模化应用指南.md"

    category = _resolve_category(config, raw_path, raw_root, "AI规模化应用指南", {}, "零售和银行案例只是应用场景。", None)
    subcategory = _infer_subcategory(raw_path, category, "AI规模化应用指南", "零售和银行案例只是应用场景。")

    assert category == "AI算力"
    assert subcategory == "AI产业"


def test_finance_commercial_space_raw_under_stock_parent_routes_to_concept() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "个股分析" / "ima-2026-05-20-商业航天行业专题.md"

    category = _resolve_category(config, raw_path, raw_root, "商业航天行业专题", {}, "火箭、卫星和商业航天产业链。", None)
    subcategory = _infer_subcategory(raw_path, category, "商业航天行业专题", "火箭、卫星和商业航天产业链。")

    assert category == "高端制造"
    assert subcategory == "军工"


def test_finance_real_estate_does_not_fall_back_to_unrelated_concept() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "行业基本面研究" / "房地产-行业分析.md"

    body = "房地产销售与地产政策。聚合素材中还夹杂医药新闻。"
    category = _resolve_category(config, raw_path, raw_root, "房地产-行业分析", {}, body, None)
    subcategory = _infer_subcategory(raw_path, category, "房地产-行业分析", body)

    assert category == "金融地产"
    assert subcategory == "地产"


def test_finance_shipbuilding_does_not_default_to_medicine() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "消费医药" / "船舶-行业分析.md"

    body = "船舶订单和海运景气。"
    category = _resolve_category(config, raw_path, raw_root, "船舶-行业分析", {}, body, None)
    subcategory = _infer_subcategory(raw_path, category, "船舶-行业分析", body)

    assert category == "高端制造"
    assert subcategory == "军工"


def test_finance_invalid_frontmatter_category_goes_pending() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "QMT实盘" / "交易策略" / "qmt-automation-loop.md"

    category = _resolve_category(config, raw_path, raw_root, "qmt automation loop", {"category": "learnings"}, "QMT实盘策略。", None)

    assert _finance_category_is_pending(category)


def test_finance_qmt_strategy_routes_to_qmt_not_research_category() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "QMT实盘" / "交易策略" / "qmt-automation-loop.md"

    category = _resolve_category(config, raw_path, raw_root, "qmt automation loop", {}, "QMT 实盘策略和 xtquant 通信链路。", None)
    subcategory = _infer_subcategory(raw_path, category, "qmt automation loop", "QMT 实盘策略和 xtquant 通信链路。")

    # 6月重构: QMT实盘(幽灵分类)已并入交易规则
    assert category == "交易规则"
    assert subcategory == "交易策略"


def test_finance_risk_management_keyword_does_not_route_to_qmt_without_qmt_path() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "个股分析" / "ima-2026-05-20-金融服务中的生成式AI应用-机遇与风险管理.md"

    category = _resolve_category(config, raw_path, raw_root, "金融服务中的生成式AI应用-机遇与风险管理", {}, "银行、保险与金融服务 AI 应用和风险管理。", None)

    assert category != "QMT实盘"


def test_finance_us_ticker_under_stock_parent_keeps_stock_category() -> None:
    config = get_domain_config("finance")
    raw_root = Path("/tmp/wiki/finance/raw")
    raw_path = raw_root / "finance_raw" / "个股分析" / "NVDA.US-英伟达.md"

    category = _resolve_category(config, raw_path, raw_root, "NVDA.US-英伟达", {}, "英伟达数据中心 GPU 与 AI 服务器需求。", None)

    assert category == "个股分析"


def test_collectors_use_yaml_source_directory_rules() -> None:
    assert FinanceWikiCollector().output_path_for("sectors:ai_compute").parts[-2:] == (
        "AI产业",
        "sectors-ai_compute.md",
    )

    ai_path = AIWikiCollector().output_path_for("knowledge:dxwx-architecture")
    assert ai_path.parts[-2:] == ("工具链", "knowledge-dxwx-architecture.md")


# ── note wiki 纳入 finance 收集管线 ─────────────────────────────────────────

def test_finance_collector_globs_include_note_wiki() -> None:
    from skills.rainevo.wiki_manager.collect_finance_wiki_sources import SOURCE_GLOBS

    assert "skills/rainevo/memory/macwiki/note/**/*.md" in SOURCE_GLOBS


def test_ai_collector_globs_exclude_note_wiki() -> None:
    from skills.rainevo.wiki_manager.collect_ai_wiki_sources import SOURCE_GLOBS

    assert "skills/rainevo/memory/macwiki/note/**/*.md" not in SOURCE_GLOBS


def test_finance_note_source_id_routes_to_subdir() -> None:
    rules_paths = {
        "note:个股:捷佳伟创最新交流纪要": "个股分析",
        "note:行业:商业航天板块投资逻辑": "行业基本面研究",
        "note:投资笔记:2026-05-28 科创与创板判断失误": "投资复盘",
    }
    for smid, expected_dir in rules_paths.items():
        out = FinanceWikiCollector().output_path_for(smid)
        assert out.parts[-2] == expected_dir, f"{smid} → {out}"
        # The file name should be a slugified version of the smid
        assert out.name.endswith(".md")
        # Source id should not be empty
        assert smid


def test_finance_note_smid_includes_subdir_and_stem() -> None:
    from skills.rainevo.wiki_manager.collect_finance_wiki_sources import (
        WORKSPACE_ROOT,
        _derive_smid,
    )

    stock = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/个股/捷佳伟创最新交流纪要.md"
    industry = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/行业/商业航天板块投资逻辑.md"
    review = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/投资笔记/2026-05-28 科创与创板判断失误.md"

    assert _derive_smid(stock, 0) == "note:个股:捷佳伟创最新交流纪要"
    assert _derive_smid(industry, 0) == "note:行业:商业航天板块投资逻辑"
    assert _derive_smid(review, 0) == "note:投资笔记:2026-05-28 科创与创板判断失误"


def test_finance_note_source_type_distinguishes_stock() -> None:
    from skills.rainevo.wiki_manager.collect_finance_wiki_sources import (
        WORKSPACE_ROOT,
        _note_source_type,
    )

    stock = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/个股/捷佳伟创最新交流纪要.md"
    industry = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/行业/商业航天板块投资逻辑.md"
    review = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/投资笔记/2026-05-28 科创与创板判断失误.md"

    assert _note_source_type(stock) == "manual_note_stock"
    assert _note_source_type(industry) == "manual_note"
    assert _note_source_type(review) == "manual_note"


def test_finance_note_title_normalization_falls_back_when_unknown() -> None:
    from skills.rainevo.wiki_manager.collect_finance_wiki_sources import (
        _normalize_title,
    )

    # Unknown placeholder → H1 → filename stem
    body_with_h1 = "# 实际标题\nbody"
    assert _normalize_title("Unknown", body_with_h1, Path("foo.md")) == "实际标题"
    assert _normalize_title("", body_with_h1, Path("foo.md")) == "实际标题"
    # No H1 → filename stem prettified
    assert (
        _normalize_title("Unknown", "no heading here", Path("捷佳伟创最新交流纪要.md"))
        == "捷佳伟创最新交流纪要"
    )
    # Already a real title is preserved
    assert (
        _normalize_title("我的笔记", "body", Path("ignored.md")) == "我的笔记"
    )


def test_finance_note_created_date_priority() -> None:
    from skills.rainevo.wiki_manager.collect_finance_wiki_sources import (
        _resolve_created_date,
    )

    # 1. existing created wins
    assert _resolve_created_date({"created": "2026-04-01"}, Path("note.md")) == "2026-04-01"
    # 2. then date
    assert _resolve_created_date({"date": "2026-04-02"}, Path("note.md")) == "2026-04-02"
    # 3. then filename prefix or mtime
    assert _resolve_created_date({}, Path("2026-05-28 foo.md")) == "2026-05-28"
    # ISO with time component
    assert _resolve_created_date({"created": "2026-05-30T11:00:00"}, Path("note.md")) == "2026-05-30"


def test_finance_note_build_raw_file_overrides_source_frontmatter() -> None:
    from skills.rainevo.wiki_manager.base_collector import SourceItem
    from skills.rainevo.wiki_manager.collect_finance_wiki_sources import (
        WORKSPACE_ROOT,
        FinanceWikiCollector,
    )

    note_path = WORKSPACE_ROOT / "skills/rainevo/memory/macwiki/note/个股/捷佳伟创最新交流纪要.md"
    raw = (
        "---\n"
        "title: \"Unknown\"\n"
        "type: \"raw\"\n"
        "domain: \"ai\"\n"
        "category: \"raw\"\n"
        "date: \"2026-05-30\"\n"
        "status: \"unprocessed\"\n"
        "---\n"
        "# 实际标题\n\n"
        "body content\n"
    )
    item = SourceItem(
        path=note_path,
        raw_content=raw,
        frontmatter={
            "title": "Unknown",
            "type": "raw",
            "domain": "ai",
            "category": "raw",
            "date": "2026-05-30",
            "status": "unprocessed",
        },
        source_id="note:个股:捷佳伟创最新交流纪要",
        content_hash="x" * 64,
    )
    rendered = FinanceWikiCollector().build_raw_file(item)
    # Title is normalized to H1
    assert 'title: "实际标题"' in rendered
    # domain is finance, type is raw
    assert 'domain: "finance"' in rendered
    assert 'type: "raw"' in rendered
    # source_type is manual_note_stock for 个股
    assert 'source_type: "manual_note_stock"' in rendered
    # created picked up from date
    assert 'created: "2026-05-30"' in rendered
    # Body content preserved
    assert "body content" in rendered
    # Old frontmatter keys from source are NOT carried over
    assert 'category: "raw"' not in rendered
    assert 'status: "unprocessed"' not in rendered
    # Original domain: ai is replaced
    assert 'domain: "ai"' not in rendered
