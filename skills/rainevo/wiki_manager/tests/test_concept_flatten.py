"""Regression tests for finance concept subcategory flatten (deep-path bug fix).

Ensures that concept files are compiled to depth-2 paths
(compiled/<category>/<file>.md) rather than depth-3 paths
(compiled/<category>/<subcategory>/<file>.md).
"""

import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from skills.rainevo.wiki_manager.normalizers import (
    _compiled_target_path,
    _compiled_target_dir,
    _finance_concept_wiki_stem,
    _apply_subcategory,
)
from skills.rainevo.wiki_manager.state_index import StateIndex

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TARGET_ROOT = Path("/tmp/test_wiki/finance")  # 扁平: macwiki/<domain>/<category>/ (compiled 层已去除)
_FAKE_RAW = Path("/tmp/test_raw/finance/某概念/测试文件.md")


def _mock_path(p: str | Path) -> Path:
    return Path(str(p))


# ---------------------------------------------------------------------------
# 1. _compiled_target_path flattens concept subcategory to depth-2
# ---------------------------------------------------------------------------

class TestCompiledTargetPathFlatten:
    """_compiled_target_path produces depth-2 paths for concept subcategories.

    Note: 个股分析 stock paths go through _stock_merged_compiled_path,
    not _compiled_target_path. Here we only test the concept path logic.
    """

    @pytest.mark.parametrize(
        "category,subcategory,filename",
        [
            ("高端制造", "军工", "2025商业航天报告.md"),
            ("AI算力", "AI芯片", "NVIDIA分析.md"),
            ("宏观研究", "每日资讯", "2026-05-04-daily-news.md"),
            ("消费医药", "白酒", "贵州茅台.md"),
            ("新能源", "光伏", "东方盛虹.md"),
            ("金融地产", "银行", "跨境资金.md"),
            ("散户情绪", "赚钱效应", "0510围观记录.md"),
            ("方法论", None, "投资框架.md"),
        ],
    )
    def test_concept_depth_is_2(self, category, subcategory, filename):
        """All concept paths must be depth 2: <category>/<file>.md (compiled 层已扁平化去除)"""
        raw = _mock_path(f"/tmp/raw/{category}/{filename}")
        result = _compiled_target_path(
            _TARGET_ROOT, "finance", category, raw, subcategory
        )
        rel = result.relative_to(_TARGET_ROOT)
        parts = rel.parts
        # 扁平结构: parts = (<category>, <file>.md), 深度 2 (不含 compiled 层)
        depth = len(parts)
        assert depth == 2, (
            f"Category={category!r}, sub={subcategory!r}: "
            f"expected depth 2, got {depth} -> {result}"
        )

    def test_concept_subcategory_in_filename_not_dir(self):
        """军工 should be part of the filename stem, not a directory."""
        raw = _mock_path("/tmp/raw/高端制造/军工/2025商业航天报告.md")
        result = _compiled_target_path(
            _TARGET_ROOT, "finance", "高端制造", raw, "军工"
        )
        rel = result.relative_to(_TARGET_ROOT)
        assert len(rel.parts) == 2, f"Expected 2 parts (dir/file), got {rel.parts}"
        assert rel.parts[0] == "高端制造"
        # subcategory should appear in filename via _finance_concept_wiki_stem
        assert "军工" in rel.parts[1], f"Expected '军工' in filename, got {rel.parts[1]}"


# ---------------------------------------------------------------------------
# 1c. _compiled_target_path COMPILED-LAYER GUARD (2026-06-28 场景B 漏洞修复)
#     compiled 层已扁平化去除, 任何含 compiled 段的路径都必须拦截。
# ---------------------------------------------------------------------------

class TestCompiledLayerGuard:
    """compiled 层已扁平化: 最终路径禁止含 compiled 段。

    覆盖场景B 根因 (2026-06-28): 调用方误把 target_root 设成
    macwiki/<domain>/compiled, 导致 relative_to 把 compiled 当 root 吃掉,
    allow-list 对 <compiled>/<category>/ 非法路径放行 (0623/0625 曾产出
    finance/compiled/散户情绪/ 非法目录)。
    """

    def test_rejects_target_root_with_compiled_prefix(self):
        """target_root 误带 compiled 前缀时必须拦截 (场景B)。"""
        raw = _mock_path("/tmp/raw/散户情绪/围观记录.md")
        bad_root = Path("/tmp/test_wiki/finance/compiled")  # 错误: 带 compiled
        with pytest.raises(ValueError, match="compiled 层已扁平化"):
            _compiled_target_path(bad_root, "finance", "散户情绪", raw)

    def test_rejects_category_containing_compiled_segment(self):
        """category 含 compiled 段时必须拦截 (场景A)。"""
        raw = _mock_path("/tmp/raw/散户情绪/围观记录.md")
        root = Path("/tmp/test_wiki/finance")  # 正确 root
        with pytest.raises(ValueError, match="compiled 层已扁平化"):
            _compiled_target_path(root, "finance", "compiled/散户情绪", raw)

    @pytest.mark.parametrize("domain", ["ai", "finance", "reading"])
    def test_all_domains_reject_compiled_layer(self, domain):
        """三域都不允许 compiled 层残留。"""
        raw = _mock_path("/tmp/raw/某分类/file.md")
        bad_root = Path(f"/tmp/test_wiki/{domain}/compiled")
        with pytest.raises(ValueError, match="compiled 层已扁平化"):
            _compiled_target_path(bad_root, domain, "散户情绪", raw)


# ---------------------------------------------------------------------------
# 1b. _compiled_target_path allow-list 总闸 (2026-06-22 主公铁律:
#     compiled 目录必须严格对应 index.md 现有分类, 不准新建目录)
# ---------------------------------------------------------------------------

class TestCompiledTargetPathAllowListGuard:
    """compiled 目录必须 ∈ domain allow-list, 否则拒绝写入 (ValueError)。

    覆盖日期目录 bug 根因: LLM 曾把会话日期当 category (如 "2026-06-20"),
    导致创建 ai/compiled/2026-06-20/ 不合规目录。
    """

    @pytest.mark.parametrize(
        "domain,illegal_category",
        [
            ("ai", "2026-06-20"),
            ("ai", "2026-06-21"),
            ("ai", "随便编的"),
            ("finance", "市场热点"),
            ("finance", "2026-06-20"),
            ("reading", "不存在"),
        ],
    )
    def test_rejects_category_not_in_allowlist(self, domain, illegal_category):
        """非法 category (日期/不存在/已撤销) 必须抛 ValueError。"""
        raw = _mock_path(f"/tmp/raw/{illegal_category}/file.md")
        target_root = Path(f"/tmp/test_wiki/{domain}")  # 扁平: 无 compiled 层
        with pytest.raises(ValueError, match="不在.*allow-list"):
            _compiled_target_path(target_root, domain, illegal_category, raw)

    def test_accepts_legal_ai_category(self):
        """合法 ai 分类正常返回路径, 不抛异常。"""
        raw = _mock_path("/tmp/raw/hermes-session/20260620_160.md")
        target_root = Path("/tmp/test_wiki/ai")  # 扁平
        result = _compiled_target_path(target_root, "ai", "记忆系统", raw)
        assert "记忆系统" in result.parts

    def test_xiaozuowen_redirected_to_daily_info(self):
        """小作文 alias 归入「每日信息汇总」, 不创建 小作文/ 目录。"""
        raw = _mock_path("/tmp/raw/段子/2026-06-22.md")
        target_root = Path("/tmp/test_wiki/finance")  # 扁平
        result = _compiled_target_path(target_root, "finance", "小作文", raw)
        assert "每日信息汇总" in result.parts
        assert "小作文" not in result.parts


# ---------------------------------------------------------------------------
# 2. _compiled_target_dir rejects subcategory
# ---------------------------------------------------------------------------

class TestCompiledTargetDirGuard:
    def test_dir_rejects_subcategory(self):
        """_compiled_target_dir raises ValueError when subcategory is passed."""
        with pytest.raises(ValueError, match="subcategory"):
            _compiled_target_dir(
                _TARGET_ROOT, "finance", "高端制造", "军工"
            )

    def test_dir_ok_without_subcategory(self):
        """_compiled_target_dir works fine without subcategory."""
        result = _compiled_target_dir(_TARGET_ROOT, "finance", "高端制造", None)
        assert "高端制造" in str(result)


# ---------------------------------------------------------------------------
# 3. _finance_concept_wiki_stem produces flat stem
# ---------------------------------------------------------------------------

class TestFinanceConceptWikiStem:
    def test_stem_includes_subcategory(self):
        stem = _finance_concept_wiki_stem("高端制造", "军工")
        assert stem is not None
        assert "军工" in stem

    def test_stem_no_subcategory(self):
        stem = _finance_concept_wiki_stem("方法论", None)
        if stem is not None:
            assert "/" not in stem, "Stem must not contain /"

    def test_stem_no_slash(self):
        """Stem must never contain / (would create subdirectory)."""
        for cat, sub in [
            ("高端制造", "军工"),
            ("AI算力", "AI芯片"),
            ("宏观研究", "每日资讯"),
            ("新能源", "光伏"),
        ]:
            stem = _finance_concept_wiki_stem(cat, sub)
            assert stem is not None
            assert "/" not in stem, f"Stem contains /: {stem!r}"


# ---------------------------------------------------------------------------
# 4. _apply_subcategory modifies frontmatter dict (not paths)
# ---------------------------------------------------------------------------

class TestApplySubcategory:
    def test_applies_to_frontmatter(self):
        """_apply_subcategory sets subcategory in frontmatter dict."""
        fm = {}
        _apply_subcategory(fm, "军工")
        assert fm.get("subcategory") == "军工"

    def test_none_subcategory_no_op(self):
        """None subcategory should not modify frontmatter."""
        fm = {}
        _apply_subcategory(fm, None)
        assert "subcategory" not in fm


# ---------------------------------------------------------------------------
# 5. StateIndex filters deep concept paths during rebuild
# ---------------------------------------------------------------------------

class TestStateIndexDeepFilter:
    def test_is_deep_returns_true_for_concept_deep(self):
        assert StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/高端制造/军工/2025报告.md"
        )
        assert StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/AI算力/AI芯片/NVIDIA.md"
        )
        assert StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/宏观研究/每日资讯/2026-05-04.md"
        )

    def test_is_deep_returns_false_for_normal(self):
        assert not StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/高端制造/军工报告.md"
        )
        assert not StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/AI算力/NVIDIA分析.md"
        )

    def test_is_deep_returns_false_for_stock_market(self):
        """个股分析/<market>/ is expected, not deep bug."""
        assert not StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/个股分析/港股/0700.HK-腾讯.md"
        )
        assert not StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/个股分析/美股/NVDA.US.md"
        )
        assert not StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/个股分析/台湾股/2330.TW.md"
        )

    def test_is_deep_returns_false_for_non_finance(self):
        assert not StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/project/compiled/某分类/子分类/文件.md"
        )

    def test_filter_keeps_normal_paths(self):
        idx = StateIndex.__new__(StateIndex)
        assert idx._filter_deep_compiled_paths(
            "skills/rainevo/memory/macwiki/finance/高端制造/报告.md"
        )
        assert not idx._filter_deep_compiled_paths(
            "skills/rainevo/memory/macwiki/finance/高端制造/军工/报告.md"
        )


# ---------------------------------------------------------------------------
# 6. Old deep manifest records don't block compile (StateIndex tolerance)
# ---------------------------------------------------------------------------

class TestOldManifestTolerance:
    def test_rebuild_skips_deep_paths(self):
        """_rebuild_from_disk skips deep concept compiled paths."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a normal depth-2 file and a deep file
            compiled = Path(tmpdir) / "finance" / "compiled"
            cat_dir = compiled / "高端制造"
            deep_dir = cat_dir / "军工"
            deep_dir.mkdir(parents=True)
            (cat_dir / "军工_报告.md").write_text("---\n---\nNormal")
            (deep_dir / "旧深路径.md").write_text("---\n---\nDeep")

            idx = StateIndex.__new__(StateIndex)
            idx.raw_to_compiled = {}
            idx.compiled_index = {}
            idx.compiled_roots = [compiled]
            idx.autosave = False
            idx._rebuild_from_disk(Path(tmpdir))

            assert "军工_报告" in idx.compiled_index
            assert "旧深路径" not in idx.compiled_index
            assert idx._pruned_deep == 1

    def test_deep_filter_unit(self):
        """Verify _is_deep_finance_concept_path correctly identifies deep vs normal."""
        assert StateIndex._is_deep_finance_concept_path(
            "finance/compiled/高端制造/军工/旧文件.md"
        )
        assert StateIndex._is_deep_finance_concept_path(
            "skills/rainevo/memory/macwiki/finance/宏观研究/每日资讯/2026-05-04.md"
        )
        assert not StateIndex._is_deep_finance_concept_path(
            "finance/compiled/高端制造/军工报告.md"
        )
        assert not StateIndex._is_deep_finance_concept_path(
            "finance/compiled/个股分析/港股/0700.HK-腾讯.md"
        )
        assert not StateIndex._is_deep_finance_concept_path(
            "finance/compiled/AI算力/NVIDIA.md"
        )
