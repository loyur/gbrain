from __future__ import annotations

import importlib
import json
from pathlib import Path
import subprocess
import threading

from skills.rainevo.scripts.memory_consolidation.conflict_checker import (
    apply_rule_anchor_filter,
    check_conflicts,
    load_memory_rules,
)
from skills.rainevo.scripts.memory_consolidation.promotion_gate import (
    evaluate_promotion_candidate,
    should_promote_to_memory,
)
from skills.rainevo.active_context import ActiveContext
# from skills.rainevo.scripts import wiki_compile (deprecated)


def test_forget_pruned_imports_as_retired_noop() -> None:
    module = importlib.import_module("skills.rainevo.scripts.forget_pruned")

    assert hasattr(module, "run_prune")
    result = module.run_prune(dry_run=False)
    assert result["ok"] is True
    assert result["skipped"] is True
    assert result["retired"] is True
    assert result["total_candidates"] == 0
    assert result["deleted_count"] == 0


def test_memory_orchestrator_prune_is_retired_without_subprocess() -> None:
    from skills.rainevo.scripts.memory_consolidation import memory_orchestrator

    assert not hasattr(memory_orchestrator, "_prepare_prune_dry_run")

    assert memory_orchestrator.prune(
        execute=False,
        max_age_days=30,
        recall_threshold=0.1,
        limit=50,
    ) == 0


def test_generate_profile_does_not_load_ontology() -> None:
    module = importlib.import_module("skills.rainevo.scripts.memory_consolidation.generate_profile")

    assert not hasattr(module, "_load_ontology_graph")
    assert not hasattr(module, "ONTOLOGY_DIR")


def test_fusion_write_uses_rainevo_memory_engine(monkeypatch) -> None:
    module = importlib.import_module("skills.rainevo.scripts.memory_consolidation.fusion_write")

    assert not hasattr(module, "_write_to_ontology")

    def fake_write_to_rainevo(*args, **kwargs):
        return {"ok": True, "slug": "test-slug"}

    monkeypatch.setattr(module, "_write_to_rainevo", fake_write_to_rainevo)

    result = module.fusion_write(
        "测试记忆",
        source_memory_id="test:rainevo-only",
        skip_idempotency_check=True,
    )

    assert result["ok"] is True
    assert result["write_status"] == "rainevo_success"
    assert result["rainevo_ok"] is True
    assert "ontology" not in result
    assert "ontology_ok" not in result


def test_rainevo_maintain_script_has_duplicate_run_guard() -> None:
    script = Path("skills/rainevo/cron/maintain.sh").read_text(encoding="utf-8")

    assert 'mkdir "$LOCK_PATH"' in script
    assert 'rm -f "$LOCK_PATH"' in script
    assert "trap" in script
    assert "RAINEVO_MAINTAIN_MIN_INTERVAL_SECONDS" in script


def test_compiled_state_records_domain_and_category(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler

    raw_path = tmp_path / "raw" / "example.md"
    target_path = tmp_path / "compiled" / "example.md"
    raw_path.parent.mkdir()
    target_path.parent.mkdir()
    raw_path.write_text("raw content", encoding="utf-8")
    target_path.write_text("compiled content", encoding="utf-8")
    state = {}

    compiler._record_compiled_state(
        state,
        raw_path=raw_path,
        target_path=target_path,
        domain="finance",
        category="个股分析",
    )

    [record] = state["sources"].values()
    assert record["domain"] == "finance"
    assert record["category"] == "个股分析"
    assert record["content_hash"]


def test_state_index_manifest_replaces_candidate_rglob(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_root = tmp_path / "raw"
    compiled_root = tmp_path / "compiled"
    state_dir = tmp_path / "state"
    raw_path = raw_root / "example.md"
    compiled_path = compiled_root / "nested" / "example.md"
    raw_path.parent.mkdir(parents=True)
    compiled_path.parent.mkdir(parents=True)
    raw_path.write_text("raw content", encoding="utf-8")
    compiled_path.write_text("# compiled\n", encoding="utf-8")

    index = StateIndex(state_dir, compiled_roots=[compiled_root])
    assert (state_dir / "wiki_state_manifest.json").exists()
    assert index.get_compiled_for_raw("example")

    def fail_rglob(self: Path, pattern: str):
        raise AssertionError("rglob should not be used during source freshness checks")

    monkeypatch.setattr(Path, "rglob", fail_rglob)

    assert compiler._source_needs_compile(
        raw_path,
        compiled_root,
        {},
        domain="finance",
        state_index=index,
    ) is False


def test_finance_source_freshness_checks_concept_wiki_target(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_root = tmp_path / "finance" / "raw"
    compiled_root = tmp_path / "finance" / "compiled"
    raw_path = raw_root / "AI算力" / "光模块" / "memo.md"
    concept_path = compiled_root / "AI算力" / "光模块.md"
    raw_path.parent.mkdir(parents=True)
    concept_path.parent.mkdir(parents=True)
    raw_path.write_text("# 光模块\n\n光模块行业跟踪。", encoding="utf-8")
    concept_path.write_text("# 光模块\n\n## 摘要\n\n已编译。", encoding="utf-8")

    assert compiler._source_needs_compile(
        raw_path,
        compiled_root,
        {},
        domain="finance",
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_root]),
    ) is False


def test_obsidian_backup_retention_keeps_two_recent_versions(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager.core import backup_directory

    compiled = tmp_path / "compiled"
    compiled.mkdir()
    (compiled / "page.md").write_text("# page\n", encoding="utf-8")
    for timestamp in ("20260101_000000", "20260201_000000", "20260301_000000"):
        backup = tmp_path / f"compiled_backup_{timestamp}"
        backup.mkdir()
        (backup / "old.md").write_text(timestamp, encoding="utf-8")

    new_backup = backup_directory(compiled, keep_recent=2)

    backups = sorted(path.name for path in tmp_path.glob("compiled_backup_*"))
    assert backups == ["compiled_backup_20260301_000000", new_backup.name]
    assert (new_backup / "page.md").read_text(encoding="utf-8") == "# page\n"


def test_stock_merge_writes_canonical_obsidian_page(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import dump_markdown, get_domain_config, load_markdown

    raw_root = tmp_path / "raw"
    compiled_root = tmp_path / "compiled"
    raw_root.mkdir()
    raw_a = raw_root / "300750.SZ-宁德时代.md"
    raw_b = raw_root / "sz300750-宁德时代.from_sources.md"
    raw_a.write_text("# 宁德时代\n\n2026-05-02 订单与产能信息。", encoding="utf-8")
    raw_b.write_text("# 宁德时代补充\n\n研报观点与风险提示。", encoding="utf-8")
    sector_page = compiled_root / "新能源板块" / "sectors-new-energy.md"
    sector_page.parent.mkdir(parents=True)
    sector_page.write_text(
        dump_markdown(
            {
                "title": "新能源板块",
                "type": "compiled",
                "domain": "finance",
                "category": "新能源板块",
                "related_stocks": ["300750.SZ-宁德时代"],
                "generated_by": "wiki_manager",
            },
            "# 新能源板块\n",
        ),
        encoding="utf-8",
    )

    def fake_llm(*args, **kwargs):
        return "# 宁德时代\n\n## 摘要\n\n新能源龙头。\n", []

    monkeypatch.setattr(compiler, "call_with_fallback", fake_llm)
    monkeypatch.setenv("WIKI_COMPILE_QUALITY_GATE", "shadow")
    state: dict = {}
    result = compiler._process_stock_raw_group(
        [raw_a, raw_b],
        get_domain_config("finance"),
        raw_root,
        compiled_root,
        None,
        state,
        threading.Lock(),
        False,
    )

    assert result["merged"] is True
    target_path = Path(result["compiled"])
    if not target_path.is_absolute():
        target_path = compiler.WIKI_ROOT / result["compiled"]
    frontmatter, body = load_markdown(target_path)
    provenance = frontmatter["provenance"]
    assert frontmatter["page_kind"] == "canonical_stock"
    assert frontmatter["stock_code"] == "300750.SZ"
    assert frontmatter["stock_name"] == "宁德时代"
    assert provenance["aggregation_policy"] == "canonical_stock_timeline"
    assert provenance["source_count"] == 2
    assert len(provenance["source_hashes"]) == 2
    assert "## 当前有效结论" in body
    assert "## 时间线" in body
    assert "2026-05-02" in body
    assert "## 来源锚点" in body
    assert "[S1]" in body and "[S2]" in body
    assert "## 关联知识" in body
    assert "所属板块" in body
    assert "新能源板块" in body
    assert "## 冲突与待核实" in body
    assert all(record["compiled"] == result["compiled"] for record in state["sources"].values())


def test_compile_routes_content_matched_raw_to_existing_canonical_stock(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import dump_markdown, get_domain_config, load_markdown

    raw_root = tmp_path / "raw"
    compiled_root = tmp_path / "compiled"
    raw_root.mkdir()

    canonical = compiled_root / "个股分析" / "新能源" / "300750.SZ-宁德时代.md"
    canonical.parent.mkdir(parents=True)
    canonical.write_text(
        dump_markdown(
            {
                "title": "宁德时代",
                "type": "compiled",
                "domain": "finance",
                "category": "个股分析",
                "subcategory": "新能源",
                "page_kind": "canonical_stock",
                "stock_code": "300750.SZ",
                "stock_name": "宁德时代",
                "provenance": {
                    "workflow": "wiki_manager.compile_stock_merge",
                    "raw_files": [],
                    "source_count": 0,
                },
            },
            "# 宁德时代\n\n## Manual Notes\n",
        ),
        encoding="utf-8",
    )

    raw = raw_root / "市场热点" / "news_data-2026-05-22-宁德时代订单跟踪.md"
    raw.parent.mkdir()
    raw.write_text(
        "# 宁德时代订单跟踪\n\n宁德时代储能订单继续增长，需跟踪毛利率变化。\n",
        encoding="utf-8",
    )

    def fake_llm(*args, **kwargs):
        return "# 宁德时代\n\n## 摘要\n\n宁德时代储能订单信息更新。\n", "fake"

    monkeypatch.setattr(compiler, "call_with_fallback", fake_llm)
    monkeypatch.setenv("WIKI_COMPILE_QUALITY_GATE", "shadow")

    stock_groups, non_stock_files = compiler._group_compile_inputs(
        [raw],
        [raw],
        get_domain_config("finance"),
        compiled_root,
    )
    assert non_stock_files == []
    assert stock_groups == [[raw]]

    result = compiler._process_stock_raw_group(
        stock_groups[0],
        get_domain_config("finance"),
        raw_root,
        compiled_root,
        None,
        {},
        threading.Lock(),
        False,
    )
    assert result["compiled"].endswith("compiled/个股分析/新能源/300750.SZ-宁德时代.md")
    assert not (compiled_root / "市场热点" / raw.name).exists()

    frontmatter, body = load_markdown(canonical)
    assert frontmatter["page_kind"] == "canonical_stock"
    assert frontmatter["stock_code"] == "300750.SZ"
    assert frontmatter["provenance"]["raw_files"] == [_wiki_rel(raw)]
    assert "宁德时代储能订单" in body


def test_stock_code_detection_does_not_match_url_shtml_suffix() -> None:
    from skills.rainevo.wiki_manager.stock_merge import _stock_codes_in_text

    assert _stock_codes_in_text("https://finance.sina.com.cn/wm/2026-05-19/doc-inhymivp7523881.shtml") == []
    assert _stock_codes_in_text("$湖北宜化(SZ000422)$ 电子化学品产能落地") == ["000422.SZ"]


def test_compile_plan_only_creates_plan_without_llm(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager import planner
    from skills.rainevo.wiki_manager.core import DomainConfig

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_dir.mkdir(parents=True)
    raw_path = raw_dir / "AI算力" / "算力更新.md"
    raw_path.parent.mkdir()
    raw_path.write_text("# 算力更新\n\n行业需求增长。", encoding="utf-8")

    def fail_llm(*_args, **_kwargs):
        raise AssertionError("plan-only must not call LLM")

    monkeypatch.setattr(compiler, "call_with_fallback", fail_llm)
    monkeypatch.setattr(compiler, "CompilePlanner", lambda: planner.CompilePlanner(tmp_path / "state" / "compile_plans"))

    result = compiler.compile_domain(
        DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("AI算力",),
        ),
        raw_dir=raw_dir,
        compiled_dir=compiled_dir,
        run_id="plan-only-test",
        plan_only=True,
        dry_run=True,
    )

    assert result["plan_only"] is True
    assert result["attempted_jobs"] == 0
    assert result["plan_summary"]["pending"] == 1
    assert Path(result["plan_path"]).exists()
    assert not list(compiled_dir.rglob("*.md"))


def test_compile_plan_since_accepts_timezone_aware_iso(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager import planner
    from skills.rainevo.wiki_manager.core import DomainConfig

    raw_dir = tmp_path / "ai" / "raw"
    compiled_dir = tmp_path / "ai" / "compiled"
    raw_dir.mkdir(parents=True)
    raw_path = raw_dir / "AI技术与模型" / "source.md"
    raw_path.parent.mkdir()
    raw_path.write_text("# Source\n\nRainevo aware since.", encoding="utf-8")

    monkeypatch.setattr(compiler, "CompilePlanner", lambda: planner.CompilePlanner(tmp_path / "state" / "compile_plans"))

    result = compiler.compile_domain(
        DomainConfig(
            domain="ai",
            root_dir=tmp_path / "ai",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "ai" / "index.md",
            root_log=tmp_path / "ai" / "log.md",
            categories=("AI技术与模型",),
        ),
        raw_dir=raw_dir,
        compiled_dir=compiled_dir,
        category="AI技术与模型",
        since="2000-01-01T00:00:00+00:00",
        run_id="aware-since-test",
        plan_only=True,
        dry_run=True,
    )

    assert result["plan_only"] is True
    assert result["plan_summary"]["pending"] == 1


def test_compile_plan_source_info_exposes_stock_and_concept_targets(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_dir.mkdir(parents=True)
    raw_path = raw_dir / "个股分析" / "300750.SZ-宁德时代.md"
    raw_path.parent.mkdir()
    raw_path.write_text("# 宁德时代AI服务器供应链\n\n300750.SZ 宁德时代与AI服务器液冷供应链跟踪。", encoding="utf-8")

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("AI算力", "个股分析"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "个股分析"
    assert {item["kind"] for item in info["target_candidates"]} == {"stock", "concept"}
    concept = next(item for item in info["target_candidates"] if item["kind"] == "concept")
    assert concept["category"] == "AI算力"
    assert concept["subcategory"] == "AI服务器"
    assert concept["target_path"].endswith("/AI算力/AI服务器.md")
    assert "/AI算力/AI服务器/" not in concept["target_path"]


def test_compile_plan_source_info_routes_non_stock_concept_out_of_stock_parent(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "finance_raw" / "个股分析" / "ima-2026-05-20-AI应用行业报告.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# AI应用行业报告\n\n企业级 AI 应用和大模型落地。", encoding="utf-8")

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("AI算力", "个股分析"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "AI算力"
    assert len(info["target_candidates"]) == 1
    candidate = info["target_candidates"][0]
    assert candidate["kind"] == "concept"
    assert candidate["category"] == "AI算力"
    assert candidate["subcategory"] == "AI产业"
    assert candidate["mode"] == "extract_concept"
    assert candidate["target_path"].endswith("/finance/compiled/AI算力/AI产业.md")
    assert "/AI算力/AI产业/" not in candidate["target_path"]


def test_compile_plan_source_info_keeps_invalid_finance_category_pending(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "QMT实盘" / "交易策略" / "qmt-automation-loop.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(
        "---\ncategory: learnings\n---\n# QMT automation loop\n\nQMT 实盘策略和 xtquant 通信链路。\n",
        encoding="utf-8",
    )

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("QMT实盘", "行业基本面研究"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "pending"
    assert info["pending_reason"] == "finance_category_unresolved"
    assert info["target_candidates"] == []


def test_compile_plan_source_info_keeps_qmt_candidate_out_of_research(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "交易规则" / "交易策略" / "qmt-automation-loop.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# QMT automation loop\n\nQMT 实盘策略和 xtquant 通信链路。\n", encoding="utf-8")

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("交易规则", "AI算力"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "交易规则"
    assert info["target_candidates"][0]["category"] == "交易规则"
    assert info["target_candidates"][0]["subcategory"] == "交易策略"


def test_compile_plan_source_info_uses_frontmatter_tags_for_stock_concept_target(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "个股分析" / "NVDA.US-英伟达.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(
        "---\ntitle: 英伟达\ntags: [个股, 美股, AI芯片]\n---\n# 英伟达\n\n汇丰银行分析师上调评级。\n",
        encoding="utf-8",
    )

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("AI算力", "金融地产", "个股分析"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    concepts = [item for item in info["target_candidates"] if item["kind"] == "concept"]
    assert info["category"] == "个股分析"
    assert concepts
    assert concepts[0]["category"] == "AI算力"
    assert concepts[0]["subcategory"] == "AI芯片"


def test_stock_merge_appends_stock_note_to_concept_wiki(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.stock_merge import _append_stock_concept_targets

    target_root = tmp_path / "finance" / "compiled"
    raw_path = tmp_path / "finance" / "raw" / "个股分析" / "300750.SZ-宁德时代.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# 宁德时代\n\n宁德时代与 AI 服务器液冷供应链跟踪。", encoding="utf-8")
    concept_path = target_root / "AI算力" / "液冷.md"

    target = {
        "raw": str(raw_path),
        "category": "AI算力",
        "subcategory": "液冷",
        "compiled": str(concept_path),
        "mode": "extract_concept",
    }
    loaded = [{
        "raw_path": raw_path,
        "title": "宁德时代液冷供应链",
        "body": "宁德时代与 AI 服务器液冷供应链跟踪。",
    }]
    config = DomainConfig(
        domain="finance",
        root_dir=tmp_path / "finance",
        raw_dir=tmp_path / "finance" / "raw",
        compiled_dir=target_root,
        root_index=tmp_path / "finance" / "index.md",
        root_log=tmp_path / "finance" / "log.md",
        categories=("AI算力", "个股分析"),
    )

    updated = _append_stock_concept_targets(
        [target],
        loaded,
        target_root=target_root,
        config=config,
        code="300750.SZ",
        name="宁德时代",
        dry_run=False,
    )
    _append_stock_concept_targets(
        [target],
        loaded,
        target_root=target_root,
        config=config,
        code="300750.SZ",
        name="宁德时代",
        dry_run=False,
    )

    body = concept_path.read_text(encoding="utf-8")
    assert updated == [target]
    assert "## 个股关联编译记录" in body
    assert "300750.SZ-宁德时代" in body
    assert body.count("来源：") == 1


def test_stock_merge_recognizes_us_ticker_raw_path(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager.stock_merge import _stock_identity_from_raw_content

    raw_path = tmp_path / "finance" / "raw" / "个股分析" / "NVDA.US-英伟达.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# NVDA.US-英伟达\n\n英伟达 GPU。", encoding="utf-8")

    assert _stock_identity_from_raw_content(raw_path) == ("NVDA.US", "英伟达")


def test_stock_merge_recognizes_bare_us_ticker_under_stock_parent(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager.stock_merge import _stock_identity_from_raw_content

    raw_path = tmp_path / "finance" / "raw" / "个股分析" / "汽车" / "tsls-特斯拉1倍做空股票ETF.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# 特斯拉1倍做空股票ETF (tsls)\n\nRFID 与传感协同研讨会。", encoding="utf-8")

    assert _stock_identity_from_raw_content(raw_path) == ("TSLS.US", "特斯拉1倍做空股票ETF")


def test_stock_merge_note_files_not_misidentified_as_bare_us_ticker(tmp_path: Path) -> None:
    """Regression: filenames like 'note-个股-捷佳伟创...' must NOT be matched as NOTE.US."""
    from skills.rainevo.wiki_manager.stock_merge import _stock_identity_from_raw_path

    # Six real note files that were previously misidentified as NOTE.US
    note_stems = [
        "note-个股-广发机械-捷佳伟创业绩快报-25q4受减值影响-期待行业好转",
        "note-个股-捷佳伟创-300724-下一个可能性很高的风口-钙钛矿",
        "note-个股-捷佳伟创-柔性钙钛矿量产设备首单落地-薄膜路线加速打开太空与高端应用场景-名",
        "note-个股-捷佳伟创最新交流纪要",
        "note-个股-领益智造-sz002600-ai服务器液冷进入兑现期",
        "note-个股-领益智造会议要点",
    ]
    for stem in note_stems:
        raw_path = tmp_path / "finance" / "raw" / "个股分析" / f"{stem}.md"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(f"# {stem}\n\n内容。", encoding="utf-8")
        assert _stock_identity_from_raw_path(raw_path) is None, (
            f"{stem} should not be identified as a US ticker"
        )

    # Also test via _stock_group_key (the higher-level function)
    from skills.rainevo.wiki_manager.stock_merge import _stock_group_key

    raw_path = tmp_path / "finance" / "raw" / "个股分析" / "note-个股-捷佳伟创最新交流纪要.md"
    assert _stock_group_key(raw_path) is None


def test_compile_plan_stock_concept_candidate_ignores_body_only_weak_concept(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "个股分析" / "汽车" / "tsls-特斯拉1倍做空股票ETF.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(
        "---\ntitle: 特斯拉1倍做空股票ETF\ntags: [个股分析, tsls]\n---\n# 特斯拉1倍做空股票ETF\n\nRFID、传感、智能零售和物流应用。\n",
        encoding="utf-8",
    )

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("消费医药", "个股分析"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "个股分析"
    assert [item["kind"] for item in info["target_candidates"]] == ["stock"]
    assert info["target_candidates"][0]["stock_code"] == "TSLS.US"


def test_compile_plan_industry_report_does_not_become_stock_from_body_code_only(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "个股分析" / "ima-2026-05-20-全球AI应用产品梳理.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# 全球AI应用产品梳理\n\n报告正文偶然提到 000300.SH，但主题是 AI 应用产业。", encoding="utf-8")

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("AI算力", "个股分析"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "AI算力"
    assert [item["kind"] for item in info["target_candidates"]] == ["concept"]
    assert info["target_candidates"][0]["subcategory"] == "AI产业"


def test_compile_plan_source_report_ignores_report_title_stock_code(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import DomainConfig
    from skills.rainevo.wiki_manager.state_index import StateIndex

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_path = raw_dir / "AI算力" / "ima-2026-05-20-全球AI应用产品梳理.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(
        "---\ntitle: 全球AI应用产品梳理：模型能力持续迭代.pdf\ntype: source\ncategory: AI算力\nstock_code: 000300.SH\nstock_name: 全球AI应用产品梳理：模型能力持续迭代\n---\n# 全球AI应用产品梳理\n\nAI 应用产业研究。\n",
        encoding="utf-8",
    )

    info = compiler._compile_plan_source_info(
        raw_path,
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("AI算力", "个股分析"),
        ),
        source_root=raw_dir,
        target_root=compiled_dir,
        category=None,
        state_index=StateIndex(tmp_path / "state", compiled_roots=[compiled_dir]),
    )

    assert info["category"] == "AI算力"
    assert [item["kind"] for item in info["target_candidates"]] == ["concept"]
    assert info["target_candidates"][0]["subcategory"] == "AI产业"


def test_stock_raw_groups_uses_persistent_identity_cache(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import stock_merge

    raw = tmp_path / "finance" / "raw" / "个股分析" / "300750.SZ-宁德时代.md"
    raw.parent.mkdir(parents=True)
    raw.write_text("# 宁德时代\n\n订单更新。", encoding="utf-8")
    compiled_root = tmp_path / "finance" / "compiled"
    compiled_root.mkdir(parents=True)

    calls = {"count": 0}
    original = stock_merge._stock_identities_from_raw_content

    def wrapped(*args, **kwargs):
        calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(stock_merge, "WORKSPACE_ROOT", tmp_path)
    monkeypatch.setattr(stock_merge, "_stock_identities_from_raw_content", wrapped)

    first = stock_merge._stock_raw_groups([raw], compiled_root)
    second = stock_merge._stock_raw_groups([raw], compiled_root)

    assert first == second == {"300750.SZ": [raw]}
    assert calls["count"] == 1
    assert (tmp_path / "state" / "wiki_raw_stock_index_finance.json").exists()


def test_stock_raw_groups_does_not_assign_body_mentions_to_other_stock(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import stock_merge
    from skills.rainevo.wiki_manager.renderer import dump_markdown

    raw_root = tmp_path / "finance" / "raw" / "个股分析"
    compiled_root = tmp_path / "finance" / "compiled" / "个股分析"
    raw_root.mkdir(parents=True)
    compiled_root.mkdir(parents=True)

    (compiled_root / "000166.SZ-申万宏源.md").write_text(
        dump_markdown(
            {
                "title": "申万宏源 (000166.SZ)",
                "page_kind": "canonical_stock",
                "stock_code": "000166.SZ",
                "stock_name": "申万宏源",
            },
            "# 申万宏源\n",
        ),
        encoding="utf-8",
    )
    (compiled_root / "002600.SZ-领益智造.md").write_text(
        dump_markdown(
            {
                "title": "领益智造 (002600.SZ)",
                "page_kind": "canonical_stock",
                "stock_code": "002600.SZ",
                "stock_name": "领益智造",
            },
            "# 领益智造\n",
        ),
        encoding="utf-8",
    )

    raw = raw_root / "000166.SZ-申万宏源.md"
    raw.write_text(
        "# 申万宏源\n\n申万宏源报告正文提到领益智造、机器人和液冷产业链，但本 raw 的主股票是申万宏源。",
        encoding="utf-8",
    )

    stock_merge._canonical_stock_pages.cache_clear()
    stock_merge._canonical_stock_name_index.cache_clear()
    monkeypatch.setattr(stock_merge, "WORKSPACE_ROOT", tmp_path)

    groups = stock_merge._stock_raw_groups([raw], tmp_path / "finance" / "compiled")

    assert groups == {"000166.SZ": [raw]}


def test_stock_source_summary_body_is_filtered_to_target_stock() -> None:
    from skills.rainevo.wiki_manager.stock_merge import _filter_stock_source_summary_body

    body = """## 原始内容 (trades.xlsx)

成交日期 | 成交时间 | 证券代码 | 证券名称 | 交易类别
2026-05-26 | 09:54:58 | 002600 | 领益智造 | 买入担保品
2026-05-26 | 09:42:52 | 300724 | 捷佳伟创 | 融资开仓
2026-05-21 | 09:50:17 | 300115 | 长盈精密 | 融资开仓
2026-05-21 | 09:49:55 | 002600 | 领益智造 | 卖出担保品
"""

    filtered = _filter_stock_source_summary_body(
        body,
        {"type": "source-summary", "related_stocks": ["002600.SZ"]},
        stock_code="002600.SZ",
        stock_name="领益智造",
    )

    assert "领益智造" in filtered
    assert "002600" in filtered
    assert "捷佳伟创" not in filtered
    assert "长盈精密" not in filtered
    assert "已过滤" in filtered


def _wiki_rel(path: Path) -> str:
    from skills.rainevo.wiki_manager.renderer import _wiki_relative

    return _wiki_relative(path)


def test_compile_enrichment_adds_timeline_and_real_cross_links(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import dump_markdown, get_domain_config, load_markdown

    raw_root = tmp_path / "raw"
    compiled_root = tmp_path / "compiled"
    raw_root.mkdir()
    raw_path = raw_root / "sectors-ai-compute.md"
    raw_path.write_text(
        "---\n"
        "title: AI算力动态\n"
        "date: 2026-05-01\n"
        "related_stocks:\n"
        "  - 300308.SZ-中际旭创\n"
        "---\n"
        "# AI算力动态\n\n"
        "2026年5月2日，算力链景气度继续提升。\n",
        encoding="utf-8",
    )
    (compiled_root / "AI板块").mkdir(parents=True)
    (compiled_root / "index.md").write_text("# Finance Index\n", encoding="utf-8")
    (compiled_root / "AI板块" / "index.md").write_text("# AI板块索引\n", encoding="utf-8")
    stock_page = compiled_root / "个股分析" / "300308.SZ-中际旭创.md"
    stock_page.parent.mkdir(parents=True)
    stock_page.write_text(
        dump_markdown(
            {
                "title": "中际旭创",
                "type": "compiled",
                "domain": "finance",
                "category": "个股分析",
                "stock_code": "300308.SZ",
            },
            "# 中际旭创\n",
        ),
        encoding="utf-8",
    )

    def fake_llm(*args, **kwargs):
        return "# AI算力动态\n\n## 摘要\n\n算力链动态。\n\n## 来源锚点\n\n- raw\n\n## 板块归类\n\n- 当前板块：AI板块\n", []

    monkeypatch.setattr(compiler, "call_with_fallback", fake_llm)
    monkeypatch.setenv("WIKI_COMPILE_QUALITY_GATE", "shadow")
    state: dict = {}
    result = compiler._process_raw_file(
        raw_path,
        get_domain_config("finance"),
        raw_root,
        compiled_root,
        "AI板块",
        state,
        threading.Lock(),
        False,
    )

    target_path = Path(result["compiled"])
    if not target_path.is_absolute():
        target_path = compiler.WIKI_ROOT / result["compiled"]
    _, body = load_markdown(target_path)
    assert "## 时间线" in body
    assert "2026-05-01" in body
    assert "2026-05-02" in body
    assert "## 关联知识" in body
    assert "领域索引" in body
    assert "分类索引" in body
    assert "关联个股" in body
    assert "中际旭创" in body
    assert "[S1]" in body


def test_finance_process_raw_file_writes_to_subcategory(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import compiler
    from skills.rainevo.wiki_manager.core import get_domain_config

    raw_root = tmp_path / "raw"
    compiled_root = tmp_path / "compiled"
    raw_path = raw_root / "宏观研究" / "ima-券商策略研报.md"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("# 券商策略研报\n\n行业专题研究。", encoding="utf-8")

    def fake_llm(*args, **kwargs):
        return "# 券商策略研报\n\n## 摘要\n\n研报摘要。\n", "fake"

    monkeypatch.setattr(compiler, "call_with_fallback", fake_llm)
    monkeypatch.setenv("WIKI_COMPILE_QUALITY_GATE", "shadow")
    result = compiler._process_raw_file(
        raw_path,
        get_domain_config("finance"),
        raw_root,
        compiled_root,
        None,
        {},
        threading.Lock(),
        False,
    )

    assert result["subcategory"] == "券商研报"
    assert Path(result["compiled"]) == compiled_root / "宏观研究" / "券商研报.md"
    assert (compiled_root / "宏观研究" / "券商研报.md").exists()


def test_compile_enrichment_normalizes_source_heading_alias(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler

    raw_path = tmp_path / "raw" / "source.md"
    raw_path.parent.mkdir()
    raw_path.write_text("# 来源\n\n## 材料\n- 原始材料。", encoding="utf-8")
    target_root = tmp_path / "compiled"
    target_path = target_root / "AI板块" / "source.md"
    target_path.parent.mkdir(parents=True)

    generated = (
        "# 来源\n\n"
        "## 材料\n\n"
        "- [S1] 原始材料。\n\n"
        "## 当前有效结论\n\n"
        "- 仅基于 [S1]。\n\n"
        "## 时间线\n\n"
        "- [S1] 未提供日期。\n\n"
        "## 冲突与待核实\n\n"
        "- 暂无。"
    )

    body = compiler._enrich_compiled_body(
        generated,
        target_root=target_root,
        target_path=target_path,
        category="AI板块",
        frontmatter={},
        source_infos=[
            {
                "raw_path": raw_path,
                "frontmatter": {},
                "body": raw_path.read_text(encoding="utf-8"),
                "title": "来源",
                "category": "AI板块",
            }
        ],
    )

    assert "## 来源锚点" in body
    assert "## 材料" not in body
    assert body.count("## 来源锚点") == 1


def test_compile_enrichment_fills_empty_required_sections(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler

    raw_path = tmp_path / "raw" / "risk.md"
    raw_path.parent.mkdir()
    raw_path.write_text("# 风险材料\n\n素材存在冲突，待核实。", encoding="utf-8")
    target_path = tmp_path / "compiled" / "AI板块" / "risk.md"
    target_path.parent.mkdir(parents=True)

    body = compiler._enrich_compiled_body(
        "# 风险材料\n\n## 摘要\n\n素材不足。\n\n## 来源锚点\n\n## 板块归类\n\n## 冲突与待核实\n",
        target_root=tmp_path / "compiled",
        target_path=target_path,
        category="AI板块",
        frontmatter={},
        source_infos=[
            {
                "raw_path": raw_path,
                "frontmatter": {},
                "body": raw_path.read_text(encoding="utf-8"),
                "title": "风险材料",
                "category": "AI板块",
            }
        ],
    )

    assert "## 来源锚点" in body
    assert "[S1]" in body
    assert "## 板块归类" in body
    assert "- 当前板块：AI板块" in body
    assert "## 冲突与待核实" in body
    assert "正文包含风险词" in body


def test_stock_canonical_sections_normalize_source_heading_alias(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import compiler

    raw_path = tmp_path / "raw" / "300750.SZ-宁德时代.md"
    raw_path.parent.mkdir()
    raw_path.write_text("# 宁德时代\n\n## 摘录\n- 订单信息。", encoding="utf-8")
    generated = (
        "# 宁德时代\n\n"
        "## 摘录\n\n"
        "- [S1] 订单信息。\n\n"
        "## 当前有效结论\n\n"
        "- 仅基于 [S1]。\n\n"
        "## 时间线\n\n"
        "- [S1] 未提供日期。\n\n"
        "## 冲突与待核实\n\n"
        "- 暂无。"
    )

    body = compiler._ensure_stock_canonical_sections(
        generated,
        [
            {
                "raw_path": raw_path,
                "frontmatter": {},
                "body": raw_path.read_text(encoding="utf-8"),
                "title": "宁德时代",
                "category": "个股分析",
            }
        ],
    )

    assert "## 来源锚点" in body
    assert "## 摘录" not in body
    assert body.count("## 来源锚点") == 1


def test_wiki_index_uses_stable_stock_source_memory_id() -> None:
    module = importlib.import_module("skills.rainevo.scripts.index_memory")

    source_memory_id = module._source_memory_id_for_doc(
        domain="finance",
        slug="300750.SZ-宁德时代",
        frontmatter={"page_kind": "canonical_stock", "stock_code": "300750.SZ"},
    )

    assert source_memory_id == "wiki-finance-stock-300750.SZ"


def test_compile_prompt_loads_category_overlay() -> None:
    from skills.rainevo.wiki_manager import compiler

    prompt = compiler._load_prompt("finance", "个股分析")

    assert "你是 Finance Wiki 编译器" in prompt
    assert "目录模板：个股分析" in prompt
    assert "canonical_stock" in prompt


def test_compile_prompt_falls_back_to_domain_template_for_unknown_category() -> None:
    from skills.rainevo.wiki_manager import compiler

    prompt = compiler._load_prompt("ai", "不存在目录")

    assert "你是 AI Wiki 编译器" in prompt
    assert "目录模板：不存在目录" not in prompt


def test_wiki_pipeline_passes_context_seed_to_compile_gate() -> None:
    script = Path("skills/rainevo/cron/wiki_pipeline.sh").read_text(encoding="utf-8")

    assert "CONTEXT_SEED" in script
    assert "--context-seed" in script
    assert "templates/dispatch-seed-rainevo.md" in script


def test_wiki_pipeline_lock_contention_is_skipped_not_failed() -> None:
    script = Path("skills/rainevo/cron/wiki_pipeline.sh").read_text(encoding="utf-8")

    assert 'write_status "skipped" "lock" 0 0' in script
    assert "Another wiki_pipeline instance for '$DOMAIN' is running, skip." in script
    assert "exit 0" in script


def test_wiki_pipeline_logs_full_dates_and_lock_owner() -> None:
    script = Path("skills/rainevo/cron/wiki_pipeline.sh").read_text(encoding="utf-8")

    assert "RUN_ID=" in script
    assert "LOCK_INFO=" in script
    assert "run_id=$RUN_ID" in script
    assert "pid=$$" in script
    assert "$(date '+%F %T')" in script
    assert "cleanup_stale_lock" in script


def test_wiki_pipeline_existing_lock_returns_skipped_state(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".wiki_pipeline_lock_ai").mkdir()

    result = subprocess.run(
        ["bash", "skills/rainevo/cron/wiki_pipeline.sh", "ai"],
        check=False,
        cwd=Path.cwd(),
        env={"WORKSPACE": str(workspace), "PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0
    state = json.loads((workspace / ".wiki_pipeline_state_ai.json").read_text(encoding="utf-8"))
    assert state["status"] == "skipped"
    assert state["step"] == "lock"
    assert state["exit_code"] == 0
    assert "running, skip" in result.stdout


def test_prompt_template_audit_covers_all_fixed_categories() -> None:
    module = importlib.import_module("skills.rainevo.wiki_manager.prompt_template_audit")

    report = module.audit_prompt_templates()

    assert report["ok"] is True
    assert report["summary"]["missing_domain_templates"] == 0
    assert report["summary"]["missing_category_templates"] == 0
    assert report["summary"]["invalid_category_templates"] == 0
    assert report["summary"]["cron_context_seed_ok"] is True


def test_compiled_quality_audit_flags_review_candidates(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import wiki_compiled_quality_audit as audit
    from skills.rainevo.wiki_manager.core import dump_markdown

    compiled = tmp_path / "finance" / "compiled" / "个股分析"
    compiled.mkdir(parents=True)
    bad_page = compiled / "300750.SZ-宁德时代.md"
    bad_page.write_text(
        dump_markdown(
            {
                "title": "宁德时代",
                "type": "compiled",
                "domain": "finance",
                "category": "个股分析",
                "page_kind": "canonical_stock",
                "stock_code": "300750.SZ",
                "stock_name": "宁德时代",
                "provenance": {
                    "workflow": "wiki_manager.compile_stock_merge",
                    "raw_files": ["missing/raw-a.md", "missing/raw-b.md"],
                    "source_count": 2,
                },
            },
            "# 宁德时代\n\n## 摘要\n\n旧材料显示存在冲突，但没有来源编号。\n",
        ),
        encoding="utf-8",
    )

    report = audit.audit_compiled_paths({"finance": [bad_page]}, sample_limit=5)

    issue_types = {issue["type"] for issue in report["issues"]}
    assert "missing_required_section" in issue_types
    assert "canonical_missing_source_anchor" in issue_types
    assert report["summary"]["review_candidates"] == 1
    assert report["samples"][0]["path"].endswith("300750.SZ-宁德时代.md")


def test_compiled_quality_audit_skips_generated_index_pages(tmp_path: Path, monkeypatch) -> None:
    from skills.rainevo.wiki_manager import wiki_compiled_quality_audit as audit

    compiled = tmp_path / "ai" / "compiled"
    compiled.mkdir(parents=True)
    for filename in ("index.md", "_index.md", "hot.md", "log.md", "agent-pattern.md"):
        (compiled / filename).write_text("# test\n", encoding="utf-8")

    class Config:
        compiled_dir = compiled

    monkeypatch.setattr(audit, "get_domain_config", lambda domain: Config())

    paths = audit._iter_compiled_paths("ai")

    assert [path.name for path in paths] == ["agent-pattern.md"]


def test_consistency_check_validates_canonical_stock_raw_files(tmp_path: Path) -> None:
    from skills.rainevo.wiki_manager import wiki_consistency_check as check
    from skills.rainevo.wiki_manager.core import DomainConfig, dump_markdown

    raw_dir = tmp_path / "finance" / "raw"
    compiled_dir = tmp_path / "finance" / "compiled"
    raw_dir.mkdir(parents=True)
    (compiled_dir / "个股分析").mkdir(parents=True)
    raw_a = raw_dir / "300750.SZ-宁德时代.md"
    raw_b = raw_dir / "sz300750-宁德时代.from_sources.md"
    raw_a.write_text("# 宁德时代\n\n订单与产能信息。", encoding="utf-8")
    raw_b.write_text("# 宁德时代补充\n\n研报观点。", encoding="utf-8")
    raw_refs = [str(raw_a), str(raw_b)]
    compiled_path = compiled_dir / "个股分析" / "300750.SZ-宁德时代.md"
    compiled_path.write_text(
        dump_markdown(
            {
                "title": "宁德时代",
                "type": "compiled",
                "domain": "finance",
                "category": "个股分析",
                "page_kind": "canonical_stock",
                "stock_code": "300750.SZ",
                "stock_name": "宁德时代",
                "sources": raw_refs,
                "provenance": {
                    "workflow": "wiki_manager.compile_stock_merge",
                    "raw_file": raw_refs[0],
                    "raw_files": raw_refs,
                    "source_count": 2,
                },
            },
            "# 宁德时代\n\n"
            "## 当前有效结论\n\n- 结论 [S1]\n\n"
            "## 时间线\n\n- [S1] 订单\n- [S2] 研报\n\n"
            "## 来源锚点\n\n- [S1] 300750.SZ-宁德时代.md\n- [S2] sz300750-宁德时代.from_sources.md\n\n"
            "## 冲突与待核实\n\n- 暂无。\n",
        ),
        encoding="utf-8",
    )

    ctx = check.DomainContext(
        config=DomainConfig(
            domain="finance",
            root_dir=tmp_path / "finance",
            raw_dir=raw_dir,
            compiled_dir=compiled_dir,
            root_index=tmp_path / "finance" / "index.md",
            root_log=tmp_path / "finance" / "log.md",
            categories=("个股分析",),
        ),
        raw_files=[raw_a, raw_b],
        compiled_files=[compiled_path],
        state={"sources": {}},
    )
    result = check.CheckResult(domains=["finance"])

    check.check_canonical_stock_pages(result, ctx)

    assert result.errors == 0
    assert result.warnings == 0
    assert result.checks[0].status == "pass"


def test_should_promote_to_memory_requires_heat_and_cross_session_stability() -> None:
    entries = [
        {"source_memory_id": "fact:stable", "session_id": "s1", "query_hash": "q1"},
        {"source_memory_id": "fact:stable", "session_id": "s2", "query_hash": "q2"},
        {"source_memory_id": "fact:stable", "session_id": "s3", "query_hash": "q3"},
    ]

    evaluation = evaluate_promotion_candidate(
        "fact:stable",
        hotspot_score=0.82,
        recall_entries=entries,
    )
    assert evaluation["should_promote"] is True
    assert evaluation["stable_session_count"] == 3
    assert should_promote_to_memory(
        "fact:stable",
        hotspot_score=0.82,
        recall_entries=entries,
    ) is True

    assert should_promote_to_memory(
        "fact:stable",
        hotspot_score=0.79,
        recall_entries=entries,
    ) is False
    assert should_promote_to_memory(
        "fact:stable",
        hotspot_score=0.82,
        recall_entries=entries[:2],
    ) is False


def test_active_context_only_enqueues_on_drain(tmp_path: Path, monkeypatch) -> None:
    collected = []

    def fake_enqueue(text: str, **kwargs):
        collected.append({"text": text, **kwargs})
        return {"ok": True, "source_memory_id": kwargs.get("source_memory_id") or "generated"}

    monkeypatch.setattr("skills.rainevo.active_context.enqueue_fusion_candidate", fake_enqueue)

    context = ActiveContext("session-123", storage_dir=tmp_path)
    context.push("第一条消息", source_memory_id="fact:1")
    context.push("第二条消息", source_memory_id="fact:2")
    context.push("第三条消息", source_memory_id="fact:3")

    assert len(context.get()) == 3
    assert collected == []

    result = context.drain_to_fusion()
    assert result["ok"] is True
    assert result["drained"] == 3
    assert len(collected) == 3
    assert context.get() == []


def test_rule_anchor_filters_port_fact_when_memory_requires_ssh(tmp_path: Path) -> None:
    memory_path = tmp_path / "MEMORY.md"
    memory_path.write_text("- 铁律：SSH查QMT，禁止走5001端口\n", encoding="utf-8")
    load_memory_rules.cache_clear()

    raw_hits = [
        {
            "id": "bad-1",
            "memory": "请用5001端口访问QMT",
            "score": 0.9,
            "metadata": {"source_memory_id": "fact:bad"},
        },
        {
            "id": "good-1",
            "memory": "QMT排障时先走SSH登录目标机器",
            "score": 0.8,
            "metadata": {"source_memory_id": "fact:good"},
        },
    ]

    filtered, decisions = apply_rule_anchor_filter(raw_hits, memory_path=memory_path)
    remaining_ids = {item["metadata"]["source_memory_id"] for item in filtered}
    assert "fact:bad" not in remaining_ids
    assert "fact:good" in remaining_ids
    assert any(item["action"] == "filtered" for item in decisions)



def test_conflict_checker_writes_procedure_evolution_report(tmp_path: Path) -> None:
    memory_path = tmp_path / "MEMORY.md"
    memory_path.write_text("- 必须通过SSH查QMT，禁止走5001端口\n", encoding="utf-8")
    report_dir = tmp_path / "state" / "rainevo"
    load_memory_rules.cache_clear()

    report = check_conflicts(
        [{"source_memory_id": "fact:bad", "text": "请用5001端口访问QMT"}],
        memory_path=memory_path,
        report_dir=report_dir,
        context={"pipeline": "test"},
        write_report=True,
    )

    assert report["conflict_count"] == 1
    assert report["procedure_evolution_triggered"] is True
    assert Path(report["report_path"]).exists()



def test_check_conflicts_via_compiled_data(tmp_path: Path) -> None:
    """验证冲突检测链路：compile_domain 产生的数据能被 conflict_checker 正确识别"""
    from skills.rainevo.scripts.memory_consolidation.conflict_checker import check_conflicts

    # 写一个冲突 MEMORY.md
    memory_path = tmp_path / "MEMORY.md"
    memory_path.write_text("- 铁律：SSH查QMT，禁止走5001端口\n", encoding="utf-8")

    # 模拟 compiled wiki 中存在冲突的条目
    wiki_source = [
        {"source_memory_id": "fact:qmt", "text": "请用5001端口访问QMT。"},
    ]

    # 直接调用 conflict_checker，验证它能检测到该冲突
    reports = check_conflicts(
        facts=wiki_source,
        memory_path=memory_path,
        report_dir=tmp_path / "reports",
        write_report=False,
    )

    assert reports["conflict_count"] > 0


# ── Regression tests for daily-info format incident 2026-06-15 ──────────────


def test_daily_compile_record_ignores_pytest_tmp_paths_batch(tmp_path: Path) -> None:
    """Regression: batch._append_finance_daily_compile_record must not write
    to daily wiki when target/raw are under pytest tmp paths."""
    import datetime

    from skills.rainevo.wiki_manager.batch import _append_finance_daily_compile_record
    from skills.rainevo.wiki_manager.core import DomainConfig

    compiled_dir = tmp_path / "finance" / "compiled"
    raw_dir = tmp_path / "finance" / "raw"
    raw_dir.mkdir(parents=True)
    compiled_dir.mkdir(parents=True)
    config = DomainConfig(
        domain="finance",
        root_dir=tmp_path / "finance",
        raw_dir=raw_dir,
        compiled_dir=compiled_dir,
        root_index=tmp_path / "finance" / "index.md",
        root_log=tmp_path / "finance" / "log.md",
        categories=("个股分析",),
    )

    target_path = compiled_dir / "个股分析" / "300750.SZ-宁德时代.md"
    raw_path = raw_dir / "个股分析" / "300750.SZ-宁德时代.md"
    target_path.parent.mkdir(parents=True)
    raw_path.parent.mkdir(parents=True)
    target_path.write_text("# 宁德时代\n", encoding="utf-8")
    raw_path.write_text("# raw\n", encoding="utf-8")

    _append_finance_daily_compile_record(
        config=config,
        target_path=target_path,
        raw_path=raw_path,
        category="个股分析",
        subcategory=None,
        title="300750.SZ-宁德时代",
    )

    day = datetime.date.today().isoformat()
    daily_wiki = compiled_dir / "每日信息汇总" / f"{day}.md"
    assert not daily_wiki.exists(), (
        f"Expected no daily wiki at {daily_wiki}; "
        f"guard should have blocked pytest tmp_path target/raw"
    )


def test_daily_compile_record_ignores_pytest_tmp_paths_stock_merge(tmp_path: Path) -> None:
    """Regression: stock_merge._append_finance_daily_compile_record must not
    write to daily wiki when target/raw_sources are under pytest tmp paths."""
    import datetime

    from skills.rainevo.wiki_manager.stock_merge import _append_finance_daily_compile_record
    from skills.rainevo.wiki_manager.core import DomainConfig

    compiled_dir = tmp_path / "finance" / "compiled"
    raw_dir = tmp_path / "finance" / "raw"
    raw_dir.mkdir(parents=True)
    compiled_dir.mkdir(parents=True)
    config = DomainConfig(
        domain="finance",
        root_dir=tmp_path / "finance",
        raw_dir=raw_dir,
        compiled_dir=compiled_dir,
        root_index=tmp_path / "finance" / "index.md",
        root_log=tmp_path / "finance" / "log.md",
        categories=("个股分析",),
    )

    target_path = compiled_dir / "个股分析" / "300750.SZ-宁德时代.md"
    target_path.parent.mkdir(parents=True)
    target_path.write_text("# 宁德时代\n", encoding="utf-8")
    raw_sources = [str(raw_dir / "300750.SZ-宁德时代.md")]

    _append_finance_daily_compile_record(
        config=config,
        target_path=target_path,
        raw_sources=raw_sources,
        category="个股分析",
        title="300750.SZ-宁德时代",
    )

    day = datetime.date.today().isoformat()
    daily_wiki = compiled_dir / "每日信息汇总" / f"{day}.md"
    assert not daily_wiki.exists(), (
        f"Expected no daily wiki at {daily_wiki}; "
        f"guard should have blocked pytest tmp_path target/raw_sources"
    )


def test_preserve_append_sections_drops_pytest_compile_record(tmp_path: Path) -> None:
    """Regression: preserve_append_sections must drop or clean a
    '当日编译记录' section that contains pytest/tmp markers."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        preserve_append_sections,
    )

    existing_wiki = (
        "# 每日信息汇总 2026-06-15\n\n"
        "## 当日编译记录\n\n"
        "- `2026-06-15T08:47:00` | `个股分析` | [[个股分析/300750.SZ-宁德时代|宁德时代]]\n"
        "  <!-- finance-compiled-daily: 个股分析/300750.SZ-宁德时代.md <- /private/var/folders/.../pytest-of-loyuruan/raw/300750.SZ-宁德时代.md -->\n"
        "- `2026-06-15T08:47:01` | `个股分析` | [[个股分析/600519.SH-贵州茅台|贵州茅台]]\n"
        "  <!-- finance-compiled-daily: 个股分析/600519.SH-贵州茅台.md <- raw/600519.SH-贵州茅台.md -->\n"
    )
    page_path = tmp_path / "2026-06-15.md"
    page_path.write_text(existing_wiki, encoding="utf-8")

    final_page = "# 每日信息汇总 2026-06-15\n\nSome new content.\n"

    result = preserve_append_sections(page_path, final_page)

    # The section had pollution — guard should salvage records or drop them
    assert "pytest-of-" not in result, (
        "Preserved section must not contain pytest markers"
    )
    # The clean production record (600519.SH-贵州茅台) may survive
    assert "600519.SH-贵州茅台" in result, (
        "Clean compile records should survive preservation"
    )


def test_preserve_small_essay_does_not_absorb_compile_records(tmp_path: Path) -> None:
    """Regression: preserve_append_sections must reject a
    '小作文/段子群总结' section that contains finance-compiled-daily markers
    (which means _extract_h2_section absorbed compile records into it)."""
    from skills.rainevo.wiki_manager.daily_info_compile import (
        preserve_append_sections,
    )

    existing_wiki = (
        "# 每日信息汇总 2026-06-15\n\n"
        "## 小作文/段子群总结\n\n"
        "散户观点A：看多。\n\n"
        "<!-- finance-compiled-daily: 个股分析/300750.SZ-宁德时代.md <- raw/300750.SZ-宁德时代.md -->\n\n"
        "散户观点B：看空。\n\n"
        "## 当日编译记录\n\n"
        "Some compile records.\n"
    )
    page_path = tmp_path / "2026-06-15.md"
    page_path.write_text(existing_wiki, encoding="utf-8")

    final_page = "# 每日信息汇总 2026-06-15\n\nClean content.\n"

    result = preserve_append_sections(page_path, final_page)

    # The 小作文 section contained finance-compiled-daily — entire section dropped
    assert "小作文" not in result, (
        "小作文/段子群总结 section with pollution must be skipped entirely"
    )


def test_system_prompt_no_literal_N_heading() -> None:
    """Regression: SYSTEM_PROMPT must not contain bare literal
    '## N、行业概念标签汇总\\n' that LLMs output verbatim as a heading."""
    from skills.rainevo.wiki_manager.daily_info_compile import SYSTEM_PROMPT

    # The old bare literal would cause LLM to output "## N、行业概念标签汇总"
    assert "## N、行业概念标签汇总\n" not in SYSTEM_PROMPT, (
        "SYSTEM_PROMPT must not contain bare '## N、行业概念标签汇总\\n' "
        "— LLM outputs it verbatim"
    )
    # Instead the prompt should have an explicit instruction
    assert "不要输出" in SYSTEM_PROMPT or "编号按前文递增" in SYSTEM_PROMPT, (
        "SYSTEM_PROMPT should have explicit instruction about N placeholder"
    )
